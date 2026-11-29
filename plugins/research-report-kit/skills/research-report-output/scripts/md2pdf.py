#!/usr/bin/env python3
"""
md2pdf.py — 把研究報告 Markdown 轉成「機構研究報告風」PDF（繁體中文）

用法:
    python3 md2pdf.py 報告.md                 # 產出 報告.pdf（同目錄）
    python3 md2pdf.py 報告.md -o out.pdf
    python3 md2pdf.py 報告.md --no-toc        # 不產目錄頁
    python3 md2pdf.py 報告.md --keep-html     # 保留中繼 HTML 供除錯

Markdown 需以 YAML front matter 開頭（欄位見 SKILL.md）：

    ---
    title: 〈公司名〉〈代號〉個股深度研究報告
    subtitle: 一句話講清楚核心論點與方法
    type: 個股深度研究            # 個股深度研究 / 產業供應鏈研究 / 輪動掃描週報 / 企業與產業研究
    ticker: TWSE:0000
    version: v1.0
    date: 2026-08-06
    price_asof: 2026-08-05 正常盤收盤
    footer_right: 個人研究筆記 · 非投資建議   # 選填，頁尾右欄
    disclaimer: 〈封面免責條款全文〉          # 選填，覆蓋預設值
    author: 〈你的名字或機構〉
    framework: 〈你的方法論文件名 vX.Y〉
    rating: 〈分批布局／觀察／回避〉
    kpi:
      - {label: 現價, value: "NT$28.5", note: "2026-08-05 收盤"}
      - {label: 三情境區間, value: "34–41", note: 熊／基準／牛, tone: bull}
      - {label: 期望值 EV, value: "37", note: 機率加權}
      - {label: 熊情境下檔, value: "-18%", note: 論點失效時, tone: bear}
    ---

支援的區塊語法（pandoc fenced_divs）：
    ::: bull      多方論點框
    ::: bear      空方／風險框
    ::: caveat    Caveats／資料限制框
    ::: note      一般提示框
    ::: page      強制分頁（空 div 即可）

依賴：pandoc、playwright(chromium)、pypdf、PyYAML
"""

import argparse
import warnings

warnings.filterwarnings("ignore")

import html
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

try:
    import yaml
except ImportError:
    sys.exit("缺少 PyYAML：pip install pyyaml --break-system-packages")

ASSETS = Path(__file__).resolve().parent.parent / "assets"
CSS_PATH = ASSETS / "report.css"

BOX_CLASSES = {"bull", "bear", "caveat", "note"}
DISCLAIMER = ("本報告為個人研究筆記，非投資建議，不構成任何證券之要約或招攬。"
              "所有估值與情境為作者依公開資訊所做之推估，可能與實際結果重大不同。"
              "報告內市場數據以封面所列基準日為準，其後之價格變動未反映於本文結論。")


class FrontMatterError(ValueError):
    """front matter 讀不出來；產檔器據此停止，不用預設封面頂替。"""


class RenderError(RuntimeError):
    """渲染結果不完整（例如圖片載入失敗、頁面載入逾時）；不輸出 PDF。"""


class BrowserLaunchError(RuntimeError):
    """Chromium 啟動不了（多半是沒執行 playwright install chromium）。"""


# 缺套件時的一行提示，依 output-spec 第六章降級表
_MISSING_PACKAGE_HINT = {
    "playwright": ("缺少 playwright 套件：先 pip install playwright --break-system-packages，"
                   "再 playwright install chromium；仍失敗可用 --keep-html 保留 HTML 交付，並註明 PDF 未產出"),
    "pypdf": "缺少 pypdf 套件（合併封面、目錄與內文用）：pip install pypdf --break-system-packages",
}


# ---------------------------------------------------------------- front matter
class _StringLoader(yaml.SafeLoader):
    """純量一律保留成字串，只認 null。

    front matter 的值全是要原樣印在封面的文字：`ticker: 0050` 在 YAML 1.1 是八進位 40，
    `version: 1.10` 是浮點 1.1，`date` 會變成 date 物件。這裡不做這些轉換。
    """


_StringLoader.yaml_implicit_resolvers = {
    first: [(tag, rx) for tag, rx in resolvers if tag == "tag:yaml.org,2002:null"]
    for first, resolvers in yaml.SafeLoader.yaml_implicit_resolvers.items()
}

_FRONT_MATTER = re.compile(r"---[ \t]*\r?\n(.*?)\r?\n---[ \t]*(?:\r?\n|$)", re.DOTALL)
# YAML 的 key：任何非空白、非 YAML 指示字元開頭的字（含中文 key「標題: …」），後接半形冒號
_YAML_KEY_LINE = re.compile(r"^[^\s#:\-?\[\]{},&*!|>'\"%@`][^:\n]*?[ \t]*:(?:[ \t]|$)")


def split_front_matter(text: str):
    """拆出開頭的 YAML front matter；BOM 與前置空行不影響辨識。

    沒有 front matter 時回傳 ({}, text)。看得到 front matter 卻讀不出來（未閉合、
    YAML 語法錯、不是 key: value 對照表）時 raise FrontMatterError。
    """
    stripped = text.lstrip("﻿")
    stripped = stripped[len(stripped) - len(stripped.lstrip(" \t\r\n")):]
    if not re.match(r"---[ \t]*\r?\n", stripped):
        return {}, text
    m = _FRONT_MATTER.match(stripped)
    if not m:
        first = next((ln for ln in stripped.splitlines()[1:] if ln.strip()), "")
        if _YAML_KEY_LINE.match(first):
            raise FrontMatterError("front matter 開頭的 --- 沒有對應的結尾 ---")
        return {}, text  # 開頭的 --- 只是分隔線
    try:
        meta = yaml.load(m.group(1), Loader=_StringLoader)  # SafeLoader 子類別，不建構任意物件
    except yaml.YAMLError as exc:
        raise FrontMatterError(f"front matter 的 YAML 無法解析：{exc}") from exc
    if meta is None:
        meta = {}
    if not isinstance(meta, dict):
        raise FrontMatterError("front matter 必須是 key: value 對照表")
    _check_kpi(meta)
    return meta, stripped[m.end():]


_KPI_KEYS = ("label", "value", "note", "tone")


def _check_kpi(meta: dict) -> None:
    """KPI 卡的結構檢查：kpi 是清單、每張卡是對照表、key 只能是 label／value／note／tone。

    未加引號的 `note: 合計 NT$1,234 億` 在 flow mapping 裡會被半形逗號切成兩個 key，
    `kpi_html()` 只讀已知欄位，多出來的那段會靜默消失，所以在這裡擋下。
    """
    kpis = meta.get("kpi")
    if kpis is None:
        return
    if not isinstance(kpis, list):
        raise FrontMatterError("front matter 的 kpi 必須是清單（每張卡一行「- {label: …, value: …}」）")
    for i, card in enumerate(kpis, start=1):
        if not isinstance(card, dict):
            raise FrontMatterError(f"front matter 的 kpi 第 {i} 張卡不是 key: value 對照表：{card!r}")
        extra = [str(key) for key in card if key not in _KPI_KEYS]
        if extra:
            raise FrontMatterError(
                f"front matter 的 kpi 第 {i} 張卡有未知的 key：{'、'.join(extra)}"
                f"（只接受 {'、'.join(_KPI_KEYS)}；值含半形逗號時請整段加雙引號）"
            )


# ---------------------------------------------------------------- md -> html
# pandoc markdown 預設開著一批會把「一般文字」改寫成別的結構的擴充。逐一評估後，四份模板與範例
# 都沒用到的全部關掉（關掉前後轉出的 HTML 逐份比對；有差異的兩項是既有的錯誤轉換）：
#   yaml_metadata_block  內文的「--- / 文字 / ---」被當 metadata 整段吞掉（front matter 由本檔自己切）
#   multiline_tables、simple_tables、grid_tables  「--- / 文字 / ---」與一排短橫線變成表格
#   pandoc_title_block   front matter 後第一行以 % 開頭被吞成標題
#   citations            「@6.8 兆」變成引用（範例 T1 表原本就被轉錯）
#   tex_math_dollars     兩個 NT$ 之間被當成數學式（範例 6.2 表頭原本就被轉錯）
#   subscript、superscript、line_blocks、raw_tex、latex_macros、definition_lists、inline_notes、
#   table_captions、example_lists
# fancy_lists 保留：它多認「1)」「(1)」「(a)」「i.」這類報告常用的清單編號，清單項文字照常顯示；
# 但編號樣式會依 <ol type> 呈現，「1)」「(1)」在 PDF 上顯示成「1.」，括號不會保留。
# fa_check 的段落與標題判定以這個格式的實測結果為準。
_PANDOC_FORMAT = (
    "markdown"
    "-yaml_metadata_block-multiline_tables-simple_tables-grid_tables-pandoc_title_block"
    "-example_lists-citations-tex_math_dollars-subscript-superscript-line_blocks-raw_tex"
    "-latex_macros-definition_lists-inline_notes-table_captions"
    "+pipe_tables+fenced_divs+task_lists+footnotes+raw_html+strikeout+auto_identifiers"
)

# 放錯位置的 front matter：內文裡以 --- 包起來、第一行是 front matter 欄位（output-spec 第二章）的區塊
_FRONT_MATTER_KEYS = (
    "title|subtitle|type|market|ticker|version|date|price_asof|author|framework|methodology_version"
    "|research_question|as_of|strategy_type|holding_horizon_months|forecast_horizon_years|valuation_methods"
    "|expectations_status|decision_status|decision_policy_source|edge_status|rating|footer_right"
    "|disclaimer|baseline_of|kpi"
)
_FRONT_MATTER_KEY_LINE = re.compile(rf"^(?:{_FRONT_MATTER_KEYS})[ \t]*:(?:[ \t]|$)")
_DASH_LINE = re.compile(r"^ {0,3}---[ \t]*$")


def check_misplaced_front_matter(md_body: str) -> None:
    """內文裡出現長得像 front matter 的 --- 區塊時 raise：front matter 必須在檔案開頭。

    放錯位置的 front matter 不會被當成 metadata，會在 PDF 變成一段文字或標題，封面則退回預設值。
    """
    lines = md_body.split("\n")
    fence: str | None = None
    for i, line in enumerate(lines):
        opener = _MD_FENCE.match(line)
        if fence is not None:
            if opener and line.strip().startswith(fence) and set(line.strip()) == {fence[0]}:
                fence = None
            continue
        if opener:
            fence = opener.group(1)
            continue
        if not _DASH_LINE.match(line) or i + 1 >= len(lines) or not _FRONT_MATTER_KEY_LINE.match(lines[i + 1]):
            continue
        for j in range(i + 1, len(lines)):
            if not lines[j].strip():
                break
            if _DASH_LINE.match(lines[j]):
                keys = sorted({m.group(0).split(":")[0].strip() for k in range(i + 1, j)
                               if (m := _FRONT_MATTER_KEY_LINE.match(lines[k]))})
                raise FrontMatterError(
                    f"內文第 {i + 1} 行起有放錯位置的 front matter（欄位：{'、'.join(keys)}）；"
                    "front matter 必須放在檔案開頭，前面只能有空行")


def md_to_html(md_body: str) -> str:
    if not shutil.which("pandoc"):
        sys.exit("找不到 pandoc，請先安裝（apt-get install -y pandoc）")
    p = subprocess.run(
        ["pandoc", "-f", _PANDOC_FORMAT, "-t", "html5", "--no-highlight", "--wrap=none"],
        input=protect_table_code_pipes(md_body), capture_output=True, text=True,
        encoding="utf-8", check=False,
    )
    # encoding 必填：不指定時 text=True 會走 locale.getpreferredencoding()。
    # Linux／macOS 容器多半是 UTF-8 所以不會出事，但中文 Windows 是 cp950、
    # 西文 Windows 是 cp1252，兩者都編不出報告裡到處都有的 − ≤ ≥ → 而拋
    # UnicodeEncodeError（Windows 開了 UTF-8 mode 則不受影響）。
    if p.returncode != 0:
        sys.exit(f"pandoc 轉檔失敗：\n{p.stderr}")
    return p.stdout.replace(_PIPE_MARK, "|")


# pipe table 儲存格 code span 裡的 `\|` 先換成這個私用區字元，pandoc 轉完再換回 `|`。
# pandoc 的 pipe_tables 靠 `\|` 判斷不切欄，但 code span 裡的反斜線會原樣留在輸出；
# GFM 的規則是格內的 `\|` 一律還原成 `|`。在 Markdown 這一側處理，raw HTML 表格與 fence 不受影響。
_PIPE_MARK = ""
_MD_FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})")
_CONTAINER = re.compile(r"^(?:[ \t]*>)*[ \t]*")  # 引述前綴與縮排（清單裡的表格）
_UNESCAPED_PIPE = re.compile(r"(?<!\\)\|")
_DELIMITER_CELL = re.compile(r"\s*:?-+:?\s*")
_MD_CODE_SPAN = re.compile(r"(?<!\\)(`+)(?!`)(.+?)(?<!`)\1(?!`)")


def _container_end(line: str) -> int:
    m = _CONTAINER.match(line)
    return m.end() if m else 0


def _row_cells(content: str) -> list[str]:
    body = content.strip().removeprefix("|")
    if body.endswith("|") and not body.endswith("\\|"):
        body = body[:-1]
    return _UNESCAPED_PIPE.split(body)


def _is_table_start(header: str, delimiter: str) -> bool:
    if not (_UNESCAPED_PIPE.search(header) and _UNESCAPED_PIPE.search(delimiter)):
        return False
    cells = _row_cells(delimiter)
    return all(_DELIMITER_CELL.fullmatch(c) for c in cells) and len(cells) == len(_row_cells(header))


_LIST_ITEM = re.compile(r"^[ \t]*(?:[-*+]|\d+\.)(?:[ \t]+|$)")


def protect_table_code_pipes(md: str) -> str:
    """只處理 pandoc 真的會轉成 pipe table 的區塊。

    不動的：fence 與縮排 4 格的程式碼區塊（清單內容除外）、raw HTML 表格，以及段落後面
    沒空行就接的「假表格」——pandoc 會把它併進段落，不是表格。
    """
    lines = md.split("\n")
    contents = [line[_container_end(line):] for line in lines]
    fence: str | None = None
    in_table = False
    in_list = False
    prev_blank = True
    for i, content in enumerate(contents):
        raw = lines[i]
        was_blank, prev_blank = prev_blank, not raw.strip()
        if _LIST_ITEM.match(raw):
            in_list = True
        elif raw.strip() and not raw[:1].isspace() and was_blank:
            in_list = False
        opener = _MD_FENCE.match(content)
        if fence is not None:
            if opener and content.strip().startswith(fence) and set(content.strip()) == {fence[0]}:
                fence = None
            continue
        if opener:
            fence, in_table = opener.group(1), False
            continue
        if not in_table:
            indented_code = was_blank and not in_list and re.match(r"(?: {4}|\t)", raw)
            previous = contents[i - 1].strip() if i > 0 else ""
            after_paragraph = not was_blank and previous != "" and not previous.startswith("#")
            in_table = (not indented_code and not after_paragraph and i + 1 < len(lines)
                        and _is_table_start(content, contents[i + 1]))
        elif not (content.strip() and _UNESCAPED_PIPE.search(content)):
            in_table = False
        if in_table:
            fixed = _MD_CODE_SPAN.sub(
                lambda m: m.group(1) + m.group(2).replace("\\|", _PIPE_MARK) + m.group(1), content)
            lines[i] = lines[i][: len(lines[i]) - len(content)] + fixed
    return "\n".join(lines)


_TABLE = re.compile(r"<table\b.*?</table>", re.DOTALL)
_CELL = re.compile(r"(<t[dh]\b[^>]*>)(.*?)(</t[dh]>)", re.DOTALL)


LONG_TOKEN = 24     # 不含空白的 ASCII 串超過這個長度才加斷點
_WBR_EVERY = 16     # 沒有標點可斷時，每隔幾個字元補一個斷點
_LONG_ASCII = re.compile(rf"[\x21-\x3b\x3d\x3f-\x7e]{{{LONG_TOKEN + 1},}}")
_ENTITY_OR_CHAR = re.compile(r"&(?:#\d+|#x[0-9A-Fa-f]+|[A-Za-z]+);|.", re.DOTALL)
_BREAK_AFTER = set("/.-_?&=#:,;")


def _insert_wbr(token: str) -> str:
    out, run = [], 0
    for piece in _ENTITY_OR_CHAR.findall(token):
        out.append(piece)
        run += 1
        char = html.unescape(piece)
        if char in _BREAK_AFTER or run >= _WBR_EVERY:
            out.append("<wbr>")
            run = 0
    if out and out[-1] == "<wbr>":
        out.pop()
    return "".join(out)


def break_long_tokens(body: str) -> str:
    """在表格儲存格裡的長網址、長識別字加 `<wbr>` 斷點，只加斷點、不改字元。

    表格採自動欄寬，每欄至少是最長「不可斷字串」的寬度；一條長網址就會把表格撐出
    A4 版面，超出的部分被裁掉。用 CSS `overflow-wrap: anywhere` 也能斷，但它會讓
    所有儲存格的最小寬度變成一個字元，寬表裡的短數值（NT$3,809.96）也會被拆行。
    """
    def fix_text(segment: str) -> str:
        return _LONG_ASCII.sub(lambda m: _insert_wbr(m.group(0)), segment)

    def fix_cell(m):
        parts = re.split(r"(<[^>]+>)", m.group(2))
        inner = "".join(p if p.startswith("<") else fix_text(p) for p in parts)
        return m.group(1) + inner + m.group(3)

    return _TABLE.sub(lambda t: _CELL.sub(fix_cell, t.group(0)), body)


def normalise_divs(body: str) -> str:
    """把 ::: bull 之類的 fenced div 轉成 .box.bull；::: page 轉成分頁。"""
    for name in BOX_CLASSES:
        body = re.sub(rf'<div class="{name}"', f'<div class="box {name}"', body)
    body = re.sub(r'<div class="page">\s*</div>', '<div class="page-break"></div>', body)
    return body


def slugify(text: str, used: set) -> str:
    base = re.sub(r"[^\w一-鿿-]+", "-", text.strip()).strip("-").lower() or "sec"
    slug, i = base, 2
    while slug in used:
        slug, i = f"{base}-{i}", i + 1
    used.add(slug)
    return slug


def build_toc(body: str):
    """為 h2/h3 補 id，並回傳 (帶 id 的 body, toc html)。"""
    used, items = set(), []

    def repl(m):
        lvl, attrs, inner = m.group(1), m.group(2), m.group(3)
        text = html.unescape(re.sub(r"<[^>]+>", "", inner)).strip()
        idm = re.search(r'id="([^"]+)"', attrs)
        hid = idm.group(1) if idm else slugify(text, used)
        if not idm:
            attrs = f' id="{hid}"' + attrs
        items.append((lvl, hid, text))
        return f"<h{lvl}{attrs}>{inner}</h{lvl}>"

    body = re.sub(r"<h([23])([^>]*)>(.*?)</h\1>", repl, body, flags=re.DOTALL)
    if not items:
        return body, ""
    lis = "".join(
        f'<li class="lv{lvl}"><a href="#{hid}">{html.escape(txt)}</a></li>'
        for lvl, hid, txt in items
    )
    return body, f'<section class="toc"><h2>目錄</h2><ul>{lis}</ul></section>'


def build_body(md_body: str):
    """內文 Markdown → (內文 HTML, 目錄 HTML)；不含 KPI 卡。"""
    body = normalise_divs(md_to_html(md_body))
    body = break_long_tokens(body)
    return build_toc(body)


# ---------------------------------------------------------------- cover / kpi
def kpi_html(kpis) -> str:
    if not kpis:
        return ""
    cards = []
    for k in kpis:
        # 欄位留空（`note: ,`）在 YAML 是 null；缺 key 與 null 一律當空字串，不印成「None」
        label, value, note, tone = (
            "" if k.get(key) is None else str(k.get(key)) for key in ("label", "value", "note", "tone")
        )
        note_div = f'<div class="note">{html.escape(note)}</div>' if note else ""
        cards.append(
            f'<div class="kpi {tone}">'
            f'<div class="label">{html.escape(label)}</div>'
            f'<div class="value">{html.escape(value)}</div>{note_div}</div>'
        )
    return f'<div class="kpi-grid">{"".join(cards)}</div>'


def cover_html(meta: dict) -> str:
    rows = [
        ("標的", meta.get("ticker")),
        ("市場", {"TW": "台股", "US": "美股", "TW+US": "台股＋美股"}.get(
            str(meta.get("market", "")).strip(), meta.get("market"))),
        ("報告類型", meta.get("type")),
        ("版本", meta.get("version")),
        ("發布日期", meta.get("date")),
        ("市場數據基準日", meta.get("price_asof")),
        ("評等／結論", meta.get("rating")),
        ("基線版標註", meta.get("baseline_of")),
        ("適用框架", meta.get("framework")),
        ("作者", meta.get("author")),
    ]
    trs = "".join(
        f'<tr><td class="k">{k}</td><td class="v">{html.escape(str(v))}</td></tr>'
        for k, v in rows if v
    )
    sub = (f'<div class="cover-sub">{html.escape(str(meta["subtitle"]))}</div>'
           if meta.get("subtitle") else "")
    baseline = (f'<div class="cover-baseline">⚠ 基線版報告：{html.escape(str(meta["baseline_of"]))}'
                f'——本版結論以此事件前／未納入該事件之資訊為基準，事件後須依預定時點修訂</div>'
                if meta.get("baseline_of") else "")
    typ = (f'<div class="cover-type">{html.escape(str(meta["type"]))}</div>'
           if meta.get("type") else "")
    return f"""<section class="cover">
  <div class="cover-top"><div class="cover-kicker">Industry &amp; Equity Research</div></div>
  {typ}
  <h1>{html.escape(str(meta.get("title", "研究報告")))}</h1>
  {sub}
  {baseline}
  <div class="cover-meta">
    <table>{trs}</table>
    <div class="cover-disclaimer">{html.escape(str(meta.get("disclaimer") or DISCLAIMER))}</div>
  </div>
</section>"""


def wrap(css: str, inner: str) -> str:
    return (f"<!DOCTYPE html><html lang=\"zh-Hant\"><head><meta charset=\"utf-8\">"
            f"<style>{css}</style></head><body>{inner}</body></html>")


# ---------------------------------------------------------------- render
FOOTER_TPL = """
<div style="width:100%;font-size:7.5pt;color:#8a94a0;padding:0 16mm;
            font-family:'Noto Sans CJK TC',sans-serif;
            display:flex;justify-content:space-between;border-top:.5px solid #e3e6ea;
            padding-top:2mm;">
  <span>{left}</span>
  <span>第 <span class="pageNumber"></span> / <span class="totalPages"></span> 頁</span>
  <span>{right}</span>
</div>"""


# img.decode() 對載入失敗的圖片會 reject；沒有固有尺寸的 SVG 仍會 resolve，不誤判
BROKEN_IMAGES_JS = """async () => {
  const broken = [];
  for (const img of document.images) {
    if (!img.getAttribute('src')) continue;
    try { await img.decode(); } catch (e) { broken.push(img.getAttribute('src')); }
  }
  return broken;
}"""


def render_pdf(html_str: str, out: Path, footer: str | None, base_dir: Path, timeout_s: float = 30):
    """把 HTML 渲染成 PDF。

    中間 HTML 寫在 base_dir（報告所在目錄）：瀏覽器以「被載入檔案所在目錄」解析
    相對路徑，寫到系統暫存目錄的話，報告裡 `![](fig.png)` 這類相對引用會變破圖，
    而且不丟例外。不用 `<base href>` 是因為它會讓 `#fn1` 等頁內錨點改指向別的文件。
    """
    from playwright.sync_api import Error as PlaywrightError
    from playwright.sync_api import TimeoutError as PlaywrightTimeoutError
    from playwright.sync_api import sync_playwright
    with tempfile.NamedTemporaryFile("w", suffix=".html", prefix=".md2pdf-", dir=base_dir,
                                     delete=False, encoding="utf-8") as f:
        f.write(html_str)
        tmp = Path(f.name)
    try:
        with sync_playwright() as pw:
            try:
                browser = pw.chromium.launch(headless=True)
            except PlaywrightError as exc:
                raise BrowserLaunchError(str(exc).strip().splitlines()[0]) from exc
            page = browser.new_page()
            # as_uri() 處理 Windows 磁碟代號與路徑中的空白、中文
            try:
                page.goto(tmp.as_uri(), wait_until="networkidle", timeout=timeout_s * 1000)
            except PlaywrightTimeoutError as exc:
                browser.close()
                raise RenderError(
                    f"頁面載入逾時（{timeout_s:g} 秒）：通常是遠端圖片或字型連不上、或伺服器不回應；"
                    "改用本機檔案，或以 --timeout 放寬，未產出 PDF") from exc
            broken = page.evaluate(BROKEN_IMAGES_JS)
            if broken:
                browser.close()
                raise RenderError("以下圖片載入失敗（路徑錯誤或檔案不存在），未產出 PDF：\n"
                                  + "\n".join(f"  - {src}" for src in broken))
            page.emulate_media(media="print")
            page.pdf(
                path=str(out), format="A4", print_background=True,
                display_header_footer=bool(footer),
                header_template="<div></div>",
                footer_template=footer or "<div></div>",
                margin={"top": "16mm", "bottom": "18mm" if footer else "16mm",
                        "left": "16mm", "right": "16mm"},
            )
            browser.close()
    finally:
        os.unlink(tmp)


def merge(parts, out: Path):
    from pypdf import PdfWriter
    w = PdfWriter()
    for p in parts:
        w.append(str(p))
    with open(out, "wb") as fh:
        w.write(fh)


# ---------------------------------------------------------------- main
def _force_utf8_stdio() -> None:
    """讓訊息輸出不受系統 locale 影響。

    locale 編碼非 UTF-8 時（中文 Windows 為 cp950、西文 Windows 為 cp1252），
    `print("✓ …")` 會 UnicodeEncodeError，造成「PDF 其實已經產出來了，
    腳本卻以非零離開碼結束」——呼叫端因此分不出成敗。
    """
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            try:
                reconfigure(encoding="utf-8", errors="replace")
            except (ValueError, OSError):  # 少數被重導向的串流不支援，忽略即可
                pass


def main():
    _force_utf8_stdio()
    ap = argparse.ArgumentParser(description="研究報告 Markdown → 機構風 PDF")
    ap.add_argument("md")
    ap.add_argument("-o", "--out")
    ap.add_argument("--no-cover", action="store_true")
    ap.add_argument("--no-toc", action="store_true")
    ap.add_argument("--keep-html", action="store_true")
    ap.add_argument("--timeout", type=float, default=30, help="頁面載入逾時秒數（預設 30）")
    a = ap.parse_args()
    if not a.timeout > 0:  # 也擋掉 nan
        sys.exit(f"md2pdf：--timeout 必須是正數（秒），收到 {a.timeout:g}")

    src = Path(a.md).resolve()
    out = Path(a.out).resolve() if a.out else src.with_suffix(".pdf")
    if not src.is_file():
        sys.exit(f"md2pdf：找不到輸入檔 {src}")
    if out == src:
        sys.exit(f"md2pdf：輸出路徑與輸入檔相同，會覆寫原始 md：{out}（-o 請指定 .pdf 檔）")
    if out.is_dir():
        sys.exit(f"md2pdf：輸出路徑是既有目錄：{out}（-o 請指定 .pdf 檔，不是目錄）")
    if out.suffix.lower() != ".pdf":
        sys.exit(f"md2pdf：輸出路徑必須以 .pdf 結尾：{out}")
    if not out.parent.is_dir():
        sys.exit(f"md2pdf：輸出目錄不存在 {out.parent}")
    try:
        meta, body_md = split_front_matter(src.read_text(encoding="utf-8"))
        check_misplaced_front_matter(body_md)
    except (OSError, UnicodeDecodeError) as exc:
        sys.exit(f"md2pdf：讀不到 {src}：{exc}")
    except FrontMatterError as exc:
        sys.exit(f"md2pdf：{src.name}：{exc}")
    css = CSS_PATH.read_text(encoding="utf-8")

    body, toc = build_body(body_md)
    body = kpi_html(meta.get("kpi")) + body

    front_parts = []
    if not a.no_cover:
        front_parts.append(cover_html(meta))
    if not a.no_toc and toc:
        front_parts.append(toc)

    footer = FOOTER_TPL.format(
        left=html.escape(str(meta.get("title") or "")[:42]),
        right=html.escape(str(meta.get("footer_right") or "個人研究筆記 · 非投資建議")),
    )
    jobs = []  # (html, 檔名, 頁尾)
    if front_parts:
        jobs.append((wrap(css, "".join(front_parts)), "front", None))
    jobs.append((wrap(css, body), "body", footer))
    if a.keep_html:
        # 渲染之前就寫：缺 Chromium 時 HTML 仍可交付（output-spec 第六章降級路徑）
        for page_html, name, _ in jobs:
            (src.parent / f"{src.stem}.{name}.html").write_text(page_html, encoding="utf-8")

    # 套件在寫完 --keep-html 之後才檢查：缺套件時 HTML 仍可交付；缺 pypdf 只在需要合併時才擋
    needed = ["playwright"] + (["pypdf"] if len(jobs) > 1 else [])
    for package in needed:
        try:
            __import__("playwright.sync_api" if package == "playwright" else package)
        except ImportError:
            sys.exit(f"md2pdf：{_MISSING_PACKAGE_HINT[package]}")
    from playwright.sync_api import Error as PlaywrightError

    kept = "已保留 --keep-html 的 HTML" if a.keep_html else "可加 --keep-html 保留 HTML 交付"
    tmpdir = Path(tempfile.mkdtemp())
    try:
        pdfs = []
        for page_html, name, page_footer in jobs:
            pdf = tmpdir / f"{name}.pdf"
            render_pdf(page_html, pdf, page_footer, src.parent, a.timeout)
            pdfs.append(pdf)
        if len(pdfs) == 1:
            shutil.copy(pdfs[0], out)
        else:
            merge(pdfs, out)
    except BrowserLaunchError as exc:
        sys.exit(f"md2pdf：Chromium 無法啟動：先試 playwright install chromium；仍失敗{kept}，"
                 f"並註明 PDF 未產出（output-spec 第六章）。原因：{exc}")
    except RenderError as exc:
        sys.exit(f"md2pdf：{exc}")
    except PlaywrightError as exc:
        sys.exit(f"md2pdf：Chromium 渲染失敗；{kept}。原因：{str(exc).strip().splitlines()[0]}")
    except OSError as exc:
        sys.exit(f"md2pdf：寫不出 {out}：{exc}")
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)
    print(f"✓ 已產出 {out}  ({out.stat().st_size/1024:.0f} KB)")


if __name__ == "__main__":
    main()
