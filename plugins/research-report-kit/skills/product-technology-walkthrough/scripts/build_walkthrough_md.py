"""從互動頁逐拍擷取示意圖截圖與文字，組成 research-report-output 格式的 md。

用法：python build_walkthrough_md.py <互動頁.html> <輸出資料夾> <md 檔名> [--allow-missing-images]

- 互動頁是沒有 `<!doctype html>` 外殼的片段；本腳本包上外殼後，以 `_build_*.html` 的暫存檔名放在
  互動頁的同一層開啟（相對路徑的圖片才讀得到），完成（或失敗）後刪除。
- 截圖存到 `<輸出資料夾>/pdf-img/<md 檔名去副檔名>/sNN-B.png`（NN 是兩位數步號，B 從 1 起算的拍號），
  md 以相對路徑引用。每個版本的 md 各有一個子目錄，重產只替換自己的那一個。
- front matter、閱讀說明、KPI、幕導語全部取自頁面的 `window.walkthrough.meta`；文字只擷取頁面上
  實際顯示的內容，不另外改寫。寫進 md 的頁面文字跳脫 Markdown 符號，pandoc 解析後與頁面顯示的一致。
- 擷取一律用 `textContent`：收合的 `<details>` 或隱藏元素用 innerText 讀會回空字串而且不報錯。
  必填欄位擷取到空字串、頁面 console 回報「walkthrough：… 缺值」、圖片載入失敗、頁面載入時發生 JS 例外，
  都停止並說明原因，不產出 md。確認要用替代卡片交付時加 `--allow-missing-images`：圖片載入失敗照樣產出，
  stderr 逐張列出改用替代卡片的圖，md 在那一拍另寫一行卡片上的字；缺值與 JS 例外照樣停止。
- 表格欄數與數字密度由 research-report-output 的 `fa_check.py`、`md2pdf.py` 接手檢查與轉檔。
- exit code：0 成功；1 停止產出（原因印在 stderr，一行）；2 用法錯誤。
"""

from __future__ import annotations

import contextlib
import importlib.util
import json
import os
import re
import shutil
import sys
import tempfile
from pathlib import Path
from types import ModuleType
from typing import Any
from urllib.parse import unquote, urlparse

_FA_CHECK = Path(__file__).resolve().parents[2] / "research-report-output" / "scripts" / "fa_check.py"

# 頁面 console 的缺值判定；print_pdf.py 共用這一條
MISSING = re.compile(r"^walkthrough：.*缺值")


class MissingDependencyError(RuntimeError):
    """找不到同一個 plugin 內的 research-report-output。"""


def _load_fa_check() -> ModuleType:
    """以檔案路徑載入同 plugin 的 fa_check（目錄名含連字號，無法用一般 import）；不在 plugin 目錄寫 __pycache__。"""
    if not _FA_CHECK.is_file():
        raise MissingDependencyError(f"找不到 {_FA_CHECK}")
    spec = importlib.util.spec_from_file_location("_ptw_fa_check", _FA_CHECK)
    if spec is None or spec.loader is None:
        raise ImportError(f"無法載入 {_FA_CHECK}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # fa_check 用 dataclass，需先登錄才能執行
    old = sys.dont_write_bytecode
    sys.dont_write_bytecode = True
    try:
        spec.loader.exec_module(module)
    finally:
        sys.dont_write_bytecode = old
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
    // photo() 載入失敗時畫面上的替代卡片：第 1 行「圖片無法載入」、空行、caption 斷行；下一個元素是來源連結
    fallbacks: [...document.querySelectorAll('#panels svg text.el.on')]
      .filter(t => t.style.display !== 'none' && t.firstElementChild?.textContent === '圖片無法載入')
      .map(t => ({ caption: [...t.children].slice(2).map(s => s.textContent).join(''),
        url: t.nextElementSibling?.tagName.toLowerCase() === 'a' ? t.nextElementSibling.getAttribute('href') || '' : '' })),
    // 列了提供者時是提供者區底部的說明段落（含 META.supCaveat），沒列時是 supNote，一律原文
    supNote: sup.length ? [...document.querySelectorAll('#suppliers > p')].map(p => txt(p)).join(' ') : t('suppliers') };
}"""

# 提供者的預設稱呼；META.supLabel 可改（例如主題是公司時改成「廠商」）
DEFAULT_SUP_LABEL = "提供者"

# 舊版骨架的模板直接插入缺值，畫面上會是這兩個字樣
_BLANK = {"", "undefined", "null"}

# md 檔名同時是圖片子目錄名與 md 內的圖片路徑。下列字元各有一個會壞掉的地方：
# 目錄分隔字元跳出 pdf-img；空白、括號、角括號讓 Markdown 圖片連結斷掉；`#`、`?`、`%` 在瀏覽器裡
# 是 URL 的片段、查詢與跳脫；`:`、`*`、`"`、`|` 在 Windows 不能當檔名（`:` 會變成替代資料流）
_MD_NAME_BAD_CHARS = {
    "/": "目錄分隔字元",
    "\\": "目錄分隔字元",
    "(": "括號",
    ")": "括號",
    "[": "括號",
    "]": "括號",
    "<": "角括號",
    ">": "角括號",
    "#": "URL 片段符號",
    "?": "URL 查詢符號",
    "%": "URL 跳脫符號",
    ":": "Windows 不能用在檔名",
    "*": "Windows 不能用在檔名",
    '"': "Windows 不能用在檔名",
    "|": "Windows 不能用在檔名",
}
# Windows 保留的裝置名稱：拿來當目錄名會失敗或指到裝置
_WINDOWS_RESERVED = re.compile(r"(con|prn|aux|nul|com[0-9]|lpt[0-9])(\..*)?", re.IGNORECASE)


def check_md_name(md_name: str) -> None:
    """md 檔名不合格時 raise ValueError，訊息寫明原因。

    檔名去掉 `.md` 是這一版截圖的子目錄名：Windows 會去掉結尾的點，所以 `a..md` 與 `a.md` 會共用同一個
    子目錄，重產一版就覆寫另一版的截圖；`.`、`..` 則會折回 pdf-img 本身或跳出去。
    """
    def bad(reason: str) -> ValueError:
        return ValueError(f"md 檔名 {md_name!r} 不能用：{reason}")

    if not md_name.endswith(".md"):
        raise bad("必須以 .md 結尾")
    stem = md_name.removesuffix(".md")
    if not stem:
        raise bad("去掉 .md 後是空字串")
    if any(ch.isspace() for ch in md_name):
        raise bad("含空白，會讓 md 的圖片連結斷掉")
    if _HTML_ENTITY.search(md_name):
        raise bad("含 HTML 實體寫法（例如 &amp;），pandoc 會把圖片路徑裡的實體解碼，路徑就對不上")
    for ch in md_name:
        if ch in _MD_NAME_BAD_CHARS:
            raise bad(f"含 {ch}（{_MD_NAME_BAD_CHARS[ch]}），會讓截圖目錄或圖片路徑失效")
        if ord(ch) < 32:
            raise bad("含控制字元")
    if stem.endswith("."):
        raise bad("去掉 .md 後結尾是點；Windows 會去掉結尾的點，截圖目錄會和別的版本共用（含 . 與 ..）")
    if _WINDOWS_RESERVED.fullmatch(stem):
        raise bad("去掉 .md 後是 Windows 保留名稱，不能當目錄名")


# `&name;`、`&#38;`、`&#x26;`：圖片路徑經 pandoc 時會被解碼；單純的 `&`（如 R&D）不受影響
_HTML_ENTITY = re.compile(r"&(?:[A-Za-z][A-Za-z0-9]*|#[0-9]+|#[xX][0-9A-Fa-f]+);")

# 寫進 md 的頁面文字要跳脫哪些符號。下面以 pandoc markdown 的預設擴充全開為準，逐項判斷「會不會改寫
# 純文字」。md2pdf 實際用的格式已經關掉其中一部分（見 md2pdf.py 的 `_PANDOC_FORMAT`），這裡照全開的情況
# 跳脫：多跳脫的符號在任何格式下都顯示成原字，md 換別的工具轉檔時也不會被改寫。
# - 行內任何位置都會改寫 → 一律加反斜線（all_symbols_escapable 讓任何 ASCII 標點都能跳脫）：
#   `\` 本身與 escaped_line_breaks；`` ` `` backtick 程式碼、inline_code_attributes、raw_attribute；
#   `*` `_` 強調（intraword_underscores 只救字中的底線）；`~` subscript 與 strikeout；`^` superscript 與
#   inline_notes；`$` tex_math_dollars；`[` `]` 連結、shortcut_reference_links、implicit_header_references、
#   bracketed_spans、footnotes、citations 的 `[@x]`、task_lists；`{` `}` header_attributes、link_attributes；
#   `<` raw_html 與自動連結；`&` HTML 實體；`|` pipe_tables 的格線與 line_blocks；`"` `'` smart 引號；
#   `#` ATX 標題（含標題結尾的「 #」收尾符號）；`@` citations 的 `@key`（會把後面的 `<br>` 吃進 key）
# - 只在特定寫法改寫 → 只跳脫那個寫法：`--`、`---`（smart 破折號，也擋 yaml_metadata_block 與水平線）、
#   `...`（smart 刪節號）
# - 只在段首改寫 → 只跳脫段首：`>` 引言；`-` `+` 清單；`:` definition_lists 與 fenced_divs 的 `:::`；
#   fancy_lists／startnum 的編號（`1.` `1)` `(1)` `a.` `A.` `i.` `(iv)`）；example_lists 的 `(@)` 與
#   fancy_lists 的 `#.` 已因 `@`、`#` 一律跳脫而失效；四格縮排的 code block 由 strip() 處理
# - 不改寫：auto_identifiers、blank_before_*、fenced_code_attributes、grid_tables、multiline_tables、
#   simple_tables、table_attributes、table_captions（只有緊鄰表格的段落才當標題，本檔的表格前後不放段落）、
#   implicit_figures（只作用於本檔自己寫的圖片行）、latex_macros 與 raw_tex（`\` 已跳脫）、
#   markdown_in_html_blocks 與 native_divs／native_spans（`<` 已跳脫）、pandoc_title_block（只看檔案第一行，
#   本檔第一行是 front matter）、space_in_atx_header
_MD_ALWAYS = re.compile(r"([\\`*_~^$\[\]{}<&|\"'#@])")
_MD_LIST_START = re.compile(r"^(\\?\()?([0-9]+|[A-Za-z]+)([.)])(?=\s|$)")


def md_text(text: str) -> str:
    """頁面文字 → md 行內文字：換行併成空白（頁面也是這樣顯示），再跳脫 Markdown 符號（規則見上方清單）。

    回傳值放在一行的開頭（段落、清單項、引言、表格格）或中間都安全。
    """
    text = re.sub(r"\s*\n\s*", " ", text).strip()
    text = _MD_ALWAYS.sub(r"\\\1", text)
    text = re.sub(r"-(?=-)", r"\\-", text)  # `--`、`---` 不變成破折號
    text = re.sub(r"\.(?=\.\.)", r"\\.", text)  # `...` 不變成刪節號
    text = re.sub(r"^([>+:-])", r"\\\1", text)  # 段首的引言、清單、定義清單
    m = _MD_LIST_START.match(text)  # 段首的編號清單：括號與分隔符號都跳脫
    if m:
        opening = "\\(" if m.group(1) else ""
        text = f"{opening}{m.group(2)}\\{m.group(3)}{text[m.end():]}"
    return text


def _md_url(url: str) -> str:
    """連結網址用 `<…>` 包起來，pandoc 解析後的 href 與頁面上的逐字相同。

    `<…>` 裡 pandoc 仍會處理反斜線跳脫與 HTML 實體：`\\`（例如結尾的反斜線會把 `>` 跳脫掉、吃掉同一行剩下的字）、
    `&`（`&amp;` 會被解碼）、`<`、`>` 都加反斜線；空白與換行不會出現在瀏覽器解析過的 href 裡，保險起見編碼或拿掉。
    """
    escaped = re.sub(r"([\\&<>])", r"\\\1", url)
    return "<" + escaped.replace(" ", "%20").replace("\n", "") + ">"


def wrap_fragment(html: str) -> str:
    """把互動頁片段包成完整文件（發布時由 claude.ai 包，本機開啟與截圖要自己包）。"""
    return _SHELL_HEAD + html + _SHELL_TAIL


def _given(value: Any) -> bool:
    """有給值：0、False 這類假值也算；只有沒給（None）與空字串算缺值。"""
    return value is not None and value != ""


def _yaml_str(value: Any) -> str:
    """JSON 字串是合法的 YAML 雙引號純量，一律加引號，冒號、引號、井號都不會被誤解。

    值照頁面資料（JS）的寫法轉成字串：布林是 `true`／`false`，不是 Python 的 `True`／`False`。
    """
    if isinstance(value, bool):
        value = "true" if value else "false"
    return json.dumps(str(value), ensure_ascii=False)


def front_matter(meta: dict[str, Any]) -> str:
    """front matter 的欄位值全部取自 `meta`；必填欄位缺或空值 raise，不用預設值頂替。

    `market`、`ticker` 選填：缺或空就整行不寫。KPI 卡的 `label`、`value` 必填，`note` 選填。
    """
    for key in (*_FRONT_MATTER_FIELDS, "kpi"):
        if not meta.get(key):
            raise ValueError(f"META.{key} 缺值")
    for i, card in enumerate(meta["kpi"]):
        for k in ("label", "value"):
            if not isinstance(card, dict) or not _given(card.get(k)):
                raise ValueError(f"META.kpi[{i}].{k} 缺值")
    lines = ["---"]
    lines += [
        f"{key}: {_yaml_str(meta[key])}"
        for key in _FRONT_MATTER_ORDER
        if key in _FRONT_MATTER_FIELDS or (key in _OPTIONAL_FRONT_MATTER_FIELDS and meta.get(key))
    ]
    lines.append("kpi:")
    for card in meta["kpi"]:
        pairs = ", ".join(f"{k}: {_yaml_str(card[k])}" for k in ("label", "value", "note") if _given(card.get(k)))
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
            keys = ("now", "capA", "capB", "paCut", "paText", "pbCut", "pbText", "fallbacks")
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

    # 頁面上擷取的文字一律經過 md_text()；readingGuide、actLead 是 META 裡給 md 用的字串，照原樣寫
    t = md_text
    label_text = t(sup_label)
    act = None
    for st in steps:
        act_part, _, label = st["eyebrow"].partition("　|")
        label = label.strip()
        if st["act"] != act:
            act = st["act"]
            lead = act_lead.get(str(act))
            if not lead:
                raise ValueError(f"META.actLead[{act}] 缺值")
            L += ["::: page", ":::", "", f"## {t(act_part.strip().replace('・', '　'))}", "", lead, ""]
        L += [f"### {t(label)}　{t(st['title'])}", "", t(st["plain"]), ""]
        for i, bt in enumerate(st["beats"], 1):
            L += [f"**第 {i} 拍**", "", t(bt["now"]), ""]
            # 截圖已含兩張圖的標題與圖說；替代文字留空，避免 pandoc 再產生一次圖說
            L += [f"![]({img_rel}/{bt['img']})", ""]
            # 帶 --allow-missing-images 時截圖裡是替代卡片；卡片上的字照原文寫一行，md 讀得到是哪張圖
            for fb in bt.get("fallbacks", []):
                source = f"（[開啟圖片來源]({_md_url(fb['url'])})）" if fb["url"] else ""
                L += [f"> 圖片無法載入：{t(fb['caption'])}{source}", ""]
        if st["detail"]:
            L += ["#### 細節", ""]
            for p in st["detail"]:
                for sentence in split_sentences(p):
                    first, *rest = split_items(sentence)
                    L += [f"- {t(first)}"] + [f"    - {t(x)}" for x in rest]
            L += [""]
        L += [f"#### 相關{label_text}", ""]
        if st["sup"]:
            # 表格：每家提供者一行（<br>），名稱中的數字不會和同段其他數字疊加
            # 說明段落照頁面原文（含 META.supCaveat）；放在表格前，先讀到 ●／○ 的意思
            L += [f"> {t(st['supNote'])}", ""]
            L += [f"| 類別 | {label_text} |", "| --- | --- |"]
            L += [f"| {t(g['name'])} | {'<br>'.join(t(x) for x in g['list'])} |" for g in st["sup"]] + [""]
        else:
            L += [t(st["supNote"]), ""]
        if st["sources"]:
            L += ["#### 資料來源", ""]
            for s in st["sources"]:
                tag = badge_class(tag_levels[s["tag"]])
                if s.get("file"):
                    link = f"{t(s['label'])}（使用者提供的檔案：{t(s['file'])}）"
                else:
                    link = f"[{t(s['label'])}]({_md_url(s['url'])})" if s["url"] else t(s["label"])
                L += [f'- <span class="tag {tag}">{t(s["tag"])}</span> {link}']
            L += [""]
    return "\n".join(L)


def build(page: Path, out_dir: Path, md_name: str, *, browser: Any = None, allow_missing_images: bool = False) -> Path:
    """互動頁 → md 與逐拍截圖。回傳 md 路徑。

    截圖放在 `out_dir/pdf-img/<md 檔名去副檔名>/`，每個版本的 md 各用一個子目錄（output-spec 要求新舊版並存）；
    重產只替換這份 md 自己的子目錄，其他版本的子目錄與 `pdf-img/` 底下其他檔案不動。

    截圖與 md 先產生在 `out_dir/_build_tmp_<pid>_…/`（每次一個，同時產兩版也不互撞），全部驗證成功才替換正式的圖片子目錄與 md；
    中途失敗（含 KeyboardInterrupt）時，原有的 md 與圖片還原，暫存區清掉。只有「還原也失敗」時才保留
    暫存區與舊圖備份，並在 stderr 印出備份路徑。不做下次啟動時的交易恢復：md 與 pdf-img 都是互動頁的
    衍生物，壞了重產即可。

    `browser` 傳入已啟動的 Playwright browser 時沿用（同一個 process 只能有一個 sync Playwright）；
    省略時自己啟動 headless chromium。

    圖片載入失敗時預設停止並列出是哪幾張；`allow_missing_images=True` 時照樣產出（截圖是替代卡片，md 另寫一行
    卡片上的字），並在 stderr 逐張列出。缺值與 JS 例外不受影響。
    """
    check_md_name(md_name)  # stem 是圖片子目錄名，不合格的名稱會讓版本互相覆寫或圖片路徑失效
    stem = md_name.removesuffix(".md")
    _fa()  # 缺少 research-report-output 時在動任何檔案之前就停下
    page = page.resolve()
    if not page.is_file():
        raise FileNotFoundError(f"找不到互動頁：{page}")
    source = page.read_text(encoding="utf-8")
    out_dir = out_dir.resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    # 暫存目錄每次一個（同一個資料夾同時產兩版也不互刪）；上次被強制終止留下的，process 已不在才清
    clean_stale_tmp(out_dir)
    tmp = Path(tempfile.mkdtemp(prefix=f"{BUILD_TMP_PREFIX}{os.getpid()}_", dir=out_dir))
    (tmp / TMP_MARKER_NAME).write_text(tmp_marker(os.getpid()), encoding="utf-8")
    new_img = tmp / "pdf-img"
    new_img.mkdir(parents=True)
    publish = _PublishState()
    page_html: Path | None = None
    try:
        page_html = write_shell(page, source, "_build_")
        if browser is None:
            from playwright.sync_api import sync_playwright

            with sync_playwright() as pw:
                chromium = pw.chromium.launch(headless=True)
                try:
                    meta, tag_levels, steps = _run(chromium, page_html, new_img, allow_missing_images)
                finally:
                    chromium.close()
        else:
            meta, tag_levels, steps = _run(browser, page_html, new_img, allow_missing_images)
        new_md = tmp / md_name
        new_md.write_text(_compose(meta, tag_levels, steps, f"pdf-img/{stem}"), encoding="utf-8")
        final_img = out_dir / "pdf-img" / stem
        return _publish(new_img, new_md, final_img, out_dir / md_name, tmp / "backup", publish)
    finally:
        if page_html is not None:
            page_html.unlink(missing_ok=True)
        if not publish.keep_tmp:  # 還原失敗時，備份是唯一的舊圖，不刪
            shutil.rmtree(tmp, ignore_errors=True)


BUILD_TMP_PREFIX = "_build_tmp_"


def pid_alive(pid: int) -> bool:
    """這個 process 還在不在。拿不準時回 True（寧可留著殘留檔，也不刪掉別人正在用的）。"""
    if pid <= 0:
        return False
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
        kernel32.OpenProcess.restype = wintypes.HANDLE
        kernel32.GetExitCodeProcess.argtypes = (wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD))
        kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
        handle = kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return ctypes.get_last_error() == 5  # 拒絕存取：process 存在，只是不能查
        try:
            code = wintypes.DWORD()
            if not kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
                return True
            return code.value == 259  # STILL_ACTIVE
        finally:
            kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)  # POSIX：signal 0 只檢查存在與否
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


# 工具自己產生的東西都帶標記，清除前一定要讀到：名稱像、但讀不到標記的（使用者自己的檔案）一律不碰
_MARKER_TOOL = "product-technology-walkthrough"
_SHELL_MARKER = re.compile(rf"<!-- {_MARKER_TOOL} 中間檔 prefix=(\S+) pid=(\d+) -->")
TMP_MARKER_NAME = ".ptw-build-tmp"
_TMP_MARKER = re.compile(rf"{_MARKER_TOOL} 暫存目錄 pid=(\d+)")


def shell_marker(prefix: str, pid: int) -> str:
    """中間檔的第一行。放在 doctype 之前的註解不影響標準模式（HTML 規格的 initial insertion mode）。"""
    return f"<!-- {_MARKER_TOOL} 中間檔 prefix={prefix} pid={pid} -->"


def tmp_marker(pid: int) -> str:
    """暫存目錄裡標記檔的內容。"""
    return f"{_MARKER_TOOL} 暫存目錄 pid={pid}"


def _marked_pid(path: Path, prefix: str) -> int | None:
    """讀得到這支工具的標記時回傳其中的 pid；不是一般檔案、讀不到或對不上時回傳 None。"""
    if not path.is_file() or path.is_symlink():
        return None
    try:
        with path.open(encoding="utf-8") as fh:
            first = fh.readline(300)
    except (OSError, UnicodeDecodeError):
        return None
    m = _SHELL_MARKER.fullmatch(first.rstrip("\r\n"))
    return int(m.group(2)) if m and m.group(1) == prefix else None


def _marked_tmp_pid(path: Path) -> int | None:
    """暫存目錄：是真的目錄（不是連結），而且裡面有標記檔時回傳其中的 pid。"""
    marker = path / TMP_MARKER_NAME
    if not path.is_dir() or path.is_symlink() or not marker.is_file():
        return None
    try:
        m = _TMP_MARKER.fullmatch(marker.read_text(encoding="utf-8").strip())
    except (OSError, UnicodeDecodeError):
        return None
    return int(m.group(1)) if m else None


def _stale(pid: int | None, name_pid: str) -> bool:
    """標記的 pid 要和檔名一致、不是自己，而且那個 process 已經不在。"""
    return pid is not None and str(pid) == name_pid and pid != os.getpid() and not pid_alive(pid)


def clean_stale_shells(directory: Path, prefix: str) -> None:
    """清掉這支工具（prefix）先前被強制終止時留下的中間檔：名稱、第一行標記、pid 已不在，三者都成立才刪。"""
    name = re.compile(rf"{re.escape(prefix)}(\d+)_[^/\\]*\.html")
    with contextlib.suppress(OSError):
        for path in directory.iterdir():
            m = name.fullmatch(path.name)
            if m and _stale(_marked_pid(path, prefix), m.group(1)):
                with contextlib.suppress(OSError):
                    path.unlink()


def clean_stale_tmp(out_dir: Path) -> None:
    """清掉 build 先前被強制終止時留下的暫存目錄：名稱、標記檔、pid 已不在，三者都成立才刪。

    還原失敗時保留的備份（有 RESTORE_FAILED.txt）不刪。
    """
    name = re.compile(rf"{re.escape(BUILD_TMP_PREFIX)}(\d+)_.*")
    with contextlib.suppress(OSError):
        for path in out_dir.iterdir():
            m = name.fullmatch(path.name)
            if m and _stale(_marked_tmp_pid(path), m.group(1)) and not (path / "RESTORE_FAILED.txt").exists():
                with contextlib.suppress(OSError):
                    shutil.rmtree(path)


def write_shell(page: Path, source: str, prefix: str) -> Path:
    """包上外殼的中間檔，放在互動頁的同一層（相對路徑的圖片才讀得到）。

    檔名 `<prefix><pid>_<亂數>.html`、第一行是 shell_marker()：同時跑也不互撞；被強制終止留下的，
    下一次執行時由 clean_stale_shells() 確認標記後清掉。
    """
    clean_stale_shells(page.parent, prefix)
    fd, name = tempfile.mkstemp(prefix=f"{prefix}{os.getpid()}_", suffix=".html", dir=page.parent)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(shell_marker(prefix, os.getpid()) + "\n" + wrap_fragment(source))
    return Path(name)


def _relative(url: str, base: Path) -> str:
    """file:// 網址改寫成相對於互動頁所在目錄的路徑（與頁面原始碼寫的一致）；其他網址照原樣。"""
    parsed = urlparse(url)
    if parsed.scheme != "file":
        return url
    path = Path(unquote(parsed.path.lstrip("/") if os.name == "nt" else parsed.path))
    try:
        return path.resolve().relative_to(base.resolve()).as_posix()
    except ValueError:
        return str(path)


# 頁面載入完之後，等圖片載入（或失敗）最多這麼久；圖片主機接受連線卻不回應時，逾時的圖視同載入失敗
IMAGE_TIMEOUT_MS = 20_000

# 在頁面的程式執行前裝好：每一張圖的 error 事件（任何引擎版本、缺檔、壞檔、壞掉的 data URI 都會觸發）
# 在引擎把圖換成替代卡片之前，先記下來源、出現的拍與 caption（photo() 把 caption 畫在圖的下一個元素）
IMAGE_HOOK = """(() => {
  const seen = window.__ptwImageErrors = [];
  window.addEventListener('error', ev => {
    const t = ev.target;
    if (!t || !t.tagName || !['image', 'img'].includes(t.tagName.toLowerCase())) return;
    const src = t.getAttribute('href') || t.getAttribute('xlink:href') || t.getAttribute('src') || '';
    const cap = t.nextElementSibling;
    let url = src;
    try { url = new URL(src, document.baseURI).href; } catch (e) { /* 留原字串 */ }
    seen.push({ src, url, on: (t.dataset && t.dataset.on) || '', off: (t.dataset && t.dataset.off) || '',
      caption: cap && cap.tagName.toLowerCase() === 'text' ? cap.textContent : '',
      timeout: !!(t.dataset && t.dataset.ptwTimeout) });
  }, true);
})();"""

# 逾時的圖：標記後送一個 error 事件，引擎照樣換成替代卡片，上面的 hook 也照樣記下
_EXPIRE_IMAGES = """urls => {
  for (const im of document.querySelectorAll('image, img')) {
    const src = im.getAttribute('href') || im.getAttribute('src') || '';
    let url = src;
    try { url = new URL(src, document.baseURI).href; } catch (e) { /* 留原字串 */ }
    if (urls.includes(url)) { im.dataset.ptwTimeout = '1'; im.dispatchEvent(new Event('error')); }
  }
}"""


def _source_label(src: str, base: Path) -> str:
    """圖片來源的寫法：data URI 寫型別與長度（內容太長、前段又常常一樣），其他寫頁面上的路徑或網址。"""
    if src.startswith("data:"):
        mime = src[5:].split(",", 1)[0].split(";", 1)[0] or "（未標型別）"
        return f"data:{mime}，{len(src)} 字元"
    return _relative(src, base) if src.startswith("file:") else src


def _beats_shown(on: str, off: str, outline: list[tuple[int, int]]) -> str:
    """場景字串 on／off → 「步驟 1 第 1–2 拍、步驟 2 第 1 拍」；outline 是 [(步號, 拍數)]。"""
    def key(s: str) -> float:
        try:
            n, b = (int(x) for x in s.split("."))
        except ValueError:
            return float("nan")
        return n * 10 + b

    start, end = key(on), (key(off) if off else float("inf"))
    parts = []
    for n, beats in outline:
        shown = [b for b in range(1, beats + 1) if start <= n * 10 + b < end]
        if shown:
            span = f"{shown[0]}–{shown[-1]}" if len(shown) > 1 else f"{shown[0]}"
            parts.append(f"步驟 {n} 第 {span} 拍")
    return "、".join(parts) or f"不在任何一拍（on={on!r}）"


class PageWatch:
    """收集頁面的 JS 例外、console 的缺值與圖片載入失敗；build 與 print_pdf 共用同一套判定。"""

    def __init__(self, pg: Any, base: Path) -> None:
        self.errors: list[str] = []
        self.missing: list[str] = []
        self.base = base
        self.failed_requests: dict[str, str] = {}  # 網址 → 瀏覽器回報的原因
        self.pending: set[str] = set()  # 還沒有結果的圖片請求
        self.timed_out: list[str] = []
        pg.add_init_script(IMAGE_HOOK)
        pg.on("pageerror", lambda e: self.errors.append(str(e)))
        pg.on("console", self._console)
        pg.on("request", self._request)
        pg.on("requestfinished", lambda r: self.pending.discard(r.url))
        pg.on("requestfailed", self._request_failed)
        pg.on("response", self._response)

    def _console(self, m: Any) -> None:
        if m.type == "error" and MISSING.match(m.text):
            self.missing.append(m.text)

    def _request(self, request: Any) -> None:
        if request.resource_type == "image":
            self.pending.add(request.url)

    def _request_failed(self, request: Any) -> None:
        self.pending.discard(request.url)
        if request.resource_type == "image":
            self.failed_requests.setdefault(request.url, str(request.failure))

    def _response(self, response: Any) -> None:
        if response.request.resource_type == "image" and response.status >= 400:
            self.failed_requests.setdefault(response.url, f"HTTP {response.status}")

    def open(self, pg: Any, url: str) -> None:
        """開啟頁面並等圖片：最多等 IMAGE_TIMEOUT_MS，逾時還沒回應的圖視同載入失敗（換成替代卡片）。

        JS 例外在這裡就回報原因，不等逾時。
        """
        from playwright.sync_api import TimeoutError as PlaywrightTimeout

        pg.goto(url, wait_until="domcontentloaded")
        self._raise_if_script_failed(pg)
        try:
            pg.wait_for_load_state("load", timeout=IMAGE_TIMEOUT_MS)
        except PlaywrightTimeout:
            hung = sorted(self.pending)
            if hung:  # 字型之類的其他資源卡住不算；只處理圖片
                self.timed_out = hung
                pg.evaluate(_EXPIRE_IMAGES, hung)
        self._raise_if_script_failed(pg)

    def _raise_if_script_failed(self, pg: Any) -> None:
        pg.evaluate("0")  # 來回一次，讓載入期間的事件都送到
        if self.errors:
            raise RuntimeError("頁面載入時發生 JS 例外：" + "；".join(dict.fromkeys(self.errors)))
        if not pg.evaluate("typeof window.walkthrough !== 'undefined'"):
            raise RuntimeError("頁面沒有 window.walkthrough，不是互動頁，或引擎區塊不完整")

    def _image_reports(self, pg: Any) -> list[str]:
        outline = [(int(n), int(b)) for n, b in pg.evaluate("walkthrough.steps.map(s => [s.n, s.beats.length])")]
        seconds = IMAGE_TIMEOUT_MS / 1000
        reports: list[str] = []
        reported: set[str] = set()
        for item in pg.evaluate("window.__ptwImageErrors || []"):
            reported.add(item["url"])
            if item["timeout"]:
                reason = f"逾時：{seconds:g} 秒沒有回應"
            else:
                reason = self.failed_requests.get(item["url"], "檔案無法解碼：損壞或不是圖片")
            where = _beats_shown(item["on"], item["off"], outline) if item["on"] else "不是用 photo() 放的圖"
            caption = re.sub(r"\s+", " ", item["caption"]).strip() or "（沒有 caption）"  # 一張圖一行
            reports.append(f"{where}的圖「{caption}」（來源：{_source_label(item['src'], self.base)}）載入失敗（{reason}）")
        # 不是 <image>／<img> 的圖片請求（例如 CSS 背景）：只有網址可以指
        for url, reason in self.failed_requests.items():
            if url not in reported:
                reports.append(f"圖片 {_relative(url, self.base)} 載入失敗（{reason}）")
        for url in self.timed_out:
            if url not in reported:
                reports.append(f"圖片 {_relative(url, self.base)} 載入失敗（逾時：{seconds:g} 秒沒有回應）")
        return list(dict.fromkeys(reports))

    def raise_if_problems(self, pg: Any, allow_missing_images: bool = False) -> list[str]:
        """有問題就 raise；回傳改用替代卡片的圖（只有 allow_missing_images=True 時才會非空）。

        allow_missing_images 只放行圖片：JS 例外與缺值照樣停止。
        """
        pg.evaluate("0")
        if self.errors:
            raise RuntimeError("頁面錯誤：" + "；".join(dict.fromkeys(self.errors)))
        if self.missing:
            raise ValueError("頁面有缺值：" + "；".join(dict.fromkeys(self.missing)))
        images = self._image_reports(pg)
        if images and not allow_missing_images:
            raise RuntimeError(
                "；".join(images) + "。請確認圖片路徑（相對於互動頁所在目錄）；"
                f"確認要用替代卡片交付時，加 {ALLOW_MISSING_IMAGES}"
            )
        return images


ALLOW_MISSING_IMAGES = "--allow-missing-images"


def report_fallback_images(images: list[str]) -> None:
    """帶 --allow-missing-images 時，逐張列出改用替代卡片的圖（stderr），不靜默。"""
    for image in images:
        print(f"替代卡片：{image}", file=sys.stderr)


def parse_cli(argv: list[str], positional: int) -> tuple[list[str], bool] | None:
    """拆出位置參數與 --allow-missing-images；格式不對回傳 None（呼叫端印用法、回 2）。"""
    args = argv[1:]
    allow = ALLOW_MISSING_IMAGES in args
    rest = [a for a in args if a != ALLOW_MISSING_IMAGES]
    if len(rest) != positional or any(a.startswith("--") for a in rest):
        return None
    return rest, allow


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


def _run(
    browser: Any, page_html: Path, img_dir: Path, allow_missing_images: bool = False
) -> tuple[dict[str, Any], dict[str, int], list[dict[str, Any]]]:
    ctx = browser.new_context(
        viewport={"width": 1180, "height": 1000},
        reduced_motion="reduce",
        color_scheme="light",
        device_scale_factor=2,
    )
    try:
        pg = ctx.new_page()
        watch = PageWatch(pg, page_html.parent)
        watch.open(pg, page_html.as_uri())  # 等圖片載入或失敗；逾時的圖視同載入失敗
        meta = pg.evaluate("walkthrough.meta")
        tags = pg.evaluate("walkthrough.tags")
        outline = pg.evaluate(
            "walkthrough.steps.map(s => ({ n: s.n, act: s.act, beats: s.beats.length, sources: s.sources || [] }))"
        )
        tag_levels = {v["name"]: v["level"] for v in tags.values()}
        steps = _capture(pg, outline, tag_levels, img_dir, meta.get("supLabel") or DEFAULT_SUP_LABEL)
        # 腳本自己的欄位檢查在擷取途中先跑（訊息指到步與拍）；頁面 console 的缺值與 print_pdf 同一套判定
        report_fallback_images(watch.raise_if_problems(pg, allow_missing_images))
        return meta, tag_levels, steps
    finally:
        ctx.close()


def force_utf8_stdio() -> None:
    """stdout／stderr 一律 UTF-8：被管線接走時 Windows 用 locale 編碼（cp950），印不出 − 這類字元。"""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(encoding="utf-8")


def one_line(exc: BaseException) -> str:
    """例外的第一行；Playwright 的錯誤後面會接一大段 log，只留第一行。"""
    text = str(exc).strip()
    return text.splitlines()[0] if text else type(exc).__name__


def main(argv: list[str]) -> int:
    force_utf8_stdio()
    parsed = parse_cli(argv, 3)
    if parsed is None:
        print(f"用法：python build_walkthrough_md.py <互動頁.html> <輸出資料夾> <md 檔名> [{ALLOW_MISSING_IMAGES}]", file=sys.stderr)
        return 2
    (page_arg, out_arg, md_name), allow = parsed
    page, out_dir = Path(page_arg), Path(out_arg)
    try:
        from playwright.sync_api import Error as PlaywrightError
    except ImportError:
        print("停止產出：這個環境沒有 Playwright，無法產 md（方法檔 5.4）", file=sys.stderr)
        return 1
    try:
        md = build(page, out_dir, md_name, allow_missing_images=allow)
    except MissingDependencyError:
        print("找不到同一個 plugin 內的 research-report-output，無法產 md；PDF 改用 scripts/print_pdf.py", file=sys.stderr)
        return 1
    except (ValueError, RuntimeError, OSError, PlaywrightError) as exc:
        print(f"停止產出：{one_line(exc)}", file=sys.stderr)
        return 1
    text = md.read_text(encoding="utf-8")
    print(f"steps={len(re.findall(r'^### ', text, re.MULTILINE))} beats={len(re.findall(r'^\*\*第 ', text, re.MULTILINE))} md={md}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
