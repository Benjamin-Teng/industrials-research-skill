#!/usr/bin/env python3
"""
fa_check.py — 檢查 Markdown 報告的 F-a（數字密集段落與表格儲存格）

用法:
    python3 fa_check.py 報告.md

規則以 references/formatting-rules.md 的 F1 為準：
    段落  ≥10 個數字 RED；6–9 ORANGE（單句且無推導符號降為 INFO）；
          3–5 且句子數 ≥2 為 YELLOW，否則 INFO。
    表格儲存格（以 <br> 分行，每行各算）≥3 個數字 CELL。

輸出每個命中一行 `<檔名>:<行號>: <級別> <數字數> <前 40 字>`（INFO 不輸出），
最後一行 `fa_check: N hit(s)`。有命中 exit 1，無命中 exit 0，讀不到檔 exit 2。
只用標準函式庫。
"""

from __future__ import annotations

import io
import re
import sys
from dataclasses import dataclass
from pathlib import Path

# --- 不計入的內容：先整段換成空白，再數剩下的數字 ----------------------------
# 總原則：這是守門，模稜兩可的寫法一律算成數值。排除規則只收形式上不可能是數值的寫法，
# 每一條都在 tests/test_fa_check.py 配了「長得像但其實是數值」的反例。

# 真正的 HTML 標籤：`<名稱` 之後只能接 `>`、`/>`，或空白加上字母開頭的屬性。
# 「毛利率 < 30% … ROE > 15%」「g<WACC 時，…才成立 > 同業」都不是標籤。
# 屬性必須是「名稱」或「名稱=值」的序列（值可加引號）：「r<g if 2.5%, … > cap」不是標籤。
_HTML_TAG = re.compile(
    r"</?[A-Za-z][A-Za-z0-9-]*"
    r"(?:\s+[A-Za-z_:][-A-Za-z0-9_:.]*(?:\s*=\s*(?:\"[^\"]*\"|'[^']*'|[^\s\"'=<>`]+))?)*"
    r"\s*/?>"
)
# 行內 code span。跳脫的反引號 \` 不開啟 code span；code 裡的反斜線是字面值，
# 所以結尾的反引號前面可以是反斜線。code 裡獨立的數值照計，只有黏在識別字上的數字不計。
_CODE_SPAN = re.compile(r"(?<!\\)(`+)(?!`)(.+?)(?<!`)\1(?!`)")
_IDENT_DIGITS = re.compile(r"(?<=[A-Za-z_])\d+(?:\.\d+)*")  # EV_0、P_H_i 的 i、x1
# Markdown 跳脫：反斜線＋ASCII 標點在 PDF 上只顯示標點本身（\' → '、\~ → ~、\[ → [）
_ESCAPED_PUNCT = re.compile(r"\\([!-/:-@\[-`{-~])")


def _unescape(text: str) -> str:
    """把 code span 以外的「反斜線＋ASCII 標點」還原成標點本身，讓計數與量長度對齊 PDF。

    表格切欄要在呼叫這個函式之前做完：格內的 `\\|` 靠反斜線才不會被切開。
    """
    out: list[str] = []
    pos = 0
    for m in _CODE_SPAN.finditer(text):
        out.append(_ESCAPED_PUNCT.sub(r"\1", text[pos : m.start()]))
        out.append(m.group())
        pos = m.end()
    out.append(_ESCAPED_PUNCT.sub(r"\1", text[pos:]))
    return "".join(out)

# 數值後面接這些單位時，看起來像代號、出處或列舉的數字其實是數值
_VALUE_UNIT = r"[%％]|萬|億|仟|千|百|元|倍|x\b|[KMB](?![A-Za-z])|pp|bps"
# 幣別代碼與財務指標縮寫：緊貼數字時是數值（USD12.5、EPS3.82），不是規則代號
_VALUE_PREFIX = r"USD|TWD|NTD|RMB|CNY|JPY|EUR|HKD|KRW|GBP|ROE|ROA|EPS|DPS|FCF|OPM|GM|PE|PB|EV"
# 判準（使用者 2026-11-12）：常規路徑（照文件與模板寫報告）會碰到的寫法優先。F1 管「數字（金額、
# 百分比、倍數）」，年份、日期、時間、股票代號不算；為了偏門反例把常見寫法算成數值是過度矯正。
# 年份限 1900–2099；E／F／W／Q／H 期別必須緊貼年份。
_YEAR = r"(?:19|20)\d{2}"
_YEAR_SUFFIX = r"[EeF](?![A-Za-z])|W\d{1,2}(?!\d)|H[12](?![A-Za-z0-9])|Q[1-4](?![A-Za-z0-9])"
_MONTH = r"(?:0?[1-9]|1[0-2])"
_DAY = r"(?:0?[1-9]|[12]\d|3[01])"
# 量詞：「2000 台、1980 人、2050 點」是數量不是年份（後面接的是詞彙時除外，如「2026 台灣」）
_COUNT_WORD = (
    r"台(?![灣股積北中南商幣電達塑泥新化玻光])|人(?![工力才口民類事員均])|點|家|檔|張|股|件|次"
    r"|個|座|片|顆|噸|輛|架|名|戶|艘|套|支|坪|公里|公尺|公噸|MW|GW|kW|nm"
)
# 真分數（分子小於分母、分母是個位數：1/2、2/3）是數值，不當成月日
_PROPER_FRACTION = r"(?:1/[2-9]|2/[3-9]|3/[4-9]|4/[5-9]|5/[6-9]|6/[7-9]|7/[89]|8/9)(?!\d)"

_EXCLUDE = [
    # 裸網址：在空白、右括號或中文全形標點處結束，之後的可見文字照計
    re.compile(r"https?://[^\s)\]>（）「」『』，。、；：！？]+"),
    _HTML_TAG,  # <span …> 等 HTML 標籤
    re.compile(r"\[\^?\d+\]"),  # 腳註編號 [12]、[^1]（數字連結已先轉成顯示文字）
    # 日期與時間
    re.compile(rf"(?<![\d.,]){_YEAR}\s?[-/]\s?{_MONTH}\s?[-/]\s?{_DAY}(?!\d)"),
    re.compile(rf"(?<![\d.]){_YEAR}\.{_MONTH}\.{_DAY}(?!\d|\.\d)"),
    re.compile(rf"(?<![\d,.]){_YEAR}-(?:0[1-9]|1[0-2])(?![\d-])"),  # 年月
    re.compile(rf"(?<!\d){_YEAR}\s?年\s?{_MONTH}\s?月(?:\s?{_DAY}\s?日)?"),
    re.compile(r"\d{1,2}\s?月\s?\d{1,2}\s?日"),
    re.compile(rf"(?<![\d.,]){_YEAR}(?:\s?年|{_YEAR_SUFFIX})"),
    re.compile(rf"(?:(?<=西元)|(?<=西元年)|(?<=西元\s)|(?<=西元年\s)){_YEAR}(?!\d)"),
    re.compile(  # 月日 8/5、12/31（真分數 1/2、2/3 除外）
        rf"(?<![\d/.,])(?!{_PROPER_FRACTION}){_MONTH}/{_DAY}(?![\d/%％]|[.,]\d)"
    ),
    re.compile(r"(?<![\d:.])(?:[01]?\d|2[0-3]):[0-5]\d(?::[0-5]\d)?(?![\d:])"),  # 時間 9:00、13:30
    # 出處寫法（output-spec 4.3）：p.12、Note 7、Form 4、Item 4.02、DEF 14A、Schedule 13D；
    # 後面緊接單位（Note 12.5 億）時是數值。原子群組防止退回較短的數字繞過單位檢查。
    re.compile(rf"(?<![A-Za-z])pp?\.\s?(?>\d+(?:\s?[–\-~]\s?\d+)?)(?!\d|\.\d|\s?(?:{_VALUE_UNIT}))"),
    re.compile(
        r"(?<![A-Za-z])(?:Note|Form|Schedule|Item|Exhibit|DEF)\s?"
        rf"(?>\d+(?:-?[A-Z](?![A-Za-z]))?(?:\.\d+)?)(?!\d|\.\d|\s?(?:{_VALUE_UNIT}))"
    ),
    # 列舉編號只認單一數字（1）到（9）；接在英文字後面（EPS（3））或後面接單位時是數值
    re.compile(rf"(?<![A-Za-z0-9])[（(][1-9][）)](?!\s?(?:{_VALUE_UNIT}))"),
    # 股票代號：緊接在名稱（中文字或英文字母）後面的括號四位數，台積電（2330）、聯電(2303)；
    # 00 開頭的 ETF 代號（0050、00878）名稱可以以數字結尾（元大台灣50（0050））。
    # 前面沒有名稱的 (1234)、或括號後接單位（淨利（1234）百萬）照計。
    re.compile(rf"(?<=[一-鿿A-Za-z])[（(]\d{{4}}[）)](?!\s?(?:{_VALUE_UNIT}|股|張))"),
    re.compile(rf"(?<=[一-鿿A-Za-z0-9])[（(]00\d{{2,4}}[A-Z]?[）)](?!\s?(?:{_VALUE_UNIT}|股|張))"),
    re.compile(
        r"(?<![A-Za-z])(?:TWSE|TPEx|TPEX|TWO|TSE|HKEX|SSE|SZSE)\s?[:：]\s?\d{4,6}"
        rf"(?!\d|\s?(?:{_VALUE_UNIT}|股|張))"
    ),
    # 期別標籤
    re.compile(r"(?<![A-Za-z0-9])(?:FY|CY)\d{2,4}(?![A-Za-z0-9])"),
    re.compile(rf"(?<![A-Za-z0-9]){_YEAR}Q[1-4](?![A-Za-z0-9])"),
    re.compile(r"(?<![A-Za-z0-9])[1-4]Q(?:\d{2,4})?(?![A-Za-z0-9])"),
    re.compile(r"(?<![A-Za-z0-9])Q[1-4](?![A-Za-z0-9])"),
    re.compile(r"(?<![A-Za-z0-9])[12]H(?:\d{2,4})?(?![A-Za-z0-9])"),
    re.compile(r"(?<![A-Za-z0-9])H[12](?![A-Za-z0-9])"),
    re.compile(  # 9M、12M 期別；「12M 美元」「NT$ 12M」「12M USD」是金額
        r"(?<![A-Za-z0-9,.$¥€])(?<![$¥€]\s)(?:3|6|9|12)M"
        r"(?![A-Za-z0-9]|\s?(?:美元|美金|元|台幣|新台幣|人民幣|港元|港幣|日圓|日元|歐元|股|張|單位"
        r"|USD|TWD|NTD|RMB|CNY|JPY|EUR|HKD|KRW|GBP))"
    ),
    # 文件名
    re.compile(r"(?<![A-Za-z0-9])\d{1,2}-[A-Z](?![A-Za-z0-9])"),
    # 規則與章節編號（R2.1、RD.3、OB-2、HBM3 這類字母開頭的代號）；
    # 幣別代碼、財務指標縮寫，或後面接 %、倍數、金額單位的，是數值
    re.compile(
        rf"(?<![A-Za-z0-9$])(?!(?:{_VALUE_PREFIX})[-.]?\d)[A-Z]{{1,3}}[-.]?\d+(?:\.\d+)*"
        rf"(?![\d%％]|\.\d|\s?(?:倍|x\b|元|億|萬|bps|pp))"
    ),
    re.compile(r"第\s?\d+(?:\.\d+)*\s?[章節]"),
    # 資料層級、版本號
    re.compile(r"(?<![A-Za-z0-9])l[123](?![A-Za-z0-9])"),
    re.compile(r"(?<![A-Za-z0-9])v\d+(?:\.\d+)*"),
    # 裸年份（1900–2099）不計；前面緊接幣別符號，或後面接數字、千分位、小數、單位、量詞時是數值
    re.compile(
        rf"(?<![\d,.\-/$¥€])(?<![$¥€]\s)(?<!\d,){_YEAR}"
        rf"(?!\d|,\d|\.\d|[-/]\d|\s?(?:{_VALUE_UNIT}|{_COUNT_WORD}))"
    ),
]
# 刻意不排除段首章節編號（5.1 營運概況）：它與段首數值（12.5 營收）無法可靠區分，
# 排除會誤刪數值。標題整行已略過；正文裡的章節編號計為 1 個數字，接受多報。
# 只排除「第 N 章／節」與規則代號（見上方 _EXCLUDE）。

_NUM = r"\d+(?:,\d{3})*(?:\.\d+)?"
_SIGN = r"[+\-−]?"
_NUMBER = re.compile(_SIGN + _NUM + rf"(?:\s?[–～~\-]\s?{_SIGN}{_NUM})?")

_SENTENCE_SPLIT = re.compile(r"[。！？]|[.!?](?=\s|$)")
_DERIVATION = ("→", "＝", "=")

# 清單編號照 md2pdf 的 pandoc 格式（fancy_lists 開著）：無序 - * +；有序 1.、1)、(1)、a.、a)、(a)、
# i.、#. 等。大寫字母或大寫羅馬數字接句點時，pandoc 要求後面至少兩格空白（「A. 甲」是一般文字）。
_OL_MARK = (
    r"\((?:\d+|#|[A-Za-z]|[ivxlcdm]+|[IVXLCDM]+)\)"
    r"|(?:\d+|#|[A-Za-z]|[ivxlcdm]+|[IVXLCDM]+)\)"
    r"|(?:\d+|#|[a-z]|[ivxlcdm]+)\."
    r"|(?:[A-Z]|[IVXLCDM]+)\.(?=[ \t]{2}|[ \t]*$)"
)
_LIST_MARK = re.compile(rf"^\s*(?:[-*+]|{_OL_MARK})(?:\s+|$)(?:\[[ xX]\]\s+)?")  # 單獨的「-」是空清單項
_PIPE = re.compile(r"(?<!\\)\|")
_SEPARATOR_CELL = re.compile(r"^:?-{1,}:?$")

# --- 區塊邊界（CommonMark 0.31.2／GFM）------------------------------------------
# 除清單項外，區塊開頭都限縮排 ≤3 空白；清單項允許任意縮排以涵蓋巢狀清單。
_FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})")
_THEMATIC_BREAK = re.compile(
    r"^ {0,3}(?:(?:-[ \t]*){3,}|(?:\*[ \t]*){3,}|(?:_[ \t]*){3,})$"
)
_ATX_HEADING = re.compile(r"^ {0,3}#{1,6}(?:[ \t]|$)")
_BLOCKQUOTE = re.compile(r"^ {0,3}>")
_QUOTE_PREFIX = re.compile(r"^ {0,3}> ?")
_HTML_BLOCK_TAGS = (
    "address|article|aside|base|basefont|blockquote|body|caption|center|col|colgroup"
    "|dd|details|dialog|dir|div|dl|dt|fieldset|figcaption|figure|footer|form|frame"
    "|frameset|h[1-6]|head|header|hr|html|iframe|legend|li|link|main|menu|menuitem"
    "|nav|noframes|ol|optgroup|option|p|param|search|section|summary|table|tbody"
    "|td|tfoot|th|thead|title|tr|track|ul"
)
# HTML 區塊第 1–6 型（可打斷段落者）；第 7 型不能打斷段落，不列入。
_HTML_BLOCK = re.compile(
    r"^ {0,3}(?:<(?:script|pre|style|textarea)(?:[ \t>]|$)"
    r"|<!--|<\?|<![A-Za-z]|<!\[CDATA\["
    rf"|</?(?:{_HTML_BLOCK_TAGS})(?:[ \t]|/?>|$))",
    re.IGNORECASE,
)


def block_kind(line: str) -> str | None:
    """回傳 line 開啟的區塊種類；不是區塊開頭時回傳 None。

    種類：blank、fence、thematic、heading、quote、list、html。
    順序有意義：分隔線先於清單項（「- - -」是分隔線）。
    setext 標題底線要看上一行是不是段落，由 check_text 另行判斷。
    """
    if not line.strip():
        return "blank"
    if _FENCE.match(line):
        return "fence"
    if _THEMATIC_BREAK.match(line):
        return "thematic"
    if _ATX_HEADING.match(line):
        return "heading"
    if _BLOCKQUOTE.match(line):
        return "quote"
    if _LIST_MARK.match(line):
        return "list"
    if _HTML_BLOCK.match(line):
        return "html"
    return None


def is_block_start(line: str) -> bool:
    """line 是否開啟新區塊（因而結束進行中的表格或段落）。"""
    return block_kind(line) is not None


def count_numbers(text: str, *, serial_cell: bool = False) -> int:
    """回傳 text 中計入 F-a 的數字個數。

    serial_cell=True 時純序號（表格第 1 欄的 1–3 位整數）不計。
    """
    stripped = text.strip()
    if serial_cell and re.fullmatch(r"#?\d{1,3}", stripped):
        return 0
    text = _countable_text(text)
    for pattern in _EXCLUDE:
        text = pattern.sub(" ", text)
    return len(_NUMBER.findall(text))


def _countable_text(text: str) -> str:
    """把一段 Markdown 轉成「PDF 上看得到的文字」供計數。

    code span 以外：連結只留顯示文字（[100](https://…) 的 100 是可見數值），跳脫還原成標點。
    code span 以內：反斜線是字面值，只拿掉黏在識別字上的數字（EV_0 的 0），獨立的數值照計。
    """
    out: list[str] = []
    pos = 0
    for m in _CODE_SPAN.finditer(text):
        out.append(_ESCAPED_PUNCT.sub(r"\1", _MD_LINK.sub(r" \1 ", text[pos : m.start()])))
        out.append(" " + _IDENT_DIGITS.sub(" ", m.group(2)) + " ")
        pos = m.end()
    out.append(_ESCAPED_PUNCT.sub(r"\1", _MD_LINK.sub(r" \1 ", text[pos:])))
    return "".join(out)


# 句號之後只剩這些結尾標記時不另算一句：粗體／斜體／code 的收尾、右括號與右引號、HTML 結束標籤。
# 例：`**結論。**` 切開後的尾段只有 `**`，仍是一句。
_TRAILING_MARKUP = re.compile(r"[\s*_`~）)\]】」』〉》”’\"']+")
# F1 單行結論例外：句號之後只跟著資料層級徽章、腳註或括號出處，也不另算一句
_SENTENCE_TAIL = re.compile(
    r'<span\s+class="tag\b[^"]*">[^<]*</span>|\[\^[^\]]+\]|（[^（）]*）|\([^()]*\)'
)


def count_sentences(text: str) -> int:
    def is_sentence(fragment: str) -> bool:
        # 只有不含數值的徽章、腳註、括號出處才拿掉；含數值的括號是另一句
        fragment = _SENTENCE_TAIL.sub(lambda m: "" if count_numbers(m.group()) == 0 else m.group(), fragment)
        fragment = _HTML_TAG.sub("", fragment)
        return bool(_TRAILING_MARKUP.sub("", fragment))

    return sum(1 for s in _SENTENCE_SPLIT.split(_unescape(text)) if is_sentence(s))


@dataclass(frozen=True)
class Hit:
    line: int
    level: str
    numbers: int
    snippet: str


# 一行 A4 PDF 約容納的字元數；未經校準的常數，用來近似「單位是否跨行」。
ONE_LINE_CHARS = 50

_MD_LINK = re.compile(r"!?(?<!\\)\[([^\]]*)\]\([^)]*\)")  # \[…\] 是跳脫的字面方括號，不是連結
_MD_MARKUP = re.compile(r"(?<!\\)(?:\*\*|__|`)")  # 跳脫的 \* \_ \` 是字面字元，不是標記


def visible_length(text: str) -> int:
    """去掉 Markdown 標記（粗體、反引號、HTML 標籤、連結網址、跳脫用的反斜線）後的字元數。

    code span 的內容照原樣計（反斜線是字面值）；其餘文字先去標記、再還原跳脫。
    """
    text = _HTML_TAG.sub("", _MD_LINK.sub(r"\1", text))
    parts: list[str] = []
    pos = 0
    for m in _CODE_SPAN.finditer(text):
        parts.append(_ESCAPED_PUNCT.sub(r"\1", _MD_MARKUP.sub("", text[pos : m.start()])))
        parts.append(m.group(2))
        pos = m.end()
    parts.append(_ESCAPED_PUNCT.sub(r"\1", _MD_MARKUP.sub("", text[pos:])))
    return len("".join("".join(parts).split()))


def _classify_paragraph(text: str) -> str:
    n = count_numbers(text)
    if n >= 10:
        return "RED"
    sentences = count_sentences(text)
    multiline = visible_length(text) > ONE_LINE_CHARS
    if n >= 6:
        if sentences <= 1 and not multiline and not any(s in text for s in _DERIVATION):
            return "INFO"
        return "ORANGE"
    if n >= 3:
        return "YELLOW" if sentences >= 2 or multiline else "INFO"
    return "INFO"


def _snippet(text: str) -> str:
    return " ".join(text.split())[:40]


_CODE_OR_COMMENT = re.compile(r"(?<!\\)`+|(?<!\\)<!--")  # 跳脫的 \` 與 \<!-- 是字面文字


# 整行都是註解時換成這個記號：pandoc 把這種行當成段落的一部分（不是空行），
# 所以它不能結束段落；check_text 遇到它直接略過，只結束進行中的表格。
_COMMENT_ONLY = "\x00"


def _blank_comments(text: str) -> str:
    """把 HTML 註解拿掉，保留行號；整行都是註解的行換成 _COMMENT_ONLY。

    fence 內與行內 code span 裡的 `<!--` 是字面文字，不開啟註解；
    否則它會和後文任何一個 `-->`（例如「訂單 --> 出貨」）配成一對，把中間整段清空。
    """
    out: list[str] = []
    fence: tuple[str, int] | None = None
    in_comment = False
    prev_blank = True
    in_list = False  # 清單項之下縮排 4 格是清單內容，不是縮排程式碼區塊
    for line in text.splitlines(keepends=True):
        newline = line[len(line.rstrip("\r\n")) :]
        was_blank, prev_blank = prev_blank, not line.strip()
        if _LIST_MARK.match(line):
            in_list = True
        elif line.strip() and not line[:1].isspace() and was_blank:
            in_list = False  # 空行後不縮排的一般文字：清單結束
        if in_comment:
            end = line.find("-->")
            if end < 0:
                out.append(_COMMENT_ONLY + newline)
                continue
            in_comment = False
            rest, in_comment = _scan_line(line[end + 3 :])
            out.append((rest if rest.strip() else _COMMENT_ONLY + newline) if not in_comment
                       else (rest.rstrip("\r\n") or _COMMENT_ONLY) + newline)
            continue
        elif fence is not None:
            out.append(line)
            closer = _FENCE.match(line)
            stripped = line.strip()
            if closer and set(stripped) == {fence[0]} and len(stripped) >= fence[1]:
                fence = None
            continue
        elif (opener := _FENCE.match(line)) is not None:
            fence = (opener.group(1)[0], len(opener.group(1)))
            out.append(line)
            continue
        elif was_blank and not in_list and re.match(r"(?: {4}|\t)", line):
            out.append(line)  # 空行後縮排 4 格（不在清單內）：縮排程式碼區塊，<!-- 是字面文字
            continue
        kept, in_comment = _scan_line(line)
        body = kept.rstrip("\r\n")
        quote_prefix = re.fullmatch(r"[ \t]*(?:>[ \t]*)*", body)
        if quote_prefix and line.strip() != body.strip():
            out.append(body + _COMMENT_ONLY + newline)  # 整行都是註解（可帶引述前綴）
        elif in_comment:
            out.append(body + newline)
        else:
            out.append(kept)
    return "".join(out)


def _scan_line(line: str) -> tuple[str, bool]:
    """去掉一行裡的註解，略過 code span；回傳 (保留的文字, 註解是否延續到下一行)。"""
    kept: list[str] = []
    i = 0
    while (m := _CODE_OR_COMMENT.search(line, i)) is not None:
        if m.group().startswith("`"):
            close = re.compile(rf"(?<!`){m.group()}(?!`)").search(line, m.end())
            stop = close.end() if close else m.end()  # 沒有成對的反引號就當字面文字
            kept.append(line[i:stop])
            i = stop
            continue
        kept.append(line[i : m.start()])
        end = line.find("-->", m.end())
        if end < 0:
            return "".join(kept), True
        i = end + 3
    kept.append(line[i:])
    return "".join(kept), False


def _split_cells(line: str) -> list[str]:
    body = line.strip()
    body = body.removeprefix("|")
    if body.endswith("|") and not body.endswith("\\|"):
        body = body[:-1]
    return [c.strip() for c in re.split(r"(?<!\\)\|", body)]


def _is_separator(cells: list[str]) -> bool:
    return (
        bool(cells) and all(_SEPARATOR_CELL.match(c) for c in cells if c) and any(cells)
    )


def _table_starts(header: str, delimiter: str) -> bool:
    """header＋delimiter 是否構成 GFM 表格開頭。

    分隔列必須含管線、每格都是 :?-+:?，且欄數與表頭一致；
    因此單獨的 --- 不會被當成分隔列（那是分隔線或 setext 底線）。
    """
    if not (_PIPE.search(header) and _PIPE.search(delimiter)):
        return False
    if is_block_start(header):
        return False
    cells = _split_cells(delimiter)
    return _is_separator(cells) and len(cells) == len(_split_cells(header))


# --- 段落邊界：以 md2pdf 用的 pandoc markdown 為準 ---------------------------------
# pandoc markdown 跟 CommonMark 不同：段落後面沒有空行時，多數區塊開頭不會另起一段，而是
# 併進前一段（惰性續行）。下表是「進行中的單位種類 → 會被併進去的行」，逐一以 pandoc 3.11 實測：
#   para：段落；olist／list：有序／無序清單項；quote：引述內的段落；quote-list：引述內的清單項
#   行的種類見 _line_class；plain（一般文字）一律併入，不列在表內。
_ABSORBS = {
    "para": {"table", "list", "olist", "quote", "heading", "hr", "hr-", "dashes", "fence~"},
    "quote": {"table", "list", "olist", "heading", "hr", "hr-", "dashes", "fence~"},
    "list": {"table", "quote", "heading", "hr", "hr-", "dashes", "html"},
    "olist": {"table", "quote", "heading", "hr", "hr-", "dashes", "html"},
    "quote-list": {"table", "quote", "heading", "hr", "hr-", "dashes", "html"},
}
# setext 標題（pandoc 實測）：只有單行的單位後面接底線才是標題；多行單位後面的底線是段落文字
# （上表的 dashes）。段落的底線不能縮排；清單項的底線可以縮排到項目內容的位置。
_SETEXT_LINE = re.compile(r"(?:=+|-+)[ \t]*$")
_SETEXT_UNITS = ("para", "list", "olist", "quote", "quote-list")


def _line_class(line: str, next_line: str | None) -> str:
    """把一行分成 _ABSORBS 用的種類。"""
    kind = block_kind(line)
    if kind is None:
        if next_line is not None and _table_starts(line, next_line):
            return "table"
        return "plain"
    if kind == "fence":
        opener = _FENCE.match(line)
        assert opener is not None
        return "fence~" if opener.group(1)[0] == "~" else "fence`"
    if kind == "thematic":
        if re.fullmatch(r"[ \t]*-+[ \t]*", line):
            return "dashes"  # 連續的 ---：多行單位後面是段落文字，單行單位後面是 setext 底線
        return "hr-" if line.strip().startswith("-") else "hr"
    if kind == "list":
        return "list" if re.match(r"\s*[-*+](?:\s|$)", line) else "olist"
    return kind


def _list_unit_kind(line: str) -> str:
    return "list" if re.match(r"\s*[-*+](?:\s|$)", line) else "olist"


def _front_matter_end(lines: list[str]) -> int:
    """front matter 結束後的第一行索引；沒有 front matter 回傳 0。

    與 md2pdf 一致：開頭的 BOM 與空行之後，以 --- 開始、下一個 --- 結束。
    """
    start = 0
    while start < len(lines) and not lines[start].lstrip("﻿").strip():
        start += 1
    if start < len(lines) and lines[start].lstrip("﻿").strip() == "---":
        for j in range(start + 1, len(lines)):
            if lines[j].strip() == "---":
                return j + 1
    return 0


def check_text(text: str) -> list[Hit]:
    lines = _blank_comments(text).splitlines()
    hits: list[Hit] = []

    # 單位累積：(起始行號, [文字片段], 種類 para／list／olist／quote／quote-list)
    unit: tuple[int, list[str], str] | None = None

    def flush() -> None:
        nonlocal unit
        if unit is not None:
            joined = " ".join(unit[1])
            level = _classify_paragraph(joined)
            if level != "INFO":
                hits.append(
                    Hit(unit[0], level, count_numbers(joined), _snippet(joined))
                )
        unit = None

    def check_row(lineno: int, row: str) -> None:
        for col, cell in enumerate(_split_cells(row)):
            for part in re.split(r"<br\s*/?>", cell, flags=re.IGNORECASE):
                n = count_numbers(part, serial_cell=(col == 0))
                if n >= 3:
                    hits.append(Hit(lineno, "CELL", n, _snippet(part)))

    i = _front_matter_end(lines)

    fence: tuple[str, int] | None = None  # 開啟中的 fence：(字元, 長度)
    in_table = False
    while i < len(lines):
        raw = lines[i]
        lineno = i + 1
        i += 1
        stripped = raw.strip()

        if fence is not None:
            # 結束行：同字元、長度不短於開啟行、且只有 fence 字元
            closer = _FENCE.match(raw)
            if (
                closer
                and set(raw.strip()) == {fence[0]}
                and len(raw.strip()) >= fence[1]
            ):
                fence = None
            continue

        if raw.strip(" \t") == _COMMENT_ONLY:
            in_table = False  # 整行註解：結束表格，但不結束段落（pandoc 把它留在段落裡）
            continue

        # setext 標題：單行的單位下緊接 === 或 ---，該行成為標題，不計（見 _SETEXT_LINE 的說明）
        if unit is not None and len(unit[1]) == 1 and unit[2] in _SETEXT_UNITS:
            underline = raw
            indent = len(raw) - len(raw.lstrip(" "))
            if unit[2] == "list" or (unit[2] == "olist" and indent >= 3):
                underline = raw.lstrip(" ")  # 底線縮排在項目內容的位置（「- 」2 格、「1. 」3 格）
            elif unit[2] == "quote" and not _BLOCKQUOTE.match(raw):
                underline = raw.lstrip(" ")  # 引述後沒有 > 的惰性底線
            elif unit[2] in ("quote", "quote-list"):
                while (m := _QUOTE_PREFIX.match(underline)) is not None:
                    underline = underline[m.end() :]
                if unit[2] == "quote-list":
                    underline = underline.lstrip(" ")
            if _SETEXT_LINE.match(underline):
                unit = None
                continue

        next_line = lines[i] if i < len(lines) else None
        kind = block_kind(raw)
        is_quote_line = kind == "quote"
        in_quote_unit = unit is not None and unit[2] in ("quote", "quote-list")
        if unit is not None and kind != "blank" and not (is_quote_line and in_quote_unit):
            # 惰性續行：段落、清單項、引述後面沒有空行就接的行，pandoc 會併進同一段
            line_class = _line_class(raw, next_line)
            if line_class == "plain" or line_class in _ABSORBS.get(unit[2], set()):
                unit[1].append(stripped)
                continue

        if is_quote_line:
            # 引述內文照計：去掉 > 前綴，連續引述行合成一個單位，同段落規則分級。
            # 引述內的空行（單獨的 >）結束單位；引述內的標題、分隔線、清單等依 _ABSORBS 併入或另起。
            in_table = False
            inner = raw
            while (m := _QUOTE_PREFIX.match(inner)) is not None:
                inner = inner[m.end() :]
            if inner.strip(" \t") == _COMMENT_ONLY:
                continue  # 引述內的整行註解：不結束段落
            inner_kind = block_kind(inner)
            if unit is None or unit[2] not in ("quote", "quote-list"):
                flush()
            if unit is not None and inner_kind != "blank":
                inner_next = next_line
                if inner_next is not None:
                    while (m := _QUOTE_PREFIX.match(inner_next)) is not None:
                        inner_next = inner_next[m.end() :]
                inner_class = _line_class(inner, inner_next)
                # 引述內（帶 > 的行）的段落比照一般段落、清單項比照無序清單項
                rules = _ABSORBS["para"] if unit[2] == "quote" else _ABSORBS["list"]
                if inner_class == "plain" or inner_class in rules:
                    unit[1].append(inner.strip())
                    continue
            if inner_kind in ("blank", "thematic", "heading", "fence"):
                flush()
            elif inner_kind == "list":
                flush()
                marker = _LIST_MARK.match(inner)
                assert marker is not None
                unit = (lineno, [inner[marker.end() :]], "quote-list")
            else:
                flush()
                unit = (lineno, [inner.strip()], "quote")
            continue
        if unit is not None and unit[2] in ("quote", "quote-list"):
            flush()
        if kind is not None:
            # 任何區塊開頭都結束進行中的表格與段落
            flush()
            in_table = False
            if kind == "fence":
                opener = _FENCE.match(raw)
                assert opener is not None
                fence = (opener.group(1)[0], len(opener.group(1)))
            elif kind == "list":
                marker = _LIST_MARK.match(raw)
                assert marker is not None
                unit = (lineno, [raw[marker.end() :]], _list_unit_kind(raw))
            elif kind == "html":
                unit = (lineno, [stripped], "html")  # 標籤由 _EXCLUDE 去除，文字照計
            # blank、thematic、heading：只當邊界，本行不計
            continue

        if in_table:
            check_row(lineno, stripped)  # 無管線的缺欄資料列也留在表內
            continue
        if i < len(lines) and _table_starts(raw, lines[i]):
            flush()
            in_table = True  # 本行是表頭，下一行是分隔列，兩者都略過
            i += 1
            continue
        if stripped.startswith("|"):
            flush()
            check_row(lineno, stripped)
            continue

        if unit is not None:
            unit[1].append(stripped)
        else:
            unit = (lineno, [stripped], "para")
    flush()
    hits.sort(key=lambda h: h.line)
    return hits


def main(argv: list[str]) -> int:
    for stream in (sys.stdout, sys.stderr):
        if isinstance(stream, io.TextIOWrapper):
            stream.reconfigure(encoding="utf-8")
    if len(argv) != 1:
        print("用法: python3 fa_check.py <報告.md>", file=sys.stderr)
        return 2
    path = Path(argv[0])
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        print(f"fa_check: 讀不到 {path}: {exc}", file=sys.stderr)
        return 2
    hits = check_text(text)
    for h in hits:
        print(f"{path.name}:{h.line}: {h.level} {h.numbers} {h.snippet}")
    print(f"fa_check: {len(hits)} hit(s)")
    return 1 if hits else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
