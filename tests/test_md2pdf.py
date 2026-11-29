"""md2pdf.py 的測試：純函式單元測試，加上需要 pandoc＋chromium 的端到端測試。

缺 pandoc 或 playwright 時預設 skip；設 `REQUIRE_BROWSER=1` 時改為 fail（與 browser_helpers 同一規則）。
"""

from __future__ import annotations

import importlib.util
import os
import shutil
import struct
import subprocess
import sys
import zlib
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

_SCRIPTS_DIR = (
    Path(__file__).resolve().parent.parent
    / "plugins"
    / "research-report-kit"
    / "skills"
    / "research-report-output"
    / "scripts"
)
_SCRIPT = _SCRIPTS_DIR / "md2pdf.py"
_CSS = _SCRIPTS_DIR.parent / "assets" / "report.css"

_spec = importlib.util.spec_from_file_location("md2pdf", _SCRIPT)
assert _spec is not None and _spec.loader is not None
md2pdf: ModuleType = importlib.util.module_from_spec(_spec)
sys.modules["md2pdf"] = md2pdf
_old_dont_write = sys.dont_write_bytecode
sys.dont_write_bytecode = True  # 載入腳本時不在 plugin 目錄寫 __pycache__
try:
    _spec.loader.exec_module(md2pdf)
finally:
    sys.dont_write_bytecode = _old_dont_write


def test_toc_does_not_double_escape_ampersand() -> None:
    _, toc = md2pdf.build_toc("<h2>5.3 O&amp;M 服務</h2>")
    assert "5.3 O&amp;M 服務" in toc
    assert "&amp;amp;" not in toc


def test_toc_does_not_double_escape_less_than() -> None:
    _, toc = md2pdf.build_toc("<h3>A &lt; B</h3>")
    assert ">A &lt; B<" in toc
    assert "&amp;lt;" not in toc


# ---------------------------------------------------------------- front matter
def test_front_matter_after_bom_and_blank_lines_is_parsed() -> None:
    for prefix in ("﻿", "\n\n", "﻿\n  \n"):
        meta, body = md2pdf.split_front_matter(prefix + "---\ntitle: 真標題\n---\n\n## 一\n")
        assert meta == {"title": "真標題"}, repr(prefix)
        assert body.lstrip().startswith("## 一")


def test_front_matter_scalars_stay_strings() -> None:
    meta, _ = md2pdf.split_front_matter(
        "---\nticker: 0050\nversion: 1.10\ndate: 2026-08-06\nflag: yes\nholding_horizon_months: 12\n"
        "edge_status:\nkpi:\n  - {label: 現價, value: 28.50, note: 2026-08-05 收盤}\n---\n"
    )
    assert meta["ticker"] == "0050"
    assert meta["version"] == "1.10"
    assert meta["date"] == "2026-08-06"
    assert meta["flag"] == "yes"
    assert meta["holding_horizon_months"] == "12"
    assert meta["edge_status"] is None
    assert meta["kpi"] == [{"label": "現價", "value": "28.50", "note": "2026-08-05 收盤"}]


@pytest.mark.parametrize(
    "text",
    [
        "---\ntitle: 沒有結尾\n\n## 一\n",  # 未閉合
        "---\n標題: 未閉合\n\n## 一\n",  # 未閉合，非 ASCII 的 key
        "---\ntitle: [壞掉\n---\n",  # YAML 語法錯
        "---\n- 不是\n- 對照表\n---\n",  # 不是 mapping
    ],
)
def test_broken_front_matter_raises(text: str) -> None:
    with pytest.raises(md2pdf.FrontMatterError):
        md2pdf.split_front_matter(text)


# ---------------------------------------------------------------- KPI 結構檢查
_KPI_UNQUOTED_COMMA = "---\nkpi:\n  - {label: 市值, value: \"NT$1,234\", note: 合計 NT$1,234 億}\n---\n"


def test_kpi_unquoted_comma_extra_key_raises() -> None:
    with pytest.raises(md2pdf.FrontMatterError) as exc_info:
        md2pdf.split_front_matter(_KPI_UNQUOTED_COMMA)
    msg = str(exc_info.value)
    assert "第 1 張" in msg
    assert "234 億" in msg
    assert "雙引號" in msg
    assert "\n" not in msg


def test_kpi_quoted_values_pass_and_render_whole() -> None:
    meta, _ = md2pdf.split_front_matter(
        "---\nkpi:\n  - {label: 市值, value: \"NT$1,234\", note: \"合計 NT$1,234 億\", tone: bull}\n---\n"
    )
    html_out = md2pdf.kpi_html(meta["kpi"])
    assert "合計 NT$1,234 億" in html_out


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("---\nkpi:\n  - 現價 NT$28.5\n---\n", "第 1 張"),  # 卡片是字串
        ("---\nkpi: 現價 NT$28.5\n---\n", "清單"),  # kpi 不是清單
    ],
)
def test_kpi_bad_structure_raises(text: str, expected: str) -> None:
    with pytest.raises(md2pdf.FrontMatterError, match=expected) as exc_info:
        md2pdf.split_front_matter(text)
    assert "kpi" in str(exc_info.value)


@pytest.mark.parametrize(
    "text",
    [
        "---\ntitle: T\n---\n",  # 沒有 kpi
        "---\ntitle: T\nkpi:\n---\n",  # kpi: 不填值
    ],
)
def test_kpi_absent_or_empty_passes(text: str) -> None:
    meta, _ = md2pdf.split_front_matter(text)
    assert md2pdf.kpi_html(meta.get("kpi")) == ""


@pytest.mark.parametrize(
    "text",
    [
        "---\nkpi:\n  - {label: 現價, value: \"NT$28.5\", note: , tone: }\n---\n",  # note、tone 留空
        "---\nkpi:\n  - {label: , value: \"NT$28.5\", note: }\n---\n",  # label 留空
    ],
)
def test_kpi_null_values_render_blank(text: str) -> None:
    meta, _ = md2pdf.split_front_matter(text)
    html_out = md2pdf.kpi_html(meta["kpi"])
    assert "None" not in html_out
    assert 'class="note"' not in html_out
    assert "NT$28.5" in html_out


# ---------------------------------------------------------------- 封面
def test_empty_disclaimer_uses_default_not_none() -> None:
    cover = md2pdf.cover_html({"title": "T", "disclaimer": None})
    assert md2pdf.DISCLAIMER in cover
    assert ">None<" not in cover


def test_disclaimer_is_escaped() -> None:
    cover = md2pdf.cover_html({"title": "T", "disclaimer": "未納入 <ESG 評分> & 其他"})
    assert "未納入 &lt;ESG 評分&gt; &amp; 其他" in cover


def test_cover_shows_leading_zero_ticker() -> None:
    meta, _ = md2pdf.split_front_matter("---\nticker: 0050\nversion: 1.10\n---\n")
    cover = md2pdf.cover_html(meta)
    assert ">0050<" in cover
    assert ">1.10<" in cover


# ---------------------------------------------------------------- 渲染依賴
def _write_png(path: Path, width: int, height: int) -> None:
    """不靠 Pillow 寫一張純色 RGB PNG。"""
    raw = b"".join(b"\x00" + bytes([200, 30, 30]) * width for _ in range(height))

    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data))

    path.write_bytes(
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(raw))
        + chunk(b"IEND", b"")
    )


def _pdf_image_sizes(pdf: Path) -> list[tuple[int, int]]:
    """列出 PDF 內所有影像 XObject 的像素尺寸（含 Form XObject 內層）。"""
    from pypdf import PdfReader

    sizes: list[tuple[int, int]] = []

    def walk(resources: Any) -> None:
        xobjects = (resources or {}).get("/XObject")
        if not xobjects:
            return
        for ref in xobjects.get_object().values():
            obj = ref.get_object()
            if obj.get("/Subtype") == "/Image":
                sizes.append((int(obj["/Width"]), int(obj["/Height"])))
            elif obj.get("/Subtype") == "/Form":
                walk(obj.get("/Resources"))

    for page in PdfReader(pdf).pages:
        walk(page.get("/Resources"))
    return sizes


def _chromium_executable() -> Path | None:
    """Playwright 管理的 Chromium 執行檔路徑；取不到時回傳 None。"""
    from browser_helpers import _shared_playwright
    from playwright.sync_api import Error as PlaywrightError

    try:
        return Path(_shared_playwright().chromium.executable_path)
    except (PlaywrightError, OSError):  # 取不到路徑就當成沒有可用的 Chromium
        return None


def _require_renderer() -> None:
    """缺 pandoc、playwright 套件或 Chromium 本體時 skip；`REQUIRE_BROWSER=1` 時改為 fail。"""
    missing = [
        name
        for name, ok in (
            ("pandoc", shutil.which("pandoc") is not None),
            ("playwright", importlib.util.find_spec("playwright") is not None),
        )
        if not ok
    ]
    if "playwright" not in missing:
        chromium = _chromium_executable()
        if chromium is None or not chromium.exists():
            missing.append(f"Chromium 本體（{chromium}）")
    if not missing:
        return
    reason = f"需要 {'、'.join(missing)}"
    if os.environ.get("REQUIRE_BROWSER") == "1":
        pytest.fail(f"REQUIRE_BROWSER=1，但{reason}")
    pytest.skip(reason)


@pytest.fixture
def renderer() -> None:
    _require_renderer()


def test_require_renderer_fails_instead_of_skipping(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("REQUIRE_BROWSER", "1")
    monkeypatch.setattr(shutil, "which", lambda _name: None)
    with pytest.raises(pytest.fail.Exception):
        _require_renderer()
    monkeypatch.delenv("REQUIRE_BROWSER")
    with pytest.raises(pytest.skip.Exception):
        _require_renderer()


def test_require_renderer_checks_chromium_binary(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    # pandoc 與 playwright 套件都在、Chromium 本體不在時也不得當成可渲染（playwright 是 dev 依賴）
    monkeypatch.setattr(shutil, "which", lambda _name: "pandoc")
    monkeypatch.setattr(sys.modules[__name__], "_chromium_executable", lambda: tmp_path / "no-chrome.exe")
    monkeypatch.setenv("REQUIRE_BROWSER", "1")
    with pytest.raises(pytest.fail.Exception, match="Chromium"):
        _require_renderer()


def _run(md: Path, *args: str, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    full_env = dict(os.environ)
    if env:
        full_env.update(env)
    return subprocess.run(
        [sys.executable, "-B", str(_SCRIPT), str(md), *args],
        capture_output=True, text=True, encoding="utf-8", check=False, env=full_env,
    )


# ---------------------------------------------------------------- 端到端：圖片
def test_relative_image_is_embedded_at_original_size(tmp_path: Path, renderer: None) -> None:
    # 報告目錄名含空白與中文：檔案 URI 必須正確編碼，否則 Windows 上載不到
    report_dir = tmp_path / "報告 目錄"
    (report_dir / "fig").mkdir(parents=True)
    _write_png(report_dir / "fig" / "chart.png", 120, 120)
    md = report_dir / "report.md"
    md.write_text(
        "---\ntitle: 測試\n---\n\n## 第一節\n\n![圖](fig/chart.png)\n",
        encoding="utf-8",
    )

    result = _run(md)

    assert result.returncode == 0, result.stderr
    # 破圖時 Chromium 只嵌入 14×16 的破圖圖示
    assert (120, 120) in _pdf_image_sizes(report_dir / "report.pdf")
    # 中間 HTML 不留在報告目錄
    assert sorted(p.name for p in report_dir.iterdir()) == ["fig", "report.md", "report.pdf"]


def test_broken_images_fail_and_are_listed(tmp_path: Path, renderer: None) -> None:
    _write_png(tmp_path / "ok.png", 20, 20)
    md = tmp_path / "r.md"
    md.write_text(
        "---\ntitle: T\n---\n\n## 一\n\n![好](ok.png)\n\n![缺](fig/not-there.png)\n\n![井號](<圖 #1.png>)\n",
        encoding="utf-8",
    )

    result = _run(md)

    assert result.returncode != 0
    assert "fig/not-there.png" in result.stderr
    assert "#1.png" in result.stderr
    assert "ok.png" not in result.stderr
    assert not (tmp_path / "r.pdf").exists()
    assert sorted(p.name for p in tmp_path.iterdir()) == ["ok.png", "r.md"]


# ---------------------------------------------------------------- 端到端：front matter
def test_bom_front_matter_reaches_cover(tmp_path: Path, renderer: None) -> None:
    md = tmp_path / "r.md"
    md.write_bytes(b"\xef\xbb\xbf---\ntitle: BOM\xe6\xa8\x99\xe9\xa1\x8c\n---\n\n## \xe4\xb8\x80\n")

    result = _run(md, "--keep-html")

    assert result.returncode == 0, result.stderr
    assert "BOM標題" in (tmp_path / "r.front.html").read_text(encoding="utf-8")


def _pdf_text(pdf: Path) -> str:
    """PDF 文字層；以 NFKC 正規化，把部分字型抽出的康熙部首（⼆、⾯）還原成一般漢字，並合併連續空白。"""
    import re
    import unicodedata

    from pypdf import PdfReader

    text = unicodedata.normalize("NFKC", "".join(page.extract_text() or "" for page in PdfReader(pdf).pages))
    return re.sub(r"[ \t]+", " ", text)


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        ("## 一、本文\n\n本文內容。\n\n---\n## 二、附錄 A\n---\n\n附錄內容。\n", ["二、附錄", "附錄內容"]),
        ("## 一\n\n前文\n\n---\n- 清單一\n- 清單二\n---\n\n後文\n", ["清單一", "後文"]),
        # 關掉 multiline_tables：---／一行文字／--- 不再變成單格表格
        ("前文。\n\n---\n營收 12 億、毛利 3 億。下季再看。\n---\n\n後文。\n", ["營收 12 億", "後文"]),
        # 關掉 pandoc_title_block：front matter 後第一行以 % 開頭也照常顯示
        ("% 毛利率 30% 為本季重點\n\n## 一\n\n內文\n", ["% 毛利率 30% 為本季重點", "內文"]),
    ],
)
def test_body_dash_blocks_stay_in_pdf(tmp_path: Path, renderer: None, body: str, expected: list[str]) -> None:
    # 內文的 --- 只是分隔線：front matter 由 md2pdf 自己切，pandoc 不得再把內文的 YAML 區塊吞掉
    md = tmp_path / "r.md"
    md.write_text("---\ntitle: 封面\n---\n\n" + body, encoding="utf-8")

    result = _run(md, "--no-cover", "--no-toc")

    assert result.returncode == 0, result.stderr
    text = _pdf_text(tmp_path / "r.pdf")
    for word in expected:
        assert word in text, (word, text)


@pytest.mark.parametrize(
    "md",
    [
        "說明在前\n\n---\ntitle: 放錯位置的標題\nticker: TWSE:2330\n---\n\n## 一\n\n內文\n",
        "---\ntitle: 真封面\n---\n\n## 一\n\n內文\n\n---\nsubtitle: 第二份\n---\n",
    ],
)
def test_misplaced_front_matter_is_an_error(tmp_path: Path, md: str) -> None:
    path = tmp_path / "r.md"
    path.write_text(md, encoding="utf-8")
    with pytest.raises(md2pdf.FrontMatterError, match="開頭"):
        md2pdf.check_misplaced_front_matter(md2pdf.split_front_matter(md)[1])
    result = _run(path)
    assert result.returncode != 0
    assert "開頭" in result.stderr and "Traceback" not in result.stderr


@pytest.mark.parametrize(
    "md",
    [
        "前文\n\n---\n\n說明：這只是分隔線之間的一段。\n\n---\n",  # 分隔線之間有空行
        "```yaml\n---\ntitle: 程式碼範例\n---\n```\n",  # fence 裡的範例
        "前文\n\n---\nNote: 不是 front matter 的鍵\n---\n",
    ],
)
def test_dash_blocks_that_are_not_front_matter_pass(md: str) -> None:
    md2pdf.check_misplaced_front_matter(md)


# ---------------------------------------------------------------- pandoc 格式：會改寫一般文字的擴充都關掉
_DISABLED_EXTENSIONS = (
    "yaml_metadata_block", "multiline_tables", "simple_tables", "grid_tables", "pandoc_title_block",
    "example_lists", "citations", "tex_math_dollars", "subscript", "superscript", "line_blocks", "raw_tex",
    "latex_macros", "definition_lists", "inline_notes", "table_captions",
)


def test_fancy_lists_stays_enabled() -> None:
    # 「1)」「(a)」「i.」是報告常見的編號寫法；fancy_lists 只多認幾種清單編號，不會吃掉文字
    assert "-fancy_lists" not in md2pdf._PANDOC_FORMAT


@pytest.mark.parametrize(
    "md",
    ["1) 甲\n2) 乙\n", "(1) 甲\n(2) 乙\n", "(a) 甲\n(b) 乙\n", "i. 甲\nii. 乙\n", "A.  甲\nB.  乙\n"],
)
def test_fancy_list_markers_become_ordered_lists(renderer: None, md: str) -> None:
    body, _ = md2pdf.build_body(md)
    assert "<ol" in body and "<li>甲</li>" in body, body


def test_pandoc_format_disables_text_rewriting_extensions() -> None:
    for ext in _DISABLED_EXTENSIONS:
        assert f"-{ext}" in md2pdf._PANDOC_FORMAT, ext
        assert f"+{ext}" not in md2pdf._PANDOC_FORMAT, ext


@pytest.mark.parametrize(
    ("md", "present", "absent"),
    [
        ("隱含約 21x @6.8 兆基準路徑\n", "@6.8 兆", 'class="citation"'),  # citations
        ("| 常態化 EPS（NT$） | 每股價值 `P_H,i`（NT$） | 依據 |\n|---|---|---|\n| 1 | 2 | 3 |\n",
         "<th>每股價值 <code>P_H,i</code>（NT$）</th>", 'class="math'),  # tex_math_dollars
        ("區間 5~8 倍與 10~12 倍\n", "5~8 倍與 10~12 倍", "<sub>"),  # subscript
        ("A. 甲\n", "A. 甲", "<ol"),  # 大寫字母＋句點後只有一格空白：pandoc 不當清單
        ("營收\n: 定義\n", "營收 : 定義", "<dl>"),  # definition_lists
    ],
)
def test_plain_text_is_not_rewritten(renderer: None, md: str, present: str, absent: str) -> None:
    body, _ = md2pdf.build_body(md)
    assert present in body.replace("\n", " "), body
    assert absent not in body


# ---------------------------------------------------------------- 端到端：錯誤路徑
@pytest.mark.parametrize("value", ["0", "-5"])
def test_non_positive_timeout_is_refused(tmp_path: Path, value: str) -> None:
    md = tmp_path / "r.md"
    md.write_text("---\ntitle: T\n---\n\n## 一\n", encoding="utf-8")
    result = _run(md, "--timeout", value)
    assert result.returncode != 0
    assert "--timeout" in result.stderr and "Traceback" not in result.stderr
    assert not (tmp_path / "r.pdf").exists()



def test_missing_input_reports_clearly(tmp_path: Path) -> None:
    result = _run(tmp_path / "nope.md", env={"TEMP": str(tmp_path), "TMP": str(tmp_path), "TMPDIR": str(tmp_path)})
    assert result.returncode != 0
    assert "nope.md" in result.stderr
    assert "Traceback" not in result.stderr
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize(
    ("front_matter", "expected"),
    [
        (_KPI_UNQUOTED_COMMA, "第 1 張"),  # 多餘的 key
        ("---\ntitle: T\nkpi:\n  - 現價 NT$28.5\n---\n", "第 1 張"),  # 卡片寫成字串
        ("---\ntitle: T\nkpi: 現價 NT$28.5\n---\n", "清單"),  # kpi 不是清單
    ],
)
def test_cli_stops_on_kpi_extra_key(tmp_path: Path, front_matter: str, expected: str) -> None:
    md = tmp_path / "r.md"
    md.write_text(front_matter + "\n## 一\n", encoding="utf-8")

    result = _run(md, env={"PYTHONIOENCODING": "utf-8"})

    assert result.returncode != 0
    assert expected in result.stderr
    assert "Traceback" not in result.stderr
    assert not (tmp_path / "r.pdf").exists()


def test_missing_output_dir_reports_clearly_and_leaves_no_temp(tmp_path: Path) -> None:
    temp = tmp_path / "temp"
    temp.mkdir()
    md = tmp_path / "r.md"
    md.write_text("---\ntitle: T\n---\n\n## 一\n", encoding="utf-8")
    out = tmp_path / "no-such-dir" / "out.pdf"

    result = _run(md, "-o", str(out), env={"TEMP": str(temp), "TMP": str(temp), "TMPDIR": str(temp)})

    assert result.returncode != 0
    assert "no-such-dir" in result.stderr
    assert "Traceback" not in result.stderr
    assert list(temp.iterdir()) == []


def test_keep_html_survives_missing_browser(tmp_path: Path, renderer: None) -> None:
    browsers = tmp_path / "no-browsers"
    browsers.mkdir()
    temp = tmp_path / "temp"
    temp.mkdir()
    report = tmp_path / "report"
    report.mkdir()
    md = report / "r.md"
    md.write_text("---\ntitle: T\n---\n\n## 一\n\n內文\n", encoding="utf-8")

    result = _run(
        md, "--keep-html",
        env={"PLAYWRIGHT_BROWSERS_PATH": str(browsers), "TEMP": str(temp), "TMP": str(temp), "TMPDIR": str(temp)},
    )

    assert result.returncode != 0
    assert "Traceback" not in result.stderr
    assert "無法啟動" in result.stderr and "逾時" not in result.stderr
    assert sorted(p.name for p in report.iterdir()) == ["r.body.html", "r.front.html", "r.md"]
    assert "內文" in (report / "r.body.html").read_text(encoding="utf-8")
    assert list(temp.rglob("*.pdf")) == []


def test_load_timeout_is_reported_separately(tmp_path: Path, renderer: None) -> None:
    # 遠端圖片連得上卻永遠不回應：要報「載入逾時」，不是「瀏覽器無法啟動」
    import socket
    import threading

    server = socket.socket()
    server.bind(("127.0.0.1", 0))
    server.listen(8)
    port = server.getsockname()[1]
    held: list[Any] = []

    def hold_connections() -> None:
        try:
            while True:
                held.append(server.accept())  # 接受連線但永遠不回應
        except OSError:  # 測試結束關閉 socket
            pass

    threading.Thread(target=hold_connections, daemon=True).start()
    md = tmp_path / "r.md"
    md.write_text(f"---\ntitle: T\n---\n\n## 一\n\n![h](http://127.0.0.1:{port}/x.png)\n", encoding="utf-8")
    try:
        result = _run(md, "--no-cover", "--no-toc", "--timeout", "3")
    finally:
        server.close()

    assert result.returncode != 0
    assert "逾時" in result.stderr and "無法啟動" not in result.stderr
    assert "Traceback" not in result.stderr
    assert not (tmp_path / "r.pdf").exists()


def _fake_package(root: Path, name: str) -> Path:
    """在 root 建一個 import 時會失敗的同名套件，模擬環境缺這個套件。"""
    pkg = root / name
    pkg.mkdir(parents=True)
    (pkg / "__init__.py").write_text(f"raise ImportError('模擬缺少 {name}')\n", encoding="utf-8")
    return root


@pytest.mark.parametrize(("package", "hint"), [("playwright", "playwright install chromium"), ("pypdf", "pip install pypdf")])
def test_missing_package_gives_one_line_hint(tmp_path: Path, package: str, hint: str) -> None:
    fake = _fake_package(tmp_path / "fake", package)
    md = tmp_path / "r.md"
    md.write_text("---\ntitle: T\n---\n\n## 一\n\n內文\n", encoding="utf-8")

    result = _run(md, "--keep-html", env={"PYTHONPATH": str(fake)})

    assert result.returncode != 0
    assert "Traceback" not in result.stderr
    assert hint in result.stderr
    assert not (tmp_path / "r.pdf").exists()
    assert (tmp_path / "r.body.html").exists()  # 降級路徑：HTML 仍可交付


# ---------------------------------------------------------------- 端到端：-o 檢查
@pytest.mark.parametrize("target", ["same", "txt", "dir"])
def test_bad_output_path_is_refused(tmp_path: Path, target: str) -> None:
    md = tmp_path / "r.md"
    original = "---\ntitle: T\n---\n\n## 一\n\n內文\n"
    md.write_text(original, encoding="utf-8")
    (tmp_path / "outdir").mkdir()
    out = {"same": md, "txt": tmp_path / "out.txt", "dir": tmp_path / "outdir"}[target]

    result = _run(md, "-o", str(out))

    assert result.returncode != 0
    assert "Traceback" not in result.stderr
    assert "輸出路徑" in result.stderr
    assert md.read_text(encoding="utf-8") == original
    assert not (tmp_path / "out.txt").exists()
    assert list((tmp_path / "outdir").iterdir()) == []


# ---------------------------------------------------------------- HTML 後處理
def test_escaped_pipe_in_table_code_renders_as_pipe(renderer: None) -> None:
    md = (
        "| 假設 | 絕對擺幅 `\\|＋20% − −20%\\|` |\n|---|---|\n| a | `x\\|y` |\n\n"
        "段落裡的 `a\\|b` 保留原樣。\n"
    )
    body, _ = md2pdf.build_body(md)
    assert "<code>|＋20% − −20%|</code>" in body
    assert "<code>x|y</code>" in body
    assert "<code>a\\|b</code>" in body  # 表格外的 code span 照 CommonMark 原樣


@pytest.mark.parametrize(
    "md",
    [
        "<table><tr><td><code>raw\\|html</code></td></tr></table>\n",
        "```\n| a \\| b |\n```\n",
        "段落裡的 `a\\|b` 與 | 不是表格\n",
        "前文\n\n    | a | b |\n    |---|---|\n    | `x\\|y` | z |\n",  # 縮排 4 格的程式碼區塊
        "段落\n| a | b |\n|---|---|\n| `p\\|q` | z |\n",  # 段落後沒空行：pandoc 併進段落，不是表格
    ],
)
def test_pipe_protection_leaves_non_pipe_tables_alone(md: str) -> None:
    # md2pdf 只處理 pipe table 的儲存格；raw HTML 表格、fence、段落原樣交給 pandoc。
    # （raw HTML 裡的 \| 會被 pandoc 預設的 markdown_in_html_blocks 自己還原，那是 pandoc 的行為。）
    assert md2pdf.protect_table_code_pipes(md) == md


@pytest.mark.parametrize(
    ("md", "expected"),
    [
        ("> | a | b |\n> |---|---|\n> | `q\\|w` | e |\n", "<code>q|w</code>"),
        ("- 清單裡的表格\n\n  | a | b |\n  |---|---|\n  | `l\\|m` | n |\n", "<code>l|m</code>"),
        ("| a | b |\n|---|---|\n| `x\\\\|y` | ok |\n", "<code>x\\|y</code>"),  # GFM：\\| 只拿掉管線前的反斜線
    ],
)
def test_pipe_unescape_only_in_pipe_table_cells(renderer: None, md: str, expected: str) -> None:
    body, _ = md2pdf.build_body(md)
    assert expected in body, body


def test_long_tokens_in_cells_get_break_opportunities() -> None:
    url = "https://example.com/" + "a" * 60 + "?x=1&amp;y=2"
    out = md2pdf.break_long_tokens(f"<table><tr><td>{url}</td><td>NT$3,809.96</td></tr></table><p>{url}</p>")
    cell = out.split("<td>")[1].split("</td>")[0]
    assert "<wbr>" in cell
    assert cell.replace("<wbr>", "") == url  # 只加斷點，不改字元
    assert "&am<wbr>" not in cell and "&amp<wbr>;" not in cell  # 不拆開實體
    assert "<td>NT$3,809.96</td>" in out  # 短數值不動
    assert f"<p>{url}</p>" in out  # 只處理表格儲存格


# ---------------------------------------------------------------- 樣式（瀏覽器實算）
def _luminance(rgb: tuple[int, int, int]) -> float:
    def channel(c: int) -> float:
        s = c / 255
        return s / 12.92 if s <= 0.03928 else ((s + 0.055) / 1.055) ** 2.4

    r, g, b = (channel(c) for c in rgb)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def _contrast(a: str, b: str) -> float:
    def parse(css: str) -> tuple[int, int, int]:
        parts = css[css.index("(") + 1 : css.index(")")].split(",")
        return int(parts[0]), int(parts[1]), int(parts[2])

    la, lb = sorted((_luminance(parse(a)), _luminance(parse(b))), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def _open_print_page(browser: Any, tmp_path: Path, body: str) -> Any:
    html = tmp_path / "page.html"
    html.write_text(md2pdf.wrap(_CSS.read_text(encoding="utf-8"), body), encoding="utf-8")
    page = browser.new_page(viewport={"width": 673, "height": 900})  # A4 扣 16mm 邊界 = 178mm
    page.goto(html.as_uri())
    page.emulate_media(media="print")
    return page


def test_strong_and_links_in_table_header_are_readable(tmp_path: Path) -> None:
    from browser_helpers import launch

    body = '<table><thead><tr><th><strong>粗體欄名</strong> <a href="#x">連結欄名</a></th></tr></thead></table>'
    with launch() as browser:
        page = _open_print_page(browser, tmp_path, body)
        colors = page.evaluate(
            """() => ({
              bg: getComputedStyle(document.querySelector('th')).backgroundColor,
              strong: getComputedStyle(document.querySelector('th strong')).color,
              a: getComputedStyle(document.querySelector('th a')).color,
            })"""
        )
    assert _contrast(colors["strong"], colors["bg"]) >= 4.5, colors
    assert _contrast(colors["a"], colors["bg"]) >= 4.5, colors


def test_long_url_cell_and_long_pre_line_stay_inside_page(tmp_path: Path, renderer: None) -> None:
    from browser_helpers import launch

    url = "https://example.com/" + "a" * 160
    md = (
        "| 欄1 | 欄2 | 欄3 | 欄4 | 欄5 | 欄6 | 欄7 |\n|---|---|---|---|---|---|---|\n"
        f"| 值 | {url} | 3 | 4 | 5 | 6 | 7 |\n\n```text\n{'X' * 400}\n```\n"
    )
    body, _ = md2pdf.build_body(md)
    with launch() as browser:
        page = _open_print_page(browser, tmp_path, body)
        sizes = page.evaluate(
            """() => {
              const t = document.querySelector('table'), p = document.querySelector('pre');
              return {page: document.documentElement.clientWidth, table: t.getBoundingClientRect().width,
                      pre_scroll: p.scrollWidth, pre_client: p.clientWidth};
            }"""
        )
    assert sizes["table"] <= sizes["page"] + 1, sizes
    assert sizes["pre_scroll"] <= sizes["pre_client"] + 1, sizes


# ---------------------------------------------------------------- 測試本身不寫 pyc
def test_loading_script_writes_no_bytecode(tmp_path: Path) -> None:
    prefix = tmp_path / "pyc"
    env = {k: v for k, v in os.environ.items() if k != "PYTHONDONTWRITEBYTECODE"}
    env["PYTHONPYCACHEPREFIX"] = str(prefix)
    tests_dir = Path(__file__).resolve().parent
    code = f"import sys; sys.path.insert(0, {str(tests_dir)!r}); import test_md2pdf"
    subprocess.run([sys.executable, "-c", code], env=env, check=True, capture_output=True)
    assert [p.name for p in prefix.rglob("*.pyc") if p.name.startswith("md2pdf.")] == []
