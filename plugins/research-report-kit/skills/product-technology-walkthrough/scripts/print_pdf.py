"""把互動頁的列印版輸出成 PDF（A4）。

用法：python print_pdf.py <互動頁.html> <輸出.pdf>

- 互動頁是沒有 `<!doctype html>` 外殼的片段；本腳本包上外殼後放進 `<互動頁所在資料夾>/_printwork`
  開啟（相對路徑的 `img/` 才讀得到），完成（或失敗）後刪除 `_printwork`。
- 以 headless Chromium 打開頁面、呼叫 `walkthrough.setPrint(true)` 進列印版，再用 `page.pdf()` 輸出
  （A4、列印背景色）。每一步從新頁開始，每一拍不跨頁，由頁面的 `@media print` 負責。
- 頁面 console 出現「walkthrough：… 缺值」錯誤或發生 JS 例外時停止，不輸出 PDF。
- 只依賴 Playwright（chromium），不需要 pandoc 或 research-report-output。
- exit code：0 成功；1 頁面有缺值或例外、引擎沒有列印版、瀏覽器出錯或輸出為空；2 用法錯誤。
"""

from __future__ import annotations

import re
import shutil
import sys
from pathlib import Path
from typing import Any

# 外殼與 build_walkthrough_md.py 的 _SHELL_HEAD／_SHELL_TAIL 相同（tests 守著兩份一致）；
# 這裡自己寫一份，是為了讓本腳本不必載入 research-report-output 就能單獨使用。
SHELL_HEAD = (
    '<!doctype html><html><head><meta charset="utf-8">'
    '<meta name="viewport" content="width=device-width,initial-scale=1">'
    "<style>body{margin:0}[hidden]{display:none!important}</style></head><body>"
)
SHELL_TAIL = "</body></html>"

_MISSING = re.compile(r"^walkthrough：.*缺值")


def wrap_fragment(html: str) -> str:
    return SHELL_HEAD + html + SHELL_TAIL


def print_pdf(page: Path, pdf: Path, *, browser: Any = None) -> Path:
    """互動頁 → 列印版 PDF。回傳 PDF 路徑；頁面有缺值或例外、或輸出為空時 raise RuntimeError。

    `browser` 傳入已啟動的 Playwright browser 時沿用（同一個 process 只能有一個 sync Playwright）；
    省略時自己啟動 headless chromium。
    """
    page = page.resolve()
    pdf = pdf.resolve()
    if not page.is_file():
        raise FileNotFoundError(f"找不到互動頁：{page}")
    work = page.parent / "_printwork"
    work.mkdir(exist_ok=True)
    try:
        if (page.parent / "img").is_dir():
            shutil.copytree(page.parent / "img", work / "img", dirs_exist_ok=True)
        page_html = work / "page.html"
        page_html.write_text(wrap_fragment(page.read_text(encoding="utf-8")), encoding="utf-8")
        pdf.parent.mkdir(parents=True, exist_ok=True)
        if browser is None:
            from playwright.sync_api import sync_playwright

            with sync_playwright() as pw:
                chromium = pw.chromium.launch(headless=True)
                try:
                    _render(chromium, page_html, pdf)
                finally:
                    chromium.close()
        else:
            _render(browser, page_html, pdf)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    if not pdf.is_file() or pdf.stat().st_size == 0:
        raise RuntimeError(f"輸出的 PDF 是空的：{pdf}")
    return pdf


def _render(browser: Any, page_html: Path, pdf: Path) -> None:
    from playwright.sync_api import Error as PlaywrightError

    ctx = browser.new_context(viewport={"width": 1180, "height": 1000}, color_scheme="light")
    try:
        pg = ctx.new_page()
        problems: list[str] = []
        pg.on("pageerror", lambda e: problems.append(f"JS 例外：{e}"))
        pg.on("console", lambda m: problems.append(m.text) if m.type == "error" and _MISSING.match(m.text) else None)
        pg.goto(page_html.as_uri())
        pg.wait_for_function("() => window.walkthrough !== undefined")
        try:  # 字型載入失敗（離線）也會結束等待；等不到就用備援字型繼續
            pg.wait_for_function("() => document.fonts.status === 'loaded'", timeout=10_000)
        except PlaywrightError:
            pass
        pg.wait_for_timeout(300)  # 讓圖片載入失敗的替代卡片先出現，再做快照
        if not pg.evaluate("typeof walkthrough.setPrint === 'function'"):
            raise RuntimeError("這個頁面的引擎沒有列印版，請把頁面的引擎區塊換成新骨架的版本")
        pg.evaluate("walkthrough.setPrint(true)")
        pg.wait_for_timeout(300)
        if problems:
            raise RuntimeError("頁面有缺值或例外，不輸出 PDF：" + "；".join(problems))
        pg.emulate_media(media="print")
        pg.pdf(path=str(pdf), format="A4", print_background=True, prefer_css_page_size=True)
    finally:
        ctx.close()


def main(argv: list[str]) -> int:
    if len(argv) != 3:
        print("用法：python print_pdf.py <互動頁.html> <輸出.pdf>", file=sys.stderr)
        return 2
    try:
        from playwright.sync_api import Error as PlaywrightError
    except ImportError:
        print(
            "停止輸出：這個環境沒有 Playwright，請改用瀏覽器直接開啟互動頁、按「列印版」另存 PDF（方法檔 5.4）",
            file=sys.stderr,
        )
        return 1

    try:
        pdf = print_pdf(Path(argv[1]), Path(argv[2]))
    except (ValueError, RuntimeError, FileNotFoundError, PlaywrightError) as exc:
        reason = str(exc).strip().splitlines()[0] if str(exc).strip() else type(exc).__name__
        print(f"停止輸出：{reason}", file=sys.stderr)
        return 1
    print(f"pdf={pdf} bytes={pdf.stat().st_size}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
