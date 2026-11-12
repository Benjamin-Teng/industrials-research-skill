"""fa_check.py 的單元測試（F-a 數字密集檢查）。"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType

import pytest

_SCRIPTS_DIR = (
    Path(__file__).resolve().parent.parent
    / "plugins"
    / "research-report-kit"
    / "skills"
    / "research-report-output"
    / "scripts"
)

_spec = importlib.util.spec_from_file_location("fa_check", _SCRIPTS_DIR / "fa_check.py")
assert _spec is not None and _spec.loader is not None
fa_check: ModuleType = importlib.util.module_from_spec(_spec)
sys.modules["fa_check"] = fa_check
_old_dont_write = sys.dont_write_bytecode
sys.dont_write_bytecode = True  # 載入腳本時不在 plugin 目錄寫 __pycache__
try:
    _spec.loader.exec_module(fa_check)
finally:
    sys.dont_write_bytecode = _old_dont_write


def _levels(text: str) -> list[str]:
    return [h.level for h in fa_check.check_text(text)]


# --- 數字計法 ---------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("營收 603,231 百萬", 1),
        ("EPS 12.358 元", 1),
        ("毛利率 87.2% 與 87.2％", 2),
        ("金額 $1,898M", 1),
        ("NT$3.72 億", 1),
        ("倍數 2.5x", 1),
        ("跌幅 −3.9%", 1),
        ("合約價 +93–98%", 1),
        ("區間 5～8 倍", 1),
        ("1Q +93–98% → 2Q +58–63%", 2),
    ],
)
def test_counted_numbers(text: str, expected: int) -> None:
    assert fa_check.count_numbers(text) == expected


@pytest.mark.parametrize(
    "text",
    [
        "日期 2026-10-24",
        "日期 2026/10/24",
        "年月 2026-10 法說會",
        "日期 2026 年 10 月 24 日",
        "西元年 2025",
        "西元年 2025 年",
        "期別 FY2025",
        "期別 Q3",
        "期別 2026Q2",
        "期別 1Q26",
        "期別 2H26",
        "期別 H1",
        "期別 9M",
        "期別 TTM",
        "文件 10-K 10-Q 8-K 20-F 6-K",
        "規則 R2.1 RD.3 OB-2 F-a",
        "第 5.1 節",
        "資料層級 l1 l2 l3",
        "版本 v1.0",
        '<span class="l2" data-x="12">標籤</span>',
        "網址 https://example.com/a/2024/123456",
        "腳註[12]",
    ],
)
def test_excluded_numbers(text: str) -> None:
    assert fa_check.count_numbers(text) == 0


def test_leading_section_number_counted_by_design() -> None:
    # 刻意不排除段首章節編號：正文裡的章節編號計 1 個，接受多報
    assert fa_check.count_numbers("5.1 營運概況") == 1
    assert _levels("## 5.1 營運概況 11.5% 12.5% 13.5%\n") == []  # 標題整行略過


def test_serial_cell_not_counted() -> None:
    assert fa_check.count_numbers("12", serial_cell=True) == 0


# --- 段落分級 ---------------------------------------------------------------


def _para(n: int, sentences: int = 1) -> str:
    parts = []
    nums = [f"{i + 11}.5%" for i in range(n)]
    per = max(1, n // sentences) if n else 1
    chunks = [nums[i : i + per] for i in range(0, n, per)] if n else [[]]
    while len(chunks) > sentences:
        chunks[-2].extend(chunks.pop())
    for c in chunks:
        parts.append("指標 " + " 與 ".join(c) + "。")
    return "".join(parts)


@pytest.mark.parametrize(
    ("n", "sentences", "expected"),
    [
        (2, 2, []),
        (3, 1, []),
        (5, 1, []),
        (5, 2, ["YELLOW"]),
        (6, 1, []),
        (6, 2, ["ORANGE"]),
        (9, 2, ["ORANGE"]),
        (10, 1, ["RED"]),
        (10, 2, ["RED"]),
    ],
)
def test_paragraph_levels(n: int, sentences: int, expected: list[str]) -> None:
    text = _para(n, sentences)
    assert fa_check.count_numbers(text) == n
    assert _levels(text) == expected


def test_derivation_symbol_keeps_orange() -> None:
    text = "A 為 11.5% → B 為 12.5% 與 13.5% 與 14.5% 與 15.5% 與 16.5%。"
    assert _levels(text) == ["ORANGE"]
    assert _levels(text.replace("→", "＝")) == ["ORANGE"]


def test_decimal_not_split_as_sentence() -> None:
    text = "毛利率 12.5% 與 13.5% 與 14.5% 與 15.5%。"
    assert _levels(text) == []


def test_list_items_are_separate_units() -> None:
    text = "- 項目 11.5% 與 12.5%\n- 項目 13.5% 與 14.5%\n- 項目 15.5%\n"
    assert _levels(text) == []
    text = "- 項目 11.5% 與 12.5% 與 13.5% 與 14.5% 與 15.5%。再一句。\n"
    assert _levels(text) == ["YELLOW"]


def test_ordered_list_marker_not_counted() -> None:
    assert _levels("1. 項目 11.5% 與 12.5%\n") == []
    assert fa_check.check_text("1. 項目 11.5%\n") == []


# --- 表格 -------------------------------------------------------------------

_HEAD = "| # | 發現 | 數據 |\n|---|---|---|\n"


def test_cell_single_line_three_numbers_hits() -> None:
    hits = fa_check.check_text(_HEAD + "| 1 | 結論 | 11.5% 12.5% 13.5% |\n")
    assert [h.level for h in hits] == ["CELL"]
    assert hits[0].line == 3


def test_cell_br_lines_two_each_passes() -> None:
    row = "| 1 | 結論 | A：11.5% 12.5%<br>B：13.5% 14.5%<br>C：15.5% 16.5% |\n"
    assert _levels(_HEAD + row) == []


def test_cell_br_line_with_three_hits() -> None:
    row = "| 1 | 結論 | A：11.5% 12.5%<br>B：13.5% 14.5% 15.5% |\n"
    assert _levels(_HEAD + row) == ["CELL"]


def test_table_header_skipped() -> None:
    head = "| 1Q 11.5% 12.5% 13.5% | b |\n|---|---|\n| x | y |\n"
    assert _levels(head) == []


# --- 略過區域 ---------------------------------------------------------------

_DENSE = "指標 11.5% 12.5% 13.5% 14.5% 15.5% 16.5% 17.5% 18.5% 19.5% 20.5%。"


def test_front_matter_skipped() -> None:
    assert _levels(f"---\nnote: {_DENSE}\n---\n\n正文\n") == []


def test_code_block_skipped() -> None:
    assert _levels(f"```\n{_DENSE}\n```\n") == []


def test_html_comment_skipped() -> None:
    assert _levels(f"<!-- {_DENSE}\n{_DENSE} -->\n") == []


def test_heading_skipped_blockquote_counted() -> None:
    assert _levels(f"# {_DENSE}\n") == []
    assert _levels(f"# {_DENSE}\n\n> {_DENSE}\n") == ["RED"]


def test_dense_paragraph_outside_skipped_regions_hits() -> None:
    assert _levels(f"---\na: 1\n---\n\n```\nx\n```\n\n{_DENSE}\n") == ["RED"]


# --- CLI --------------------------------------------------------------------


def test_main_exit_codes(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    clean = tmp_path / "clean.md"
    clean.write_text("毛利率 12.5%。\n", encoding="utf-8")
    assert fa_check.main([str(clean)]) == 0
    assert capsys.readouterr().out.strip().endswith("fa_check: 0 hit(s)")

    dirty = tmp_path / "dirty.md"
    dirty.write_text(_DENSE + "\n", encoding="utf-8")
    assert fa_check.main([str(dirty)]) == 1
    out = capsys.readouterr().out.strip().splitlines()
    assert "dirty.md:1: RED 10 " in out[0]
    assert out[-1] == "fa_check: 1 hit(s)"

    assert fa_check.main([str(tmp_path / "missing.md")]) == 2


# --- 可見長度（是否跨行）------------------------------------------------------


def test_long_single_sentence_four_numbers_yellow() -> None:
    text = (
        "- **應收與存貨絕對額擴大**：2026-06-30 應收帳款 494,992 仟元、存貨 670,624 仟元，"
        "2025-12-31 分別為 230,652 與 473,101 仟元（合併資產負債表，`l1`）。"
    )
    assert fa_check.count_numbers(text) == 4
    assert _levels(text) == ["YELLOW"]


def test_short_single_sentence_four_numbers_info() -> None:
    text = "營收 11.5% 毛利 12.5% 淨利 13.5% 現金 14.5%。"
    assert fa_check.visible_length(text) <= fa_check.ONE_LINE_CHARS
    assert _levels(text) == []


def test_long_single_sentence_seven_numbers_orange() -> None:
    text = "本季營收年增 11.5%、毛利率 12.5%、營業利益率 13.5%、淨利率 14.5%、存貨週轉 15.5 次、應收週轉 16.5 次、資本支出占比 17.5%。"
    assert fa_check.count_numbers(text) == 7
    assert fa_check.visible_length(text) > fa_check.ONE_LINE_CHARS
    assert _levels(text) == ["ORANGE"]


def test_visible_length_strips_markup() -> None:
    assert (
        fa_check.visible_length(
            '**粗**`碼`<span class="x">字</span>[連結](http://a.b/c)'
        )
        == 5
    )


# --- Codex 第 2 輪回歸 ----------------------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        "NT$2025 萬 US$1999M 2030 億",
        "NT$2,025 萬 US$1,999M 2,030 億",
        "2025％ 1999％ 2030％",
        "2025% 1999% 2030%",
        "2025 元 1999 倍 2030x",
    ],
)
def test_year_like_values_with_currency_or_unit_counted(text: str) -> None:
    assert fa_check.count_numbers(text) == 3


def test_standalone_years_still_excluded() -> None:
    assert fa_check.count_numbers("2025, 2026 與 2030 年") == 0
    assert fa_check.count_numbers("2025 年營收") == 0


def test_mismatched_fences_do_not_close() -> None:
    text = "```text\n~~~\n```\n\n" + _DENSE + "\n"
    assert _levels(text) == ["RED"]
    still_open = "```text\n~~~\n" + _DENSE + "\n"
    assert _levels(still_open) == []


def test_shorter_inner_fence_does_not_close() -> None:
    text = "````md\n```\n" + _DENSE + "\n```\n````\n\n" + _DENSE + "\n"
    assert [h.line for h in fa_check.check_text(text)] == [7]


def test_cell_leading_decimal_counted() -> None:
    assert _levels(_HEAD + "| 1 | 結論 | 12.5 13.5 14.5 |\n") == ["CELL"]
    assert _levels(_HEAD + "| 1 | 結論 | 5.1 12.5 13.5 |\n") == ["CELL"]


def test_paragraph_leading_decimals_counted() -> None:
    assert fa_check.count_numbers("12.5 13.5 14.5") == 3


def test_pipeless_table_matches_piped_table() -> None:
    piped = "| 指標 | 值 |\n|---|---|\n| 成長 | 11% 12% 13% |\n"
    bare = "指標 | 值\n--- | ---\n成長 | 11% 12% 13%\n"
    assert _levels(bare) == _levels(piped) == ["CELL"]
    assert [h.line for h in fa_check.check_text(bare)] == [3]
    assert _levels("指標 | 值\n:-- | --:\n成長 | 11% 12%\n") == []


def test_pipeless_table_header_skipped_and_ends_at_blank() -> None:
    text = "1Q 11% 12% 13% | b\n--- | ---\nx | y\n\n" + _DENSE + "\n"
    assert _levels(text) == ["RED"]


# --- Codex 第 3 輪回歸 ----------------------------------------------------------


@pytest.mark.parametrize(
    "text",
    ["NT$ 2025 US$ 1999 NT$ 2030", "US$ 2,025 ¥ 1999 € 2030", "$ 2025 $ 1999 $ 2030"],
)
def test_currency_with_space_counted(text: str) -> None:
    assert fa_check.count_numbers(text) == 3


def test_currency_with_space_in_cell_hits() -> None:
    assert _levels(_HEAD + "| 1 | 結論 | NT$ 2025 US$ 1999 NT$ 2030 |\n") == ["CELL"]


def test_indented_fake_closing_fence_does_not_close() -> None:
    text = "```\n    ```\n" + _DENSE + "\n```\n\n" + _DENSE + "\n"
    assert [h.line for h in fa_check.check_text(text)] == [6]


def test_fence_indent_up_to_three_closes() -> None:
    text = "   ```\nx\n   ```\n\n" + _DENSE + "\n"
    assert [h.line for h in fa_check.check_text(text)] == [5]


def test_four_space_indented_fence_is_not_opener() -> None:
    assert _levels("    ```\n\n" + _DENSE + "\n") == ["RED"]


def test_pipeless_short_row_stays_in_table() -> None:
    hits = fa_check.check_text("a | b\n--- | ---\n11% 12% 13%\n")
    assert [(h.line, h.level) for h in hits] == [(3, "CELL")]


def test_table_ends_at_block_structure() -> None:
    text = "a | b\n--- | ---\nx | y\n# 標題\n" + _DENSE + "\n"
    assert _levels(text) == ["RED"]


# --- 區塊邊界（CommonMark 0.31.2／GFM）--------------------------------------------

_FIVE_LINES = "11% 12%\n" * 5  # 每行 2 個、合併 10 個 → 段落 RED


def test_thematic_break_ends_table_codex_repro() -> None:
    text = "a | b\n--- | ---\nx | y\n***\n" + _FIVE_LINES
    assert [(h.line, h.level, h.numbers) for h in fa_check.check_text(text)] == [
        (5, "RED", 10)
    ]


@pytest.mark.parametrize(
    "boundary",
    ["", "***", "---", "___", "* * *", " - - -", "   ***", "# 標題", "## 標題"],
)
def test_boundary_ends_table_then_paragraph_counts(boundary: str) -> None:
    text = "a | b\n--- | ---\nx | y\n" + boundary + "\n" + _FIVE_LINES
    assert [(h.line, h.level) for h in fa_check.check_text(text)] == [(5, "RED")]


def test_blockquote_ends_table_even_with_pipe() -> None:
    text = "a | b\n--- | ---\nx | y\n> 引述 | 11% 12% 13%\n"
    assert fa_check.check_text(text) == []


def test_list_item_ends_table() -> None:
    text = "a | b\n--- | ---\nx | y\n- 項目 11.5% 與 12.5% 與 13.5%。再一句。\n"
    assert [(h.line, h.level) for h in fa_check.check_text(text)] == [(4, "YELLOW")]


def test_html_block_ends_table() -> None:
    text = "a | b\n--- | ---\nx | y\n<div>\n" + _FIVE_LINES
    assert [(h.line, h.level) for h in fa_check.check_text(text)] == [(4, "RED")]


def test_fence_ends_table() -> None:
    text = "a | b\n--- | ---\nx | y\n```\n11% 12% 13%\n```\n" + _FIVE_LINES
    assert [(h.line, h.level) for h in fa_check.check_text(text)] == [(7, "RED")]


def test_html_comment_ends_table() -> None:
    text = "a | b\n--- | ---\nx | y\n<!-- 註 -->\n" + _FIVE_LINES
    assert [(h.line, h.level) for h in fa_check.check_text(text)] == [(5, "RED")]


_HALF = "指標 11% 12% 13% 14% 15%\n"  # 5 個、單句、短 → 單獨是 INFO；兩行合併 10 個 → RED


def test_paragraph_without_boundary_merges() -> None:
    assert _levels(_HALF + _HALF) == ["RED"]


# 段落邊界以 md2pdf 用的 pandoc 格式為準（逐一以 pandoc 3.11 實測，見 md2pdf._PANDOC_FORMAT）：
# 段落後面沒有空行時，清單、引述、ATX 標題、表格、分隔線、~~~ 與整行註解都會併進同一段；
# 只有 ``` fence 與 HTML 區塊會打斷段落。
@pytest.mark.parametrize("boundary", ["<div>", "```"])
def test_boundary_ends_paragraph(boundary: str) -> None:
    assert _levels(_HALF + boundary + "\n" + _HALF) == []


@pytest.mark.parametrize(
    "follower",
    ["***", "___", "* * *", "- - -", "# 標題", "> 引述", "<!-- 註 -->", "~~~"],
)
def test_pandoc_merges_follower_into_paragraph(follower: str) -> None:
    assert _levels(_HALF + follower + "\n" + _HALF) == ["RED"]


def test_list_item_without_blank_line_merges_into_paragraph() -> None:
    assert _levels(_HALF + "- " + _HALF) == ["RED"]
    assert _levels(_HALF + "\n- " + _HALF) == []  # 空一行才是清單


# setext 標題以 pandoc 實測為準：只有「單行段落＋不縮排的底線」才是標題；
# 多行段落下面的 ---／===、或縮排的底線，pandoc 都當成段落文字（--- 變成破折號）。
@pytest.mark.parametrize("underline", ["---", "===", "-", "===  "])
def test_setext_heading_not_counted(underline: str) -> None:
    assert _levels(_DENSE + "\n" + underline + "\n") == []


@pytest.mark.parametrize("underline", ["---", "===", "-"])
def test_multiline_paragraph_over_underline_is_not_heading(underline: str) -> None:
    assert _levels(_HALF + _HALF + underline + "\n") == ["RED"]


@pytest.mark.parametrize("underline", ["  ---", "  ===", "   -"])
def test_indented_underline_is_not_heading(underline: str) -> None:
    assert _levels(_DENSE + "\n" + underline + "\n") == ["RED"]


def test_dashes_wrapping_one_line_make_a_heading() -> None:
    # pandoc：空行後的「---／一行文字／---」是分隔線＋setext 標題
    assert _levels("前文。\n\n---\n" + _DENSE + "\n---\n\n後文。\n") == []


def test_setext_reproductions_from_review() -> None:
    # 驗證者回報：兩行段落接單獨的「-」，pandoc 是一般段落
    assert _levels("指標 11% 12% 13% 14% 15%\n指標 21% 22% 23% 24% 25%\n-\n") == ["RED"]


@pytest.mark.parametrize("hr", ["***", "___", "- - -", "* * *"])
def test_non_setext_break_keeps_paragraph(hr: str) -> None:
    assert _levels(_DENSE + "\n" + hr + "\n") == ["RED"]


def test_setext_after_single_line_list_item_is_heading() -> None:
    # pandoc：單行清單項後面接 --- 時，該項內容變成 h2（有序清單整行變成標題），不是段落
    assert _levels("- " + _DENSE + "\n---\n") == []
    assert _levels("1. " + _DENSE + "\n---\n") == []


def test_lone_dashes_under_pipe_line_is_setext_not_table() -> None:
    assert fa_check.check_text("x 11% | 12% 13% 14%\n---\n") == []


def test_separator_cell_count_must_match_header() -> None:
    text = "a | b | c\n--- | ---\n11% 12% 13%\n"
    assert all(h.level != "CELL" for h in fa_check.check_text(text))


@pytest.mark.parametrize("quote", ["> ## Risk summary", ">", "> ---"])
def test_text_after_quote_line_counted(quote: str) -> None:
    text = quote + "\n" + _FIVE_LINES
    assert [(h.line, h.level, h.numbers) for h in fa_check.check_text(text)] == [
        (2, "RED", 10)
    ]


def test_unprefixed_line_after_quoted_paragraph_counted() -> None:
    # 引述段落後沒有 > 的行，pandoc 以惰性續行併進同一段；空一行後則另起段落，兩種都照計
    assert _levels("> 引述段落\n" + _DENSE + "\n") == ["RED"]
    assert _levels("> 引述\n\n" + _DENSE + "\n") == ["RED"]


@pytest.mark.parametrize(
    ("line", "kind"),
    [
        ("", "blank"),
        ("***", "thematic"),
        ("   ***", "thematic"),
        ("    ***", None),
        ("- - -", "thematic"),
        ("_ _ _", "thematic"),
        ("--", None),
        ("# 標題", "heading"),
        ("#5 不是標題", None),
        ("    # 縮排四格", None),
        ("> 引述", "quote"),
        ("- 項目", "list"),
        ("  2. 項目", "list"),
        ("```py", "fence"),
        ("<!-- 註", "html"),
        ("<div class='x'>", "html"),
        ("</table>", "html"),
        ("<span>行內</span>", None),
        ("--- | ---", None),
        ("一般文字", None),
    ],
)
def test_block_kind(line: str, kind: str | None) -> None:
    assert fa_check.block_kind(line) == kind
    assert fa_check.is_block_start(line) is (kind is not None)


# --- 引述區塊內文與連結顯示文字 -------------------------------------------------

_F1_COUNTEREXAMPLE = (
    "2026Q2 合併營收 39.5 億元（YoY +28.3%、QoQ +5.1%），營業利益率 13.8%"
    "（較 Q1 的 12.5% 回升 1.3ppts），EPS NT$3.82，累計 H1 EPS NT$7.49，"
    "年化後隱含 2026E EPS NT$14.98，以現價 NT$262 計對應 17.5x 本益比。"
)


def test_f1_counterexample_in_blockquote_red() -> None:
    assert fa_check.count_numbers(_F1_COUNTEREXAMPLE) == 11
    hits = fa_check.check_text("> " + _F1_COUNTEREXAMPLE + "\n")
    assert [(h.line, h.level, h.numbers) for h in hits] == [(1, "RED", 11)]


def test_nested_blockquote_prefix_stripped() -> None:
    assert _levels(">> " + _DENSE + "\n") == ["RED"]
    assert _levels("   > > " + _DENSE + "\n") == ["RED"]


def test_multiline_blockquote_is_one_unit() -> None:
    text = "> " + _HALF + "> " + _HALF
    assert [(h.line, h.level, h.numbers) for h in fa_check.check_text(text)] == [
        (1, "RED", 10)
    ]


def test_heading_inside_quote_without_blank_merges() -> None:
    # pandoc：引述內的段落後面直接接「> ## 小標」，標題併進同一段
    assert _levels("> " + _HALF + "> ## 小標\n> " + _HALF) == ["RED"]


@pytest.mark.parametrize("sep", [">", "> ", "> ---", ""])
def test_blockquote_unit_ends_at_quote_boundary(sep: str) -> None:
    assert _levels("> " + _HALF + sep + "\n> " + _HALF) == []


def test_blockquote_list_items_are_separate_units() -> None:
    assert _levels("> - " + _HALF + "> - " + _HALF) == []
    assert _levels("> - " + _HALF + "> " + _HALF) == ["RED"]  # 續行併入同一項


def test_numeric_markdown_links_counted_in_cell() -> None:
    plain = _HEAD + "| 1 | 結論 | 100、20、10 |\n"
    linked = (
        _HEAD
        + "| 1 | 結論 | [100](https://a.com/x)、[20](https://a.com/y)、"
        + "[10](https://a.com/z) |\n"
    )
    assert _levels(plain) == _levels(linked) == ["CELL"]
    assert fa_check.check_text(linked)[0].numbers == 3


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("[100](https://a.com/x) [20](https://a.com/y)", 2),
        ("來源（https://a.com/x）營收 39.5 億", 1),
        ("見 https://a.com/2024/1，營收 39.5 億、毛利率 12.5%", 2),
        ("(https://a.com/x)營收 39.5 億", 1),
        ("https://a.com/x。毛利率 12.5%", 1),
        ("（https://a.com/x）營收39.5億、毛利率12.5%", 2),
        ("來源 https://a.com/x，營收39.5億、毛利率12.5%、EPS 3.8", 3),
        ("腳註[^1] 與 [12]", 0),
    ],
)
def test_url_and_link_handling(text: str, expected: int) -> None:
    assert fa_check.count_numbers(text) == expected


def test_link_text_at_paragraph_start_not_section_number() -> None:
    text = "[12.5](https://example.com/revenue) billion, 20, 30, 40, 50, 60, 70, 80, 90, 100"
    assert fa_check.count_numbers(text) == 10
    assert _levels(text) == ["RED"]


def test_leading_decimal_before_link_counted() -> None:
    text = "12.5 [13.5](https://example.com/revenue), 20, 30, 40, 50, 60, 70, 80, 90"
    assert fa_check.count_numbers(text) == 10
    assert _levels(text) == ["RED"]


def test_section_number_in_body_counts_one() -> None:
    assert fa_check.count_numbers("5.1 營收來源") == 1
    assert fa_check.count_numbers("5.1 營收來源 [12.5](https://a.com/x) 與 13.5") == 3
    assert fa_check.count_numbers("第 5.1 節") == 0


# --- 比較符號不是 HTML 標籤 ------------------------------------------------------


def test_comparison_signs_do_not_swallow_numbers() -> None:
    # `<` 與 `>` 之間的數字照算；真正的標籤（字母緊接在 < 後）才剝掉
    assert fa_check.count_numbers("毛利率 < 30%、營益率 12.5%、淨利率 8.1%、ROE > 15%") == 4
    assert fa_check.count_numbers("毛利率 <30%、ROE >15%") == 2
    assert fa_check.count_numbers('<span class="l2" data-x="12">標籤</span><br/>') == 0


def test_comparison_signs_paragraph_and_cell_still_hit() -> None:
    text = "門檻：毛利率 < 30%、營益率 12.5%、淨利率 8.1%。ROE > 15% 才算達標。\n"
    assert _levels(text) == ["YELLOW"]
    cell = "| 項目 | 門檻 |\n|---|---|\n| 獲利 | 毛利率 < 30%、營益率 12.5%、ROE > 15% |\n"
    assert _levels(cell) == ["CELL"]


def test_visible_length_keeps_comparison_text() -> None:
    assert fa_check.visible_length("a < b > c") == 5


# --- 程式碼裡的 <!-- 不開啟註解 ---------------------------------------------------


@pytest.mark.parametrize(
    "prefix",
    ["註解用 `<!--` 開頭。\n\n", "```html\n<!-- 範例\n```\n\n", "``a <!-- b``\n\n"],
)
def test_comment_opener_inside_code_is_not_a_comment(prefix: str) -> None:
    text = prefix + _DENSE + "\n\n流程：訂單 --> 出貨。\n"
    assert _levels(text) == ["RED"]


@pytest.mark.parametrize(
    "prefix",
    ["營收 \\<!-- ", "\n    <!--\n"],  # 跳脫的 \<!--、縮排程式碼區塊裡的 <!--：PDF 上都是字面文字
)
def test_literal_comment_opener_does_not_hide_text(prefix: str) -> None:
    text = prefix + "13、14、15、16、17、18、19、20、21、22\n-->\n"
    assert "RED" in _levels(text)


def test_market_prefixed_code_followed_by_unit_counted() -> None:
    assert fa_check.count_numbers("TWSE:2330、TWSE：12345 股、TWSE: 2330 1000 元") == 2


def test_real_comment_after_code_still_blanked() -> None:
    text = "`x`\n\n<!-- " + _DENSE + " -->\n\n" + _DENSE + "\n"
    assert [h.line for h in fa_check.check_text(text)] == [5]


def test_comment_spanning_lines_keeps_line_numbers() -> None:
    text = "<!--\n" + _DENSE + "\n-->\n" + _DENSE + "\n"
    assert [h.line for h in fa_check.check_text(text)] == [4]


# --- 不是數值的東西（output-spec 4.3 出處寫法、時間、日期、列舉、代號）------------


# 判準：常規路徑（照文件與模板寫報告）會碰到的寫法優先。F1 管的是「數字（金額、百分比、倍數）」，
# 年份、日期、時間、股票代號本來就不算；為了偏門反例把常見寫法算成數值，屬於過度矯正。


@pytest.mark.parametrize(
    "text",
    [
        "盤後 13:30 公告，18:00 截止，09:00 開盤，9:00 法說會",  # H:MM 與 HH:MM
        "8/5 收盤、12/31 結算",  # 合法的 M/D
        "2026/08/05、2026-08-05、2026.08.05 收盤",
        "（法說會簡報 p.12）（簡報 pp.12–15）",
        "（2026Q2 10-Q, Note 7）",
        "Form 4、Form 144、DEF 14A、Schedule 13D、Item 6、8-K Item 4.02",
        "`Equity_0 = EV_0 + Cash_0 − Debt_0`、`P_H_i`、`x1`",  # 黏在識別字上的數字
        "三個原因：（1）〈…〉（2）〈…〉（9）〈…〉",
        "(1) 需求 (2) 價格",
        "標的 TWSE:2330、TPEx:8069",
        "台積電（2330）、聯電(2303)、元大高股息（0056）、富邦台灣（006208）、國泰永續高股息（00878）",
        "In 2025, we ramped capacity; Intel 2025 年度 10-K",
    ],
)
def test_non_value_tokens_not_counted(text: str) -> None:
    assert fa_check.count_numbers(text) == 0


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        # 真分數（分子小於分母、分母是個位數）是數值，不是月日
        ("持股 1/3、2/3 與 1/2", 6),
        ("換股比例 1:0.35", 2),
        # 括號數字：前面沒有名稱、兩位數、或接在英文縮寫後面的單一數字，都是數值
        ("營業現金流 (1234)、(5678)、(9012)", 3),
        ("虧損（12）億元、（34）億", 2),
        ("毛利率（35）、營益率（20）", 2),
        ("淨利（1234）百萬", 1),  # 括號後接單位：括號負數
        ("EPS（3）", 1),
        ("(1) 12% (2) 13% (3) 14%", 3),
        ("（12.3）", 1),
        # 行內 code 裡獨立的數值
        ("三情境 EPS 分別為 `12.5`、`13.4`、`14.3` 元", 3),
        ("`k_e = r_f(10y) + 1.05 × 7.00%`", 3),
        # 出處寫法後面緊接單位
        ("Note 12.5 億元、Note 7.3 億", 2),
        ("Item 1.5 倍、Item 2.25 倍", 2),
        ("p.3 倍、p.4%、pp.10-20 億元", 3),
        ("Exhibit 99 億元；Schedule 13 億元；DEF 14 億元", 3),
        ("the item 12.5% growth, note 4.5x multiple", 2),
        ("Form 4 申報買進 12,000 股、均價 35.5", 2),
        # 緊貼英文字的數值
        ("ROE15%、EPS3.82、USD12.5", 3),
        ("TWD1,200、RMB300", 2),
        ("營收達 12M 美元、6M 美元", 2),
        ("規則 R2.1 RD.3 OB-2 HBM3", 0),
    ],
)
def test_lookalike_values_counted(text: str, expected: int) -> None:
    assert fa_check.count_numbers(text) == expected


def test_code_cell_numbers_counted() -> None:
    assert _levels(_HEAD + "| 1 | 結論 | `12.5`／`13.4`／`14.3` |\n") == ["CELL"]
    assert _levels(_HEAD + "| 1 | 結論 | `V_0 = 1 + 2 + 3` |\n") == ["CELL"]
    assert _levels(_HEAD + "| 1 | 結論 | `EV_0`、`P_H_i`、`x1` |\n") == []


# --- 年份 --------------------------------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        "2025 年營收",
        "2025E、2026e 與 2030e",
        "2026Q2、2026H1、2026W32",
        "FY2026、CY2025",
        "西元 2025",
        "年月 2026-10 法說會",
        "2025、2026 與 2030 年",
        "2026 台灣半導體產值",
    ],
)
def test_year_with_context_not_counted(text: str) -> None:
    assert fa_check.count_numbers(text) == 0


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        # 年份形的數值要帶單位、量詞、千分位或幣別才看得出來
        ("出貨 2000 台、員工 1980 人、指數 2050 點", 3),
        ("目標價 2050 元、NT$2080、US$ 2100", 3),
        ("營收 2,050 億、2050 億", 2),
        ("價格 1999.5、2001.25", 2),
        ("2450 年的價格", 1),  # 1900–2099 以外不是年份
    ],
)
def test_year_like_values_with_units_counted(text: str, expected: int) -> None:
    assert fa_check.count_numbers(text) == expected


@pytest.mark.parametrize(
    "text",
    ["目標價 2050、2080", "三情境目標價 1980、2040、2090，2027 年底前驗證。", "命中次數 7/10、8/10", "槓桿 1:20"],
)
def test_tradeoff_bare_year_date_time_lookalikes_not_counted(text: str) -> None:
    """刻意的取捨：不帶單位的年份形數字、合法 M/D、H:MM 一律當成年份、日期、時間。

    報告的正常寫法會帶「元」或 NT$；為了這類寫法把「In 2025, we ramped…」「8/5 收盤」「9:00」
    算成數值，會讓照模板寫的報告誤報（使用者 2026-11-12 的判準：常規路徑優先）。
    """
    assert fa_check.count_numbers(text) == 0


@pytest.mark.parametrize(
    "text",
    ["價格區間 2450-12-3、2600-11-5 與 2700/10/2。", "目標價 2450-12、2600-11、2700-10。"],
)
def test_dates_need_a_real_year(text: str) -> None:
    # 完整日期、年月的年份必須是 1900–2099；2450-12-3 不是日期，數字照計（拆成幾個不重要）
    assert fa_check.count_numbers(text) >= 3


# --- HTML 標籤：<name 之後只能接 >、/>，或空白加字母開頭的屬性 --------------------


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("永續成長須滿足 g<WACC 時，終端成長 2.5%、WACC 8.5%、終端倍數 12x 的組合才成立 > 同業", 3),
        ("EPS <a 3.82 > 2.10 也 1.5", 3),
        ("x<y 1 2 3 4 5 6>z", 6),
        ("毛利率<b 30% 40% 50%>c", 3),
        ('<abbr title="12 34 56">營收</abbr> 12 億', 1),
        ('營收 <span data-x="1">12</span> 億、<br/>34 億', 2),
        # 屬性必須是「名稱」或「名稱=值」的序列
        ("r<g if 2.5%, 3.0% and 3.5% > cap.", 3),
        ("<WACC data-x 2.5%、3.0%、3.5%> 另一句。", 3),
        ("營收 <a b=12 c=13 d=14> 億", 0),  # 合法標籤，屬性值不顯示
        ("營收 <span title=12%>13%</span>、<b>14%</b>、15%", 3),
    ],
)
def test_only_real_html_tags_stripped(text: str, expected: int) -> None:
    assert fa_check.count_numbers(text) == expected


@pytest.mark.parametrize(
    "tail",
    ["（EPS 0.5、ROE 8%、毛利率 25%）", '<span class="tag l1">EPS 0.5、ROE 8%</span>', "(淨利 1 億、EPS 0.5)"],
)
def test_sentence_tail_with_numbers_is_a_sentence(tail: str) -> None:
    # 句號後的括號、徽章只有在不含數值時才不另算一句；含數值就是另一句
    assert fa_check.count_sentences("營收 12 億、毛利 3 億。" + tail) == 2


def test_comment_inside_list_continuation_is_hidden() -> None:
    # pandoc：清單項下、空行後縮排 4 格的註解是清單內容裡的註解，隱藏不顯示
    assert _levels("- 項目\n\n    <!-- 12 13 14 15 16 17 18 19 20 21 -->\n") == []
    assert _levels("- 項目\n\n    <!--\n    12 13 14 15 16 17 18 19 20 21\n    -->\n") == []


@pytest.mark.parametrize(
    ("line", "kind"),
    [
        ("1) 項目", "list"), ("(1) 項目", "list"), ("(a) 項目", "list"), ("a. 項目", "list"),
        ("i. 項目", "list"), ("ii) 項目", "list"), ("#. 項目", "list"), ("A.  項目", "list"),
        ("A) 項目", "list"),
        # pandoc：大寫字母（含大寫羅馬數字）＋句點後只有一格空白時不是清單
        ("A. 項目", None), ("I. 我認為", None), ("1)項目", None),
    ],
)
def test_fancy_list_markers_follow_pandoc(line: str, kind: str | None) -> None:
    assert fa_check.block_kind(line) == kind


_FA5 = "甲 11% 12% 13% 14% 15%"  # 單獨都是 INFO，併段後 10 個 → RED
_FB5 = "乙 21% 22% 23% 24% 25%"


@pytest.mark.parametrize(
    ("text", "merged"),
    [
        (f"1) {_FA5}\n2) {_FB5}\n", False),  # 各自是清單項
        (f"(a) {_FA5}\n(b) {_FB5}\n", False),
        (f"i. {_FA5}\nii. {_FB5}\n", False),
        (f"{_FA5}\n1) {_FB5}\n", True),  # 段落後沒空行：pandoc 併進段落
        (f"1) {_FA5}\n{_FB5}\n", True),  # 清單項的惰性續行
        (f"{_FA5}\nA. {_FB5}\n", True),
    ],
)
def test_fancy_list_segmentation_follows_pandoc(text: str, merged: bool) -> None:
    assert ("RED" in _levels(text)) is merged


# --- front matter：BOM 與前置空行之後也略過（與 md2pdf 一致）---------------------

_DENSE_FM = (
    "---\ntitle: T\nkpi:\n  - {label: A, value: \"11% 12% 13% 14% 15% 16% 17% 18% 19% 20%\"}\n---\n\n正文\n"
)


@pytest.mark.parametrize("prefix", ["", "﻿", "\n\n", "﻿\n \n"])
def test_front_matter_after_bom_or_blank_lines_skipped(prefix: str) -> None:
    assert _levels(prefix + _DENSE_FM) == []


# --- 句號後的結尾標記不另算一句 ---------------------------------------------------


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("**結論。**", 1),
        ("**粗體**。", 1),  # 對照組：句號在粗體外
        ("*斜體。*", 1),
        ("__底線粗體。__", 1),
        ("**結論。** 後面還有一句。", 2),
        ("**第一句。第二句。**", 2),
        ("（括號內整句。）", 1),
        ("他說「這是結論。」", 1),
        ("`程式碼。`", 1),
        ('<span class="x">標籤內。</span>', 1),
        ("一句。（補充說明。）", 2),
        # F1 單行結論例外：句號後只跟著資料層級徽章、腳註或括號出處，不多算一句
        ('毛利率 30%、營益率 20%。<span class="tag l1">公司揭露</span>', 1),
        ("毛利率 30%、營益率 20%。[^1]", 1),
        ("毛利率 30%、營益率 20%。（2026-07-24 法說會簡報 p.12）", 1),
        ("毛利率 30%、營益率 20%。<span>另一句話</span>", 2),
        ("毛利率 30%。（補充）另一句。", 2),
    ],
)
def test_closing_markup_after_period_is_not_a_sentence(text: str, expected: int) -> None:
    assert fa_check.count_sentences(text) == expected


@pytest.mark.parametrize(
    "tail",
    ['<span class="tag l1">公司揭露</span>', "[^12]", "（2026-07-24 法說會簡報 p.12）"],
)
def test_single_line_conclusion_with_badge_or_citation_is_info(tail: str) -> None:
    assert _levels("稼動率 68%、良率 92%、毛利率 30%。" + tail + "\n") == []


# --- 段落邊界與 pandoc 一致（md2pdf 用 pandoc markdown，段落後沒有空行時多數區塊會併進段落）---

_A5 = "甲 11% 12% 13% 14% 15%"
_B5 = "乙 21% 22% 23% 24% 25%"


@pytest.mark.parametrize(
    ("first", "second", "merged"),
    [
        (_A5, f"- {_B5}", True),
        (_A5, f"1. {_B5}", True),
        (_A5, f"> {_B5}", True),
        (_A5, f"## {_B5}", True),
        (_A5, f"| {_B5} | x |\n|---|---|\n| 1 | 2 |", True),
        (_A5, f"```\n{_B5}\n```", False),
        (_A5, f"<div>\n{_B5}\n</div>", False),
        (_A5, f"- - -\n{_B5}", True),
        (f"- {_A5}", f"> {_B5}", True),
        (f"- {_A5}", f"## {_B5}", True),
        (f"- {_A5}", f"| {_B5} | x |\n|---|---|\n| 1 | 2 |", True),
        (f"- {_A5}", f"<div>\n{_B5}\n</div>", True),
        (f"- {_A5}", f"---\n{_B5}", False),  # 單行清單項＋--- 是 setext 標題
        (f"1. {_A5}", f"---\n{_B5}", False),
        (f"- {_A5}", f"- {_B5}", False),
        (f"1. {_A5}", f"2. {_B5}", False),
        (f"> {_A5}", _B5, True),  # 引述的惰性續行
        (f"> {_A5}", f"- {_B5}", True),
        (f"> {_A5}", f"> ## {_B5}", True),
        (f"> - {_A5}", _B5, True),
        (f"> - {_A5}", f"> - {_B5}", False),
    ],
)
def test_paragraph_boundaries_follow_pandoc(first: str, second: str, merged: bool) -> None:
    levels = _levels(first + "\n" + second + "\n")
    assert ("RED" in levels) is merged, levels


def test_lazy_cases_from_review() -> None:
    # 驗證者回報：段落後直接接清單、引述、標題或表格時，兩半各自過關
    for follower in ("- 毛利率 25%、營益率 8%、淨利率 5%。", "> 毛利率 25%、營益率 8%、淨利率 5%。",
                     "## 毛利率 25%、營益率 8%、淨利率 5%。", "1. 毛利率 25%、營益率 8%、淨利率 5%。"):
        assert _levels("營收 12 億、毛利 3 億、淨利 1 億。\n" + follower + "\n") == ["ORANGE"], follower


def test_bold_conclusion_with_inner_period_is_single_line_info() -> None:
    # F1 例外：單行結論句 3–5 個數字可容忍；句號放在粗體內不得變成兩句
    assert _levels("> **`V0_base` 為 NT$2,540.45，較現價 NT$2,450 僅高 3.7%。**\n") == []
    assert _levels("**營收 11.5%、毛利 12.5%、淨利 13.5%。**\n") == []
    assert _levels("**營收 11.5%、毛利 12.5%。** 淨利 13.5%。\n") == ["YELLOW"]


# --- Markdown 跳脫字元：檢查器看到的要和 PDF 顯示的一致 -------------------------------


def _padded_to(limit: int, text: str) -> str:
    while fa_check.visible_length(text) < limit:
        text = "字" + text
    return text


def test_escaped_punctuation_not_counted_in_visible_length() -> None:
    plain = _padded_to(49, "營收 11.5%、毛利 12.5%、淨利 13.5%、現金 14.5%，O'Neil 與 D'Arcy 看法一致")
    escaped = plain.replace("'", "\\'")
    assert fa_check.visible_length(plain) == 49
    assert fa_check.visible_length(escaped) == 49
    assert _levels(escaped) == _levels(plain) == []


def test_escaped_range_counts_as_one_number() -> None:
    assert fa_check.count_numbers("區間 5\\~10 倍") == fa_check.count_numbers("區間 5~10 倍") == 1
    text = "區間 5\\~10、6\\~11、7\\~12、8\\~13、9\\~14。另一句。\n"
    assert _levels(text) == _levels(text.replace("\\~", "~")) == ["YELLOW"]


def test_escaped_footnote_marker_excluded() -> None:
    assert fa_check.count_numbers("腳註\\[1\\] 與 \\[12\\]、\\[^3\\]") == 0
    text = "營收 11.5%\\[1\\]、毛利 12.5%\\[2\\]。\n"
    assert _levels(text) == _levels(text.replace("\\[", "[").replace("\\]", "]")) == []


def test_escaped_pipe_stays_inside_its_cell() -> None:
    row = "| x \\| y | 11% 12% 13% |"
    assert len(fa_check._split_cells(row)) == 2
    hits = fa_check.check_text("| a | b |\n|---|---|\n" + row + "\n")
    assert [(h.line, h.level, h.numbers) for h in hits] == [(3, "CELL", 3)]
    assert _levels("| a | b |\n|---|---|\n| 1 \\| 2 \\| 3 | y |\n") == ["CELL"]


def test_backslash_inside_code_is_literal() -> None:
    assert fa_check.visible_length("`a\\*b`") == 4
    assert fa_check.visible_length("a\\*b") == 3
    # code 裡的反斜線是字面值，`5\~10` 是兩個數字；跳脫的反引號不開啟 code span，12 照計
    assert fa_check.count_numbers("`5\\~10` 與 \\`12\\`") == 3


# --- 範例與模板必須通過自己的檢查 ---------------------------------------------------

_PLUGIN = _SCRIPTS_DIR.parents[2]
_SHIPPED_REPORTS = [
    _PLUGIN / "examples" / "sample-report.md",
    *sorted((_SCRIPTS_DIR.parent / "templates").glob("*.md")),
]


@pytest.mark.parametrize("path", _SHIPPED_REPORTS, ids=lambda p: p.name)
def test_shipped_report_passes_fa_check(path: Path) -> None:
    """SKILL.md 工作流程第 6 步規定 fa_check 要 0 hit 才產 PDF。

    範例與模板是讀者照抄的形狀：它們自己有命中，等於示範檢查器不准的寫法。
    """
    hits = fa_check.check_text(path.read_text(encoding="utf-8"))
    assert [f"{h.line}: {h.level} {h.numbers} {h.snippet}" for h in hits] == []


def test_shipped_reports_cover_sample_and_four_templates() -> None:
    names = [p.name for p in _SHIPPED_REPORTS]
    assert names[0] == "sample-report.md"
    assert len(names) == 5


# --- 測試本身不得在 plugin 目錄寫 pyc ----------------------------------------------


def test_loading_script_writes_no_bytecode(tmp_path: Path) -> None:
    import os
    import subprocess

    prefix = tmp_path / "pyc"
    env = {k: v for k, v in os.environ.items() if k != "PYTHONDONTWRITEBYTECODE"}
    env["PYTHONPYCACHEPREFIX"] = str(prefix)
    tests_dir = Path(__file__).resolve().parent
    code = f"import sys; sys.path.insert(0, {str(tests_dir)!r}); import test_fa_check"
    subprocess.run([sys.executable, "-c", code], env=env, check=True, capture_output=True)
    written = [p.name for p in prefix.rglob("*.pyc") if p.name.startswith("fa_check.")]
    assert written == []
