"""從互動頁逐拍擷取示意圖截圖與文字，組成 research-report-output 格式的 md。

用法：python build_walkthrough_md.py <互動頁.html> <輸出資料夾> <md 檔名>

- 互動頁是沒有 `<!doctype html>` 外殼的片段；本腳本包上外殼後放進 `<互動頁所在資料夾>/_pdfwork`
  開啟，完成（或失敗）後刪除 `_pdfwork`。
- 截圖存到 `<輸出資料夾>/pdf-img/<md 檔名去副檔名>/sNN-B.png`（NN 是兩位數步號，B 從 1 起算的拍號），
  md 以相對路徑引用。每個版本的 md 各有一個子目錄，重產只替換自己的那一個。
- front matter、閱讀說明、KPI、幕導語全部取自頁面的 `window.walkthrough.meta`；文字只擷取頁面上
  實際顯示的內容，不另外改寫。
- 擷取一律用 `textContent`：收合的 `<details>` 或隱藏元素用 innerText 讀會回空字串而且不報錯。
  必填欄位擷取到空字串時 raise，不產出缺值的 md。
- 圖片、表格欄數與數字密度由 research-report-output 的 `fa_check.py`、`md2pdf.py` 接手檢查與轉檔。
"""

from __future__ import annotations

import contextlib
import importlib.util
import json
import os
import re
import shutil
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

_FA_CHECK = Path(__file__).resolve().parents[2] / "research-report-output" / "scripts" / "fa_check.py"


class MissingDependencyError(RuntimeError):
    """找不到同一個 plugin 內的 research-report-output。"""


def _load_fa_check() -> ModuleType:
    """以檔案路徑載入同 plugin 的 fa_check（目錄名含連字號，無法用一般 import）。"""
    if not _FA_CHECK.is_file():
        raise MissingDependencyError(f"找不到 {_FA_CHECK}")
    spec = importlib.util.spec_from_file_location("_ptw_fa_check", _FA_CHECK)
    if spec is None or spec.loader is None:
        raise ImportError(f"無法載入 {_FA_CHECK}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # fa_check 用 dataclass，需先登錄才能執行
    spec.loader.exec_module(module)
    return module


_fa_cache: ModuleType | None = None


def _fa() -> ModuleType:
    """第一次需要 fa_check 時才載入；找不到時 raise MissingDependencyError（只 import 本模組不需要它）。"""
    global _fa_cache
    if _fa_cache is None:
        _fa_cache = _load_fa_check()
    return _fa_cache


# 外殼與 print_pdf.py 的 SHELL_HEAD／SHELL_TAIL 相同（tests 守著兩份一致）：meta viewport、body 去邊界、讓 [hidden] 一定生效
_SHELL_HEAD = (
    '<!doctype html><html><head><meta charset="utf-8">'
    '<meta name="viewport" content="width=device-width,initial-scale=1">'
    "<style>body{margin:0}[hidden]{display:none!important}</style></head><body>"
)
_SHELL_TAIL = "</body></html>"

# 來源分級 → report.css 的徽章色（只有 l1–l3 三色）
_BADGE = {1: "l1", 2: "l1", 3: "l2", 4: "l2", 5: "l3"}

_FRONT_MATTER_FIELDS = (
    "title",
    "subtitle",
    "type",
    "methodology_version",
    "version",
    "date",
    "framework",
    "footer_right",
    "disclaimer",
)
# 選填欄位：缺或空就不寫進 front matter（主題是上市公司時才有市場與代號）
_OPTIONAL_FRONT_MATTER_FIELDS = ("market", "ticker")
# front matter 的欄位順序；選填欄位接在 methodology_version 後面
_FRONT_MATTER_ORDER = (
    "title",
    "subtitle",
    "type",
    "methodology_version",
    "market",
    "ticker",
    "version",
    "date",
    "framework",
    "footer_right",
    "disclaimer",
)

# 擷取頁面目前這一拍的文字；全部用 textContent
_EXTRACT = """() => {
  const t = id => (document.getElementById(id)?.textContent || '').trim();
  const txt = n => (n ? n.textContent : '').trim();
  const sup = [...document.querySelectorAll('#suppliers .supg')].map(g => ({
    name: txt(g.querySelector('b')),
    list: [...g.querySelectorAll('.sup')].map(x => txt(x)) }));
  return {
    eyebrow: t('eyebrow'), title: t('title'), plain: t('plain'), now: t('now'),
    capA: t('capA'), capB: t('capB'), paCut: t('paCut'), paText: t('paText'), pbCut: t('pbCut'), pbText: t('pbText'),
    beatLabel: t('beatlabel'),
    badges: [...document.querySelectorAll('#badges .badge')].map(b => txt(b)),
    detail: [...document.querySelectorAll('#detail p')].map(p => txt(p)),
    sources: [...document.querySelectorAll('#sources li')].map(li => ({
      key: li.dataset.src || '',
      tag: txt(li.querySelector('.t')),
      label: li.querySelector('a') ? txt(li.querySelector('a'))
        : li.querySelector('.src-label') ? txt(li.querySelector('.src-label')) : txt(li),
      file: li.dataset.file || '',
      url: li.querySelector('a')?.href || '' })),
    sup,
    // 列了提供者時是提供者區底部的說明段落（含 META.supCaveat），沒列時是 supNote，一律原文
    supNote: sup.length ? [...document.querySelectorAll('#suppliers > p')].map(p => txt(p)).join(' ') : t('suppliers') };
}"""

# 提供者的預設稱呼；META.supLabel 可改（例如主題是公司時改成「廠商」）
DEFAULT_SUP_LABEL = "提供者"

# 舊版骨架的模板直接插入缺值，畫面上會是這兩個字樣
_BLANK = {"", "undefined", "null"}

# md 檔名同時是圖片子目錄名與 md 內的圖片路徑：不得含目錄、空白、括號與角括號
_MD_NAME = re.compile(r"[^\s()\[\]<>/\\]+\.md")


def wrap_fragment(html: str) -> str:
    """把互動頁片段包成完整文件（發布時由 claude.ai 包，本機開啟與截圖要自己包）。"""
    return _SHELL_HEAD + html + _SHELL_TAIL


def _yaml_str(value: Any) -> str:
    """JSON 字串是合法的 YAML 雙引號純量，一律加引號，冒號、引號、井號都不會被誤解。"""
    return json.dumps(str(value), ensure_ascii=False)


def front_matter(meta: dict[str, Any]) -> str:
    """front matter 的欄位值全部取自 `meta`；必填欄位缺或空值 raise，不用預設值頂替。

    `market`、`ticker` 選填：缺或空就整行不寫。
    """
    for key in (*_FRONT_MATTER_FIELDS, "kpi"):
        if not meta.get(key):
            raise ValueError(f"META.{key} 缺值")
    lines = ["---"]
    lines += [
        f"{key}: {_yaml_str(meta[key])}"
        for key in _FRONT_MATTER_ORDER
        if key in _FRONT_MATTER_FIELDS or (key in _OPTIONAL_FRONT_MATTER_FIELDS and meta.get(key))
    ]
    lines.append("kpi:")
    for card in meta["kpi"]:
        pairs = ", ".join(f"{k}: {_yaml_str(card[k])}" for k in ("label", "value", "note") if card.get(k))
        lines.append("  - {" + pairs + "}")
    lines += ["---", ""]
    return "\n".join(lines)


def badge_class(level: int) -> str:
    """來源分級（1 最高）對應 report.css 的徽章色。"""
    try:
        return _BADGE[level]
    except KeyError:
        raise ValueError(f"來源分級必須是 1–5，收到 {level!r}") from None


def split_sentences(paragraph: str) -> list[str]:
    """一句一項：F1 對多句且數字多的段落會命中，拆句後每項只剩一句。

    以句號、分號斷句；分號結尾的句子改成句號。
    """
    items = []
    for piece in re.split(r"(?<=[。；])", paragraph):
        piece = piece.strip()
        if piece:
            items.append(piece.rstrip("；") + ("。" if piece.endswith("；") else ""))
    return items


def split_items(text: str) -> list[str]:
    """F1：數字 ≥3 且超過一行時，在逗號、冒號、頓號處拆成子項，一行一個重點。

    判定沿用 fa_check 自己的函式。回傳不含項目符號與縮排的字串；不拆時回傳 `[text]`。
    """
    fa = _fa()
    if fa.count_numbers(text) >= 3 and fa.visible_length(text) > fa.ONE_LINE_CHARS:
        parts = [p for p in re.split(r"(?<=[，：、])", text) if p.strip()]
        return [p.rstrip("，、") for p in parts]
    return [text]


def _require(value: str, n: int, b: int, field: str) -> None:
    if not value:
        raise ValueError(f"step {n}.{b}: {field} 為空")


def _capture(
    page: Any, steps: list[dict[str, Any]], tag_levels: dict[str, int], img_dir: Path, sup_label: str = DEFAULT_SUP_LABEL
) -> list[dict[str, Any]]:
    """逐步逐拍走訪頁面，回傳每一步的文字與各拍的截圖檔名。"""
    out: list[dict[str, Any]] = []
    for step in steps:
        n = step["n"]
        record: dict[str, Any] | None = None
        for b in range(step["beats"]):
            page.evaluate("([n, b]) => walkthrough.go(n, b)", [n, b])
            page.wait_for_timeout(450)
            d = page.evaluate(_EXTRACT)
            if d["beatLabel"] != f"{b + 1}／{step['beats']}":
                raise ValueError(f"step {n}.{b + 1}: 頁面沒有跳到這一拍（拍標籤 {d['beatLabel']!r}）")
            for field in ("title", "plain", "now"):
                _require(d[field], n, b + 1, field)
            if record is None:
                _check_step_level(d, n, tag_levels, step["sources"], sup_label)
                record = {
                    "n": n,
                    "act": step["act"],
                    **{k: d[k] for k in ("eyebrow", "title", "plain", "badges", "detail", "sources", "sup", "supNote")},
                    "beats": [],
                }
                out.append(record)
            name = f"s{n:02d}-{b + 1}.png"
            page.locator("#panels").screenshot(path=str(img_dir / name))
            keys = ("now", "capA", "capB", "paCut", "paText", "pbCut", "pbText")
            record["beats"].append({"img": name, **{k: d[k] for k in keys}})
    return out


def _check_step_level(
    d: dict[str, Any], n: int, tag_levels: dict[str, int], keys: list[str], sup_label: str = DEFAULT_SUP_LABEL
) -> None:
    """步驟層級的欄位：細節段落、來源、徽章、提供者不得有空白項；提供者區一定要有說明。"""
    if "　|" not in d["eyebrow"]:
        raise ValueError(f"step {n}.1: eyebrow 格式不符（缺「　|」分隔）：{d['eyebrow']!r}")
    if any(not p for p in d["detail"]):
        raise ValueError(f"step {n}.1: detail 有空白段落")
    if any(not s for s in d["badges"]):
        raise ValueError(f"step {n}.1: badges 有空白項")
    _require(d["supNote"], n, 1, "supNote")
    for g in d["sup"]:
        if g["name"] in _BLANK:
            raise ValueError(f"step {n}.1: {sup_label}類別名稱為空")
        if any(x.lstrip("●○").strip() in _BLANK for x in g["list"]):
            raise ValueError(f"step {n}.1: {sup_label}類別 {g['name']} 有空白的{sup_label}名稱")
    _check_sources(d["sources"], n, tag_levels, keys)


def _check_sources(sources: list[dict[str, str]], n: int, tag_levels: dict[str, int], keys: list[str]) -> None:
    """每個來源 key 都要在 SRC 內，且有 label 與 http(s) 的 url，或 `user-file:<檔名>`（使用者提供的檔案）。

    頁面對 SRC 沒有的 key 不畫列表項，所以畫出來的項目與 `STEPS[].sources` 逐一比對。骨架的列表項帶
    `data-src`；舊版骨架沒有，數量相同時依順序對應。
    """
    if all(s["key"] for s in sources):
        rendered = [s["key"] for s in sources]
        unknown = [str(k) for k in keys if k not in rendered]
        if unknown:
            raise ValueError(f"step {n}.1: 來源 {'、'.join(unknown)} 不在 SRC")
    elif len(sources) == len(keys):
        rendered = [str(k) for k in keys]
    else:
        raise ValueError(f"step {n}.1: sources {keys} 有鍵不在 SRC（頁面只畫出 {len(sources)} 項）")
    for key, s in zip(rendered, sources, strict=True):
        if s["label"] in _BLANK:
            raise ValueError(f"step {n}.1: 來源 {key} 缺 label")
        if s["tag"] not in tag_levels:
            raise ValueError(f"step {n}.1: 來源 {key} 的類型 {s['tag']!r} 不在 walkthrough.tags 內")
        if s.get("file"):
            continue
        if not s["url"]:
            raise ValueError(f"step {n}.1: 來源 {key} 缺 url")
        if not re.match(r"https?://", s["url"]):
            raise ValueError(f"step {n}.1: 來源 {key} 的 url 不是 http(s)：{s['url']!r}")


def _compose(meta: dict[str, Any], tag_levels: dict[str, int], steps: list[dict[str, Any]], img_rel: str) -> str:
    guide = meta.get("readingGuide") or []
    if not guide:
        raise ValueError("META.readingGuide 缺值")
    act_lead = meta.get("actLead") or {}
    if not meta.get("subject"):
        raise ValueError("META.subject 缺值")

    sup_label = meta.get("supLabel") or DEFAULT_SUP_LABEL
    L: list[str] = [front_matter(meta), "## 閱讀說明", "", guide[0], ""]
    L += [f"- {item}" for item in guide[1:]] + [""]

    act = None
    for st in steps:
        act_part, _, label = st["eyebrow"].partition("　|")
        label = label.strip()
        if st["act"] != act:
            act = st["act"]
            lead = act_lead.get(str(act))
            if not lead:
                raise ValueError(f"META.actLead[{act}] 缺值")
            L += ["::: page", ":::", "", f"## {act_part.strip().replace('・', '　')}", "", lead, ""]
        L += [f"### {label}　{st['title']}", "", st["plain"], ""]
        for i, bt in enumerate(st["beats"], 1):
            L += [f"**第 {i} 拍**", "", bt["now"], ""]
            # 截圖已含兩張圖的標題與圖說；替代文字留空，避免 pandoc 再產生一次圖說
            L += [f"![]({img_rel}/{bt['img']})", ""]
        if st["detail"]:
            L += ["#### 細節", ""]
            for p in st["detail"]:
                for sentence in split_sentences(p):
                    first, *rest = split_items(sentence)
                    L += [f"- {first}"] + [f"    - {x}" for x in rest]
            L += [""]
        L += [f"#### 相關{sup_label}", ""]
        if st["sup"]:
            # 表格：每家提供者一行（<br>），名稱中的數字不會和同段其他數字疊加
            # 說明段落照頁面原文（含 META.supCaveat）；放在表格前，先讀到 ●／○ 的意思
            L += [f"> {st['supNote']}", ""]
            L += [f"| 類別 | {sup_label} |", "| --- | --- |"]
            L += [f"| {g['name']} | {'<br>'.join(g['list'])} |" for g in st["sup"]] + [""]
        else:
            L += [st["supNote"], ""]
        if st["sources"]:
            L += ["#### 資料來源", ""]
            for s in st["sources"]:
                tag = badge_class(tag_levels[s["tag"]])
                if s.get("file"):
                    link = f"{s['label']}（使用者提供的檔案：{s['file']}）"
                else:
                    link = f"[{s['label']}]({s['url']})" if s["url"] else s["label"]
                L += [f'- <span class="tag {tag}">{s["tag"]}</span> {link}']
            L += [""]
    return "\n".join(L)


def build(page: Path, out_dir: Path, md_name: str, *, browser: Any = None) -> Path:
    """互動頁 → md 與逐拍截圖。回傳 md 路徑。

    截圖放在 `out_dir/pdf-img/<md 檔名去副檔名>/`，每個版本的 md 各用一個子目錄（output-spec 要求新舊版並存）；
    重產只替換這份 md 自己的子目錄，其他版本的子目錄與 `pdf-img/` 底下其他檔案不動。

    截圖與 md 先產生在 `out_dir/_build_tmp/`，全部驗證成功才替換正式的圖片子目錄與 md；
    中途失敗（含 KeyboardInterrupt）時，原有的 md 與圖片還原，暫存區清掉。只有「還原也失敗」時才保留
    暫存區與舊圖備份，並在 stderr 印出備份路徑。不做下次啟動時的交易恢復：md 與 pdf-img 都是互動頁的
    衍生物，壞了重產即可。

    `browser` 傳入已啟動的 Playwright browser 時沿用（同一個 process 只能有一個 sync Playwright）；
    省略時自己啟動 headless chromium。
    """
    stem = md_name.removesuffix(".md")
    # stem 是圖片子目錄名：`.`、`..` 會讓子目錄折回 pdf-img 本身或跳出去，發布時會刪掉其他版本的圖
    if not _MD_NAME.fullmatch(md_name) or stem in {"", ".", ".."}:
        raise ValueError(f"md 檔名必須是不含目錄、空白與括號的 .md 檔名，且去掉 .md 後不得是 . 或 ..：{md_name!r}")
    _fa()  # 缺少 research-report-output 時在動任何檔案之前就停下
    page = page.resolve()
    out_dir = out_dir.resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    tmp = out_dir / "_build_tmp"
    shutil.rmtree(tmp, ignore_errors=True)  # 清掉上次當機留下的
    new_img = tmp / "pdf-img"
    new_img.mkdir(parents=True)
    work = page.parent / "_pdfwork"
    work.mkdir(exist_ok=True)
    publish = _PublishState()
    try:
        if (page.parent / "img").is_dir():
            shutil.copytree(page.parent / "img", work / "img", dirs_exist_ok=True)
        page_html = work / "page.html"
        page_html.write_text(wrap_fragment(page.read_text(encoding="utf-8")), encoding="utf-8")
        if browser is None:
            from playwright.sync_api import sync_playwright

            with sync_playwright() as pw:
                chromium = pw.chromium.launch(headless=True)
                try:
                    meta, tag_levels, steps = _run(chromium, page_html, new_img)
                finally:
                    chromium.close()
        else:
            meta, tag_levels, steps = _run(browser, page_html, new_img)
        new_md = tmp / md_name
        new_md.write_text(_compose(meta, tag_levels, steps, f"pdf-img/{stem}"), encoding="utf-8")
        final_img = out_dir / "pdf-img" / stem
        return _publish(new_img, new_md, final_img, out_dir / md_name, tmp / "backup", publish)
    finally:
        shutil.rmtree(work, ignore_errors=True)
        if not publish.keep_tmp:  # 還原失敗時，備份是唯一的舊圖，不刪
            shutil.rmtree(tmp, ignore_errors=True)


class _PublishState:
    """記憶體旗標：開始發布時設 True，發布成功或還原成功才設回 False；finally 只看它。"""

    keep_tmp = False


def _publish(
    new_img: Path, new_md: Path, final_img: Path, final_md: Path, backup: Path, state: _PublishState
) -> Path:
    """用新圖資料夾與新 md 替換正式版（`final_img` 是這份 md 自己的子目錄）；任何例外（含 KeyboardInterrupt）都先把舊圖片資料夾還原再往上拋。

    還原也失敗時 `state.keep_tmp` 維持 True，呼叫端保留暫存區；標記檔與 stderr 提示盡力而為，
    寫不出來也不影響保留的決定與原例外。
    """
    root = (final_md.parent / "pdf-img").resolve()
    target = final_img.resolve()
    if target.parent != root or target == root:
        raise ValueError(f"圖片目標必須是 pdf-img 的直接子目錄（{root}），實際是 {target}")
    state.keep_tmp = True
    backup.mkdir()
    final_img.parent.mkdir(exist_ok=True)
    had_old = final_img.exists()
    if had_old:
        final_img.rename(backup / "pdf-img")
    try:
        new_img.rename(final_img)
        os.replace(new_md, final_md)
    except BaseException:
        try:
            if final_img.exists():
                shutil.rmtree(final_img)
            if had_old:
                (backup / "pdf-img").rename(final_img)
            state.keep_tmp = False
        except BaseException as restore_exc:  # noqa: BLE001 - 還原途中被中斷也要保留備份
            _report_restore_failure(restore_exc, backup, final_img)
        raise
    state.keep_tmp = False
    return final_md


def _report_restore_failure(exc: BaseException, backup: Path, final_img: Path) -> None:
    """盡力在暫存區留標記檔並在 stderr 提示備份位置；任何一步失敗都吞掉。"""
    msg = f"還原舊圖失敗（{exc!r}）。舊圖備份在 {backup / 'pdf-img'}，請手動搬回 {final_img}。"
    with contextlib.suppress(Exception):  # 提示失敗不得影響保留備份
        (backup.parent / "RESTORE_FAILED.txt").write_text(msg, encoding="utf-8")
    with contextlib.suppress(Exception):
        print(msg, file=sys.stderr)


def _run(browser: Any, page_html: Path, img_dir: Path) -> tuple[dict[str, Any], dict[str, int], list[dict[str, Any]]]:
    ctx = browser.new_context(
        viewport={"width": 1180, "height": 1000},
        reduced_motion="reduce",
        color_scheme="light",
        device_scale_factor=2,
    )
    try:
        pg = ctx.new_page()
        errors: list[str] = []
        pg.on("pageerror", lambda e: errors.append(str(e)))
        pg.goto(page_html.as_uri())
        pg.wait_for_function("() => window.walkthrough !== undefined")
        meta = pg.evaluate("walkthrough.meta")
        tags = pg.evaluate("walkthrough.tags")
        outline = pg.evaluate(
            "walkthrough.steps.map(s => ({ n: s.n, act: s.act, beats: s.beats.length, sources: s.sources || [] }))"
        )
        tag_levels = {v["name"]: v["level"] for v in tags.values()}
        steps = _capture(pg, outline, tag_levels, img_dir, meta.get("supLabel") or DEFAULT_SUP_LABEL)
        if errors:
            raise RuntimeError("頁面錯誤：" + "; ".join(errors))
        return meta, tag_levels, steps
    finally:
        ctx.close()


def main(argv: list[str]) -> int:
    if len(argv) != 4:
        print("用法：python build_walkthrough_md.py <互動頁.html> <輸出資料夾> <md 檔名>", file=sys.stderr)
        return 2
    page, out_dir, md_name = Path(argv[1]), Path(argv[2]), argv[3]
    try:
        md = build(page, out_dir, md_name)
    except MissingDependencyError:
        print("找不到同一個 plugin 內的 research-report-output，無法產 md；PDF 改用 scripts/print_pdf.py", file=sys.stderr)
        return 1
    except (ValueError, RuntimeError) as exc:
        print(f"停止產出：{exc}", file=sys.stderr)
        return 1
    text = md.read_text(encoding="utf-8")
    print(f"steps={len(re.findall(r'^### ', text, re.MULTILINE))} beats={len(re.findall(r'^\*\*第 ', text, re.MULTILINE))} md={md}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
