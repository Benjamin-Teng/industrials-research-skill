"""把互動頁的列印版輸出成 PDF（A4）。

用法：python print_pdf.py <互動頁.html> <輸出.pdf> [--allow-missing-images]

- 互動頁是沒有 `<!doctype html>` 外殼的片段；本腳本包上外殼後，以 `_print_*.html` 的暫存檔名放在
  互動頁的同一層開啟（相對路徑的圖片才讀得到），完成（或失敗）後刪除。
- 以 headless Chromium 打開頁面、等頁面載入完（圖片都已載入或失敗），呼叫 `walkthrough.setPrint(true)`
  進列印版，等列印版裡的圖片也載入完，再用 `page.pdf()` 輸出（A4、列印背景色）。
  每一步從新頁開始，每一拍不跨頁，由頁面的 `@media print` 負責。
- 頁面 console 出現「walkthrough：… 缺值」、圖片載入失敗、或發生 JS 例外時停止，不輸出 PDF。
  確認要用替代卡片交付時加 `--allow-missing-images`：圖片載入失敗照樣輸出（PDF 上是替代卡片），
  stderr 逐張列出改用替代卡片的圖；缺值與 JS 例外照樣停止。
  判定與 build_walkthrough_md.py 共用同一套（同資料夾，以檔案路徑載入，不需要 research-report-output）。
- 只依賴 Playwright（chromium），不需要 pandoc 或 research-report-output。
- exit code：0 成功；1 頁面有缺值、例外或圖片載入失敗、引擎沒有列印版、瀏覽器或檔案出錯、輸出為空
  （原因印在 stderr，一行）；2 用法錯誤。
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType
from typing import Any


def _load_build_module() -> ModuleType:
    """以檔案路徑載入同資料夾的 build_walkthrough_md（目錄名含連字號，無法用一般 import）；不寫 __pycache__。"""
    path = Path(__file__).resolve().with_name("build_walkthrough_md.py")
    spec = importlib.util.spec_from_file_location("_ptw_build_walkthrough_md", path)
    if spec is None or spec.loader is None:
        raise ImportError(f"無法載入 {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    old = sys.dont_write_bytecode
    sys.dont_write_bytecode = True
    try:
        spec.loader.exec_module(module)
    finally:
        sys.dont_write_bytecode = old
    return module


_bw = _load_build_module()
SHELL_HEAD: str = _bw._SHELL_HEAD
SHELL_TAIL: str = _bw._SHELL_TAIL
MISSING = _bw.MISSING
IMAGE_HOOK = _bw.IMAGE_HOOK
wrap_fragment = _bw.wrap_fragment

# 列印版裡的圖片（快照複製出來的 <image>）逐一等到載入完成或失敗
_WAIT_PRINT_IMAGES = """ms => Promise.race([
  Promise.all([...document.querySelectorAll('#printView image')].map(im => new Promise(done => {
    const img = new Image(); img.onload = img.onerror = done; img.src = im.getAttribute('href') || '';
  }))),
  new Promise(done => setTimeout(done, ms)),
])"""


def print_pdf(page: Path, pdf: Path, *, browser: Any = None, allow_missing_images: bool = False) -> Path:
    """互動頁 → 列印版 PDF。回傳 PDF 路徑；頁面有缺值、例外、圖片載入失敗或輸出為空時 raise RuntimeError。

    `browser` 傳入已啟動的 Playwright browser 時沿用（同一個 process 只能有一個 sync Playwright）；
    省略時自己啟動 headless chromium。`allow_missing_images=True` 時圖片載入失敗照樣輸出，並在 stderr 逐張列出。
    """
    page = page.resolve()
    pdf = pdf.resolve()
    if not page.is_file():
        raise FileNotFoundError(f"找不到互動頁：{page}")
    if pdf.is_dir():
        raise IsADirectoryError(f"輸出路徑是資料夾：{pdf}")
    source = page.read_text(encoding="utf-8")
    pdf.parent.mkdir(parents=True, exist_ok=True)
    page_html = _bw.write_shell(page, source, "_print_")
    try:
        if browser is None:
            from playwright.sync_api import sync_playwright

            with sync_playwright() as pw:
                chromium = pw.chromium.launch(headless=True)
                try:
                    _render(chromium, page_html, pdf, allow_missing_images)
                finally:
                    chromium.close()
        else:
            _render(browser, page_html, pdf, allow_missing_images)
    finally:
        page_html.unlink(missing_ok=True)
    if not pdf.is_file() or pdf.stat().st_size == 0:
        raise RuntimeError(f"輸出的 PDF 是空的：{pdf}")
    return pdf


def _render(browser: Any, page_html: Path, pdf: Path, allow_missing_images: bool = False) -> None:
    from playwright.sync_api import Error as PlaywrightError

    ctx = browser.new_context(viewport={"width": 1180, "height": 1000}, color_scheme="light")
    try:
        pg = ctx.new_page()
        watch = _bw.PageWatch(pg, page_html.parent)
        watch.open(pg, page_html.as_uri())  # 等圖片載入或失敗；逾時的圖視同載入失敗
        try:  # 字型載入失敗（離線）也會結束等待；等不到就用備援字型繼續
            pg.wait_for_function("() => document.fonts.status === 'loaded'", timeout=10_000)
        except PlaywrightError:
            pass
        if not pg.evaluate("typeof walkthrough.setPrint === 'function'"):
            raise RuntimeError("這個頁面的引擎沒有列印版，請把頁面的引擎區塊換成新骨架的版本")
        pg.evaluate("walkthrough.setPrint(true)")
        pg.evaluate(_WAIT_PRINT_IMAGES, _bw.IMAGE_TIMEOUT_MS)
        try:
            fallback = watch.raise_if_problems(pg, allow_missing_images)
        except ValueError as exc:
            raise RuntimeError(f"頁面有缺值或例外，不輸出 PDF：{exc}") from None
        pg.emulate_media(media="print")
        pg.pdf(path=str(pdf), format="A4", print_background=True, prefer_css_page_size=True)
        pg.evaluate("0")
        if watch.errors:  # 產 PDF 途中才丟出的 JS 例外（例如計時器）：不交付這份 PDF
            pdf.unlink(missing_ok=True)
            raise RuntimeError("頁面錯誤，不輸出 PDF：" + "；".join(dict.fromkeys(watch.errors)))
        _bw.report_fallback_images(fallback)
    finally:
        ctx.close()


def main(argv: list[str]) -> int:
    _bw.force_utf8_stdio()
    parsed = _bw.parse_cli(argv, 2)
    if parsed is None:
        print(f"用法：python print_pdf.py <互動頁.html> <輸出.pdf> [{_bw.ALLOW_MISSING_IMAGES}]", file=sys.stderr)
        return 2
    (page_arg, pdf_arg), allow = parsed
    try:
        from playwright.sync_api import Error as PlaywrightError
    except ImportError:
        print(
            "停止輸出：這個環境沒有 Playwright，請改用瀏覽器直接開啟互動頁、按「列印版」另存 PDF（方法檔 5.4）",
            file=sys.stderr,
        )
        return 1

    try:
        pdf = print_pdf(Path(page_arg), Path(pdf_arg), allow_missing_images=allow)
    except (ValueError, RuntimeError, OSError, PlaywrightError) as exc:
        print(f"停止輸出：{_bw.one_line(exc)}", file=sys.stderr)
        return 1
    print(f"pdf={pdf} bytes={pdf.stat().st_size}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
