"""互動頁骨架（product-technology-walkthrough/assets/walkthrough-skeleton.html）的瀏覽器測試。

環境變數 `WALKTHROUGH_PAGE` 可換成其他互動頁（例如正式成品）：通用檢查照跑，
依賴骨架示範內容的測試 skip。
"""

from __future__ import annotations

import importlib.util
import json
import os
import re
import subprocess
import sys
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from browser_helpers import all_beats, launch, open_page

ROOT = Path(__file__).resolve().parents[1]
PTW = ROOT / "plugins" / "research-report-kit" / "skills" / "product-technology-walkthrough"
SKELETON = PTW / "assets" / "walkthrough-skeleton.html"
PAGE = Path(os.environ["WALKTHROUGH_PAGE"]) if os.environ.get("WALKTHROUGH_PAGE") else SKELETON

# 骨架示範內容的步號
DEMO_PLAIN_STEP = 1  # 兩拍、交會到第 3 步、第 2 拍有一張不存在的圖、沒有 data-net 元件
DEMO_NET_STEP = 2  # 連接點—連線—連接點，網路 n1
DEMO_CROSS_TARGET = 3
DEMO_MISSING_PHOTO = "img/demo-missing.png"
DEMO_PHOTO_URL = "https://example.com/demo-photo-source"
DEMO_PHOTO_CAPTION = "示範圖片：這張圖不存在"

demo_only = pytest.mark.skipif(
    PAGE != SKELETON, reason="WALKTHROUGH_PAGE 已覆寫，依賴骨架示範內容的測試不適用"
)


@pytest.fixture(scope="module")
def page(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Any]:
    with launch("chromium") as browser:
        yield open_page(browser, PAGE, tmp_path_factory.mktemp("walkthrough"))


@demo_only
def test_skeleton_not_gitignored():
    r = subprocess.run(["git", "check-ignore", "--no-index", "-q", str(SKELETON)], cwd=ROOT, check=False)
    assert r.returncode == 1  # 1 = 未忽略；不加 --no-index 時已追蹤檔一律回 1


def test_every_beat_has_text_and_no_undefined(page):
    beats = all_beats(page)
    assert beats
    for n, b in beats:
        page.evaluate("([n,b]) => walkthrough.go(n,b)", [n, b])
        for sel in ("#title", "#plain", "#now"):
            assert page.text_content(sel).strip(), (n, b, sel)
        shown = page.evaluate("document.querySelector('.wrap').textContent")
        assert "undefined" not in shown and "NaN" not in shown, (n, b)
    page.evaluate("walkthrough.setPrint(true)")
    try:
        printed = page.text_content("#printView")
        assert printed.strip() and "undefined" not in printed and "NaN" not in printed
    finally:
        page.evaluate("walkthrough.setPrint(false)")


@demo_only
def test_demo_text_keeps_unicode_minus(page):
    texts = []
    for n, b in all_beats(page):
        page.evaluate("([n,b]) => walkthrough.go(n,b)", [n, b])
        texts.append(page.evaluate("document.querySelector('.wrap').textContent"))
    assert any("−5%" in t for t in texts)


@demo_only
def test_cross_chip_jumps_to_target(page):
    page.evaluate(f"walkthrough.go({DEMO_PLAIN_STEP}, 0)")
    chip = page.locator("#cross .chip")
    assert chip.count() == 1
    assert "交會" in chip.text_content()
    chip.click()
    assert page.evaluate("location.hash") == f"#s{DEMO_CROSS_TARGET}"
    assert page.text_content("#title") == page.evaluate(
        f"walkthrough.steps.find(s => s.n === {DEMO_CROSS_TARGET}).title"
    )


def _missing_photo_variant(tmp_path: Path) -> Path:
    """骨架示範的 photo() 換成不存在的圖：互動頁要改顯示替代卡片。"""
    html = SKELETON.read_text(encoding="utf-8")
    html, count = re.subn(r"photo\([^,]+,\s*'[^']*'", f"photo('{DEMO_MISSING_PHOTO}', '{DEMO_PHOTO_CAPTION}'", html, count=1)
    assert count == 1
    src = tmp_path / "src"
    src.mkdir(parents=True)
    path = src / SKELETON.name
    path.write_text(html, encoding="utf-8")
    return path


@demo_only
def test_demo_photo_loads(page):
    """骨架示範的圖要載得到（內嵌成 data URI），衍生檔案的腳本才不會因圖片載入失敗而停下。"""
    page.evaluate(f"walkthrough.go({DEMO_PLAIN_STEP}, 1)")
    assert page.locator("#svgB image.on").count() == 1
    assert "圖片無法載入" not in page.evaluate(
        "[...document.querySelectorAll('#svgB .el.on')].filter(e => e.style.display !== 'none').map(e => e.textContent).join('')"
    )


@demo_only
def test_missing_photo_shows_caption_card(tmp_path):
    with launch("chromium") as browser:
        page = open_page(browser, _missing_photo_variant(tmp_path), tmp_path / "out")
        page.evaluate(f"walkthrough.go({DEMO_PLAIN_STEP}, 1)")
        page.wait_for_function(f"() => !document.querySelector('svg image[href=\"{DEMO_MISSING_PHOTO}\"]')")
        link = page.locator(f'#svgB a[href="{DEMO_PHOTO_URL}"]')
        assert link.count() == 1
        assert "on" in (link.get_attribute("class") or "").split()
        shown = page.evaluate(
            "[...document.querySelectorAll('#svgB .el.on')].filter(e => e.style.display !== 'none')"
            ".map(e => e.textContent).join('')"
        )
        assert DEMO_PHOTO_CAPTION in shown


@demo_only
def test_dump_scene_returns_annotated_elements(page):
    page.evaluate(f"walkthrough.go({DEMO_NET_STEP}, 0)")
    items = page.evaluate("walkthrough.dumpScene()")
    assert sorted(i["id"] for i in items) == ["demo-v1", "demo-v2", "demo-w1"]
    assert {i["net"] for i in items} == {"n1"}
    assert {i["id"]: i["kind"] for i in items} == {"demo-v1": "via", "demo-w1": "wire", "demo-v2": "via"}
    for i in items:
        assert i["svg"] in ("A", "B")
        assert i["w"] > 0 and i["h"] > 0


@demo_only
def test_dump_scene_empty_on_unannotated_step(page):
    page.evaluate(f"walkthrough.go({DEMO_PLAIN_STEP}, 0)")
    assert page.evaluate("walkthrough.dumpScene()") == []


@pytest.mark.parametrize("engine", ["chromium", "webkit"])
def test_narrow_viewport(engine, tmp_path):  # 375×560；只防一般退化，不是 iOS 證據
    with launch(engine) as browser:
        pg = open_page(browser, PAGE, tmp_path, viewport=(375, 560))
        for n, b in all_beats(pg):
            pg.evaluate("([n,b]) => walkthrough.go(n,b)", [n, b])
            sw, cw = pg.evaluate("[document.documentElement.scrollWidth, document.documentElement.clientWidth]")
            assert sw <= cw, (engine, n, b, sw, cw)
        pg.evaluate("walkthrough.setImmersive(true)")
        for n, b in all_beats(pg):
            pg.evaluate("([n,b]) => walkthrough.go(n,b)", [n, b])
            box = pg.locator("#panels").bounding_box()
            assert box is not None and box["height"] <= 560, (engine, n, b, box)


def _variant(tmp_path: Path, replacements: list[tuple[str, str]]) -> Path:
    """在 tmp_path 產生骨架的修改版，每組替換都必須剛好命中一次。"""
    html = SKELETON.read_text(encoding="utf-8")
    for old, new in replacements:
        assert html.count(old) == 1, old
        html = html.replace(old, new)
    src = tmp_path / "src"
    src.mkdir()
    path = src / SKELETON.name
    path.write_text(html, encoding="utf-8")
    return path


SHOWN_TEXT_AND_LABELS = """() => [document.querySelector('.wrap').textContent,
  ...[...document.querySelectorAll('[aria-label]')].map(e => e.getAttribute('aria-label'))].join(' | ')"""


@demo_only
def test_missing_title_shows_empty_and_logs_error(tmp_path):
    variant = _variant(
        tmp_path,
        [
            ("{ n: 2, act: 1, title: '用連線把兩個連接點接起來', ", "{ n: 2, act: 1, "),  # 刪掉 title
            ("title: '這一步的元件由誰提供'", "title: null"),  # 交會標籤的目標步
        ],
    )
    errors: list[str] = []
    with launch("chromium") as browser:
        pg = open_page(browser, variant, tmp_path / "out", console_errors=errors)
        for n, b in all_beats(pg):
            pg.evaluate("([n,b]) => walkthrough.go(n,b)", [n, b])
            if n in (2, 3):
                assert pg.text_content("#title") == "", (n, b)
            shown = pg.evaluate(SHOWN_TEXT_AND_LABELS)
            assert "undefined" not in shown and "null" not in shown, (n, b, shown)
        assert any("步驟 2 的 title 缺值" in e for e in errors), errors
        assert any("步驟 3 的 title 缺值" in e for e in errors), errors


@demo_only
def test_step_total_counts_only_unlabelled_steps(tmp_path):
    variant = _variant(tmp_path, [("{ n: 1, act: 1, title:", "{ n: 1, act: 1, label: '序幕', title:")])
    with launch("chromium") as browser:
        pg = open_page(browser, variant, tmp_path / "out")
        pg.evaluate("walkthrough.go(2, 0)")
        assert pg.text_content("#eyebrow").endswith("步驟 2／2")
        pg.evaluate("walkthrough.go(1, 0)")
        assert pg.text_content("#eyebrow").endswith("序幕")


@demo_only
def test_scale_badge_defaults_to_schematic(page):
    for n in (1, 2, 3):
        page.evaluate("n => walkthrough.go(n, 0)", n)
        badges = page.text_content("#badges")
        assert "示意，非比例" in badges and "依數字比例" not in badges, (n, badges)


@demo_only
def test_scale_true_switches_badge_for_that_step_only(tmp_path):  # STEPS[].scale：這一步的圖依數字比例繪製
    variant = _variant(tmp_path, [("{ n: 2, act: 1, title: '用連線把兩個連接點接起來', ", "{ n: 2, act: 1, scale: true, title: '用連線把兩個連接點接起來', ")])
    with launch("chromium") as browser:
        pg = open_page(browser, variant, tmp_path / "out")
        pg.evaluate("walkthrough.go(2, 0)")
        badges = pg.text_content("#badges")
        assert "依數字比例" in badges and "示意，非比例" not in badges, badges
        pg.evaluate("walkthrough.go(1, 0)")
        assert "示意，非比例" in pg.text_content("#badges")


@demo_only
def test_beat_scale_overrides_step(tmp_path):  # beats[i].scale：寫在拍上時以拍為準
    variant = _variant(
        tmp_path,
        [
            ("{ now: '先有起點與處理。示範數字：成本 −5%（虛構）。', ", "{ scale: true, now: '先有起點與處理。示範數字：成本 −5%（虛構）。', "),
            ("{ n: 2, act: 1, title: '用連線把兩個連接點接起來', ", "{ n: 2, act: 1, scale: true, title: '用連線把兩個連接點接起來', "),
            ("{ now: '兩個連接點各接在連線的一端，三者屬於同一個網路 n1。', ", "{ scale: false, now: '兩個連接點各接在連線的一端，三者屬於同一個網路 n1。', "),
        ],
    )
    with launch("chromium") as browser:
        pg = open_page(browser, variant, tmp_path / "out")
        shown = {}
        for n, b in ((1, 0), (1, 1), (2, 0)):
            pg.evaluate("([n, b]) => walkthrough.go(n, b)", [n, b])
            shown[(n, b)] = pg.text_content("#badges")
        assert "依數字比例" in shown[(1, 0)] and "示意，非比例" not in shown[(1, 0)], shown
        assert "示意，非比例" in shown[(1, 1)] and "依數字比例" not in shown[(1, 1)], shown
        assert "示意，非比例" in shown[(2, 0)] and "依數字比例" not in shown[(2, 0)], shown


SUP_NOTE = "#suppliers > p.muted"


@demo_only
def test_supplier_note_without_caveat(page):
    page.evaluate("walkthrough.go(3, 0)")
    assert page.text_content(SUP_NOTE).endswith("名單依類別列出，沒有逐家證明用在這一步。")


@demo_only
def test_supplier_note_appends_caveat(tmp_path):  # META.supCaveat：研究對象專屬的但書，接在說明句後面
    variant = _variant(tmp_path, [("    subject: '示範主體',\n", "    subject: '示範主體',\n    supCaveat: '也沒有任何一家明確指出供應示範產品',\n")])
    with launch("chromium") as browser:
        pg = open_page(browser, variant, tmp_path / "out")
        pg.evaluate("walkthrough.go(3, 0)")
        assert pg.text_content(SUP_NOTE).endswith("沒有逐家證明用在這一步，也沒有任何一家明確指出供應示範產品。")


@demo_only
def test_missing_source_supplier_and_part_fields_show_empty_and_log_error(tmp_path):
    """SRC 的 label／url、廠商類別名稱、廠商名稱、PARTS 的 name／en／text 缺值：畫面不出現 undefined，console 留錯誤。"""
    variant = _variant(
        tmp_path,
        [
            ("label: '示範：主體的官方文件（虛構）', url: 'https://example.com/annual-report'", "url: 'https://example.com/annual-report'"),
            ("label: '示範：同類技術的教科書說明（虛構）', url: 'https://example.com/textbook'", "label: '示範：同類技術的教科書說明（虛構）'"),
            ("{ name: '示範類別：基礎元件', list: [['示範提供者甲', 'S'],", "{ list: [[null, 'S'],"),
            ("'demo-base': { name: '起點', en: 'Start', text: '示範元件：流程的第一個環節。' }", "'demo-base': {}"),
        ],
    )
    errors: list[str] = []
    with launch("chromium") as browser:
        pg = open_page(browser, variant, tmp_path / "out", console_errors=errors)
        for n, b in all_beats(pg):
            pg.evaluate("([n,b]) => walkthrough.go(n,b)", [n, b])
            shown = pg.evaluate(SHOWN_TEXT_AND_LABELS)
            assert "undefined" not in shown and "null" not in shown, (n, b, shown)
            hrefs = pg.evaluate("[...document.querySelectorAll('#sources a')].map(a => a.getAttribute('href'))")
            assert all(h is None or h.startswith("https://") for h in hrefs), (n, b, hrefs)
        pg.evaluate("walkthrough.go(1, 0)")
        pg.locator('#svgA [data-part="demo-base"].on').first.dispatch_event("click")
        part = pg.text_content("#part")
        assert "undefined" not in part, part
    for what in (
        "來源 demo_ar 的 label",
        "來源 demo_generic 的 url",
        "提供者類別 demo 的 name",
        "提供者類別 demo 第 1 家的名稱",
        "元件 demo-base 的 name",
        "元件 demo-base 的 en",
        "元件 demo-base 的 text",
    ):
        assert any(f"{what} 缺值" in e for e in errors), (what, errors)


# ---- 骨架不帶產業形狀

# 骨架的示範內容會被 LLM 照抄，所以不得帶任何特定產業的名詞；「廠商」只允許出現在說明 supLabel 的註解裡
INDUSTRY_WORDS = ("晶圓", "製程", "通孔", "導線", "薄膜", "基板", "光罩", "電晶體", "剖面", "分層", "良率", "成品")


@demo_only
def test_skeleton_carries_no_industry_shape():
    lines = SKELETON.read_text(encoding="utf-8").splitlines()
    hits = [(i, w) for i, ln in enumerate(lines, 1) for w in INDUSTRY_WORDS if w in ln]
    assert not hits, hits
    stray = [i for i, ln in enumerate(lines, 1) if "廠商" in ln and "supLabel" not in ln]
    assert not stray, stray


# ---- 列印版


def _beat_count(pg: Any) -> int:
    return int(pg.evaluate("walkthrough.steps.reduce((n, s) => n + s.beats.length, 0)"))


def test_print_view_flattens_every_beat(tmp_path):
    errors: list[str] = []
    with launch("chromium") as browser:
        pg = open_page(browser, PAGE, tmp_path, viewport=(1180, 900), console_errors=errors)
        pg.evaluate("walkthrough.go(3, 0)")
        pg.evaluate("walkthrough.setPrint(true)")
        assert pg.locator("#printView").is_visible() and not pg.locator(".wrap").is_visible()
        assert pg.locator(".pv-beat").count() == _beat_count(pg)
        # 每塊兩張 SVG，且都有子元素
        counts = pg.evaluate(
            "[...document.querySelectorAll('.pv-beat')].map(b => [...b.querySelectorAll('svg')].map(s => s.childElementCount))"
        )
        assert all(len(c) == 2 and all(n > 0 for n in c) for c in counts), counts
        # 每一步一次白話說明、來源、提供者區；來源帶類型
        steps = pg.evaluate("walkthrough.steps.map(s => ({ n: s.n, sources: (s.sources || []).length }))")
        for s in steps:
            sec = pg.locator(f'.pv-step[data-step="{s["n"]}"]')
            assert sec.locator(".pv-text").count() == 1
            assert sec.locator("ol.src li").count() == s["sources"]
            assert sec.locator("ol.src li .t").first.text_content().strip()
        # 快照不重複 id，也不干擾互動版的 id
        dup = pg.evaluate(
            "(() => { const ids = [...document.querySelectorAll('[id]')].map(e => e.id); return ids.filter((x, i) => ids.indexOf(x) !== i); })()"
        )
        assert dup == [], dup
        assert pg.evaluate("location.hash") == "#print"
        # 離開：回到原本那一步，go() 正常，列印版清空
        pg.evaluate("walkthrough.setPrint(false)")
        assert pg.locator(".wrap").is_visible() and pg.locator("#printView").is_hidden()
        assert pg.evaluate("document.getElementById('printView').childElementCount") == 0
        assert pg.evaluate("location.hash") == "#s3"
        pg.evaluate("walkthrough.go(2, 0)")
        assert pg.text_content("#title") == pg.evaluate("walkthrough.steps.find(s => s.n === 2).title")
        assert sorted(i["id"] for i in pg.evaluate("walkthrough.dumpScene()")) == ["demo-v1", "demo-v2", "demo-w1"]
    assert not [e for e in errors if "缺值" in e], errors


def test_print_view_buttons_and_hash_entry(tmp_path):
    errors: list[str] = []
    with launch("chromium") as browser:
        pg = open_page(browser, PAGE, tmp_path, viewport=(1180, 900), console_errors=errors)
        pg.click("#printBtn")
        assert pg.evaluate("document.body.classList.contains('printing')")
        pg.click("#printBack")
        assert not pg.evaluate("document.body.classList.contains('printing')")
        # #print 載入即進列印版
        base = pg.url.split("#")[0]
        pg.goto(base + "#print")
        pg.reload()
        pg.wait_for_function("() => window.walkthrough !== undefined")
        assert pg.evaluate("document.body.classList.contains('printing')")
        assert pg.locator(".pv-beat").count() == _beat_count(pg)
        pg.click("#printBack")
        pg.evaluate("walkthrough.go(2, 0)")
        assert pg.text_content("#title") == pg.evaluate("walkthrough.steps.find(s => s.n === 2).title")
    assert not [e for e in errors if "缺值" in e], errors


def test_print_media_breaks_pages_per_step_and_keeps_beats_whole(tmp_path):
    with launch("chromium") as browser:
        pg = open_page(browser, PAGE, tmp_path, viewport=(1180, 900))
        pg.evaluate("walkthrough.setPrint(true)")
        pg.emulate_media(media="print")
        style = pg.evaluate(
            """() => {
              const c = s => getComputedStyle(document.querySelector(s));
              const steps = document.querySelectorAll('.pv-step');
              return { second: getComputedStyle(steps[1]).breakBefore, first: getComputedStyle(steps[0]).breakBefore,
                       beat: c('.pv-beat').breakInside, bar: c('.pv-bar').display };
            }"""
        )
        assert style["second"] == "page" and style["first"] != "page", style
        assert style["beat"] == "avoid" and style["bar"] == "none", style


@demo_only
def test_print_snapshot_shows_missing_photo_fallback(tmp_path):
    """圖片載入失敗後才出現的替代卡片，列印版要重做快照後帶進去。"""
    with launch("chromium") as browser:
        pg = open_page(browser, _missing_photo_variant(tmp_path), tmp_path / "out", viewport=(1180, 900))
        pg.wait_for_function(f"() => !document.querySelector('svg image[href=\"{DEMO_MISSING_PHOTO}\"]')")
        pg.evaluate("walkthrough.setPrint(true)")
        beat = pg.locator(f'.pv-beat[data-step="{DEMO_PLAIN_STEP}"][data-beat="2"]')
        assert "圖片無法載入" in beat.text_content()
        assert beat.locator(f'a[href="{DEMO_PHOTO_URL}"]').count() == 1


def test_print_hint_says_open_file_directly(tmp_path):
    with launch("chromium") as browser:
        pg = open_page(browser, PAGE, tmp_path, viewport=(1180, 900))
        pg.evaluate("walkthrough.setPrint(true)")
        hint = pg.text_content(".pv-bar p")
    assert "請用瀏覽器直接開啟這個檔案（不要在對話的預覽視窗裡）再按「列印」" in hint


# ---- 來源是使用者提供的檔案（user-file:）

AR_SRC = "demo_ar: { t: 'official', label: '示範：主體的官方文件（虛構）', url: 'https://example.com/annual-report' }"


def _user_file_variant(tmp_path: Path, url: str) -> Path:
    return _variant(tmp_path, [(AR_SRC, f"demo_ar: {{ t: 'official', label: '示範：主體的官方文件（虛構）', url: '{url}' }}")])


@demo_only
def test_user_file_source_has_no_link_and_shows_file_name(tmp_path):
    variant = _user_file_variant(tmp_path, "user-file:annual-report.pdf")
    errors: list[str] = []
    with launch("chromium") as browser:
        pg = open_page(browser, variant, tmp_path / "out", console_errors=errors)
        pg.evaluate("walkthrough.go(1, 0)")
        li = pg.locator('#sources li[data-src="demo_ar"]')
        assert li.locator("a").count() == 0
        assert li.get_attribute("data-file") == "annual-report.pdf"
        assert li.text_content().endswith("示範：主體的官方文件（虛構）（使用者提供的檔案：annual-report.pdf）")
        pg.evaluate("walkthrough.setPrint(true)")
        pv = pg.locator('#printView li[data-src="demo_ar"]').first
        assert pv.locator("a").count() == 0
        assert "（使用者提供的檔案：annual-report.pdf）" in pv.text_content()
    assert not [e for e in errors if "缺值" in e], errors


@demo_only
@pytest.mark.parametrize("url", ["user-file:", "user-file:   "])
def test_user_file_source_with_empty_name_is_missing_value(tmp_path, url):
    variant = _user_file_variant(tmp_path, url)
    errors: list[str] = []
    with launch("chromium") as browser:
        pg = open_page(browser, variant, tmp_path / "out", console_errors=errors)
        pg.evaluate("walkthrough.go(1, 0)")
        li = pg.locator('#sources li[data-src="demo_ar"]')
        assert li.locator("a").count() == 0 and li.get_attribute("data-file") is None
        assert "使用者提供的檔案" not in li.text_content()
    assert any("來源 demo_ar 的 url" in e and "缺值" in e for e in errors), errors


# ---- supLabel


@demo_only
def test_sup_label_changes_page_wording(tmp_path):
    variant = _variant(tmp_path, [("    subject: '示範主體',\n", "    subject: '示範主體',\n    supLabel: '廠商',\n")])
    with launch("chromium") as browser:
        pg = open_page(browser, variant, tmp_path / "out")
        assert pg.text_content("#supTitle") == "這一步相關的廠商"
        pg.evaluate("walkthrough.go(3, 0)")
        assert "該類主要廠商。" in pg.text_content(SUP_NOTE)
        pg.evaluate("walkthrough.setPrint(true)")
        assert "這一步相關的廠商" in pg.text_content("#printView")


@demo_only
def test_sup_label_defaults_to_provider(page):
    assert page.text_content("#supTitle") == "這一步相關的提供者"
    page.evaluate("walkthrough.go(3, 0)")
    assert "該類主要提供者。" in page.text_content(SUP_NOTE)


# ---- print_pdf.py

PRINT_PDF = PTW / "scripts" / "print_pdf.py"


def _load_print_pdf() -> Any:
    spec = importlib.util.spec_from_file_location("print_pdf", PRINT_PDF)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["print_pdf"] = module
    old = sys.dont_write_bytecode
    sys.dont_write_bytecode = True
    try:
        spec.loader.exec_module(module)
    finally:
        sys.dont_write_bytecode = old
    return module


def test_print_pdf_produces_pdf_for_skeleton(tmp_path):
    mod = _load_print_pdf()
    src = tmp_path / "src"
    src.mkdir()
    page = src / "walkthrough.html"
    page.write_text(SKELETON.read_text(encoding="utf-8"), encoding="utf-8")
    with launch("chromium") as browser:
        pdf = mod.print_pdf(page, tmp_path / "out" / "w.pdf", browser=browser)
    data = pdf.read_bytes()
    assert data.startswith(b"%PDF") and len(data) > 5_000
    assert not list(src.glob("_print_*.html"))


def test_print_pdf_stops_on_missing_value(tmp_path):
    mod = _load_print_pdf()
    variant = _variant(tmp_path, [("{ n: 2, act: 1, title: '用連線把兩個連接點接起來', ", "{ n: 2, act: 1, ")])
    out = tmp_path / "out.pdf"
    with launch("chromium") as browser, pytest.raises(RuntimeError, match="缺值"):
        mod.print_pdf(variant, out, browser=browser)
    assert not out.exists() and not list(variant.parent.glob("_print_*.html"))


def test_print_pdf_cli(tmp_path):
    with launch("chromium"):
        pass  # 缺瀏覽器時 skip／fail 的決定與其他測試一致
    page = tmp_path / "walkthrough.html"
    page.write_text(SKELETON.read_text(encoding="utf-8"), encoding="utf-8")
    cmd = [sys.executable, "-B", "-X", "utf8", str(PRINT_PDF)]
    r = subprocess.run([*cmd, str(page), str(tmp_path / "cli.pdf")], capture_output=True, text=True, encoding="utf-8", check=False)
    assert r.returncode == 0, r.stderr
    assert (tmp_path / "cli.pdf").stat().st_size > 0
    r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", check=False)
    assert r.returncode == 2 and "用法" in r.stderr


OLD_ENGINE_ERROR = "這個頁面的引擎沒有列印版，請把頁面的引擎區塊換成新骨架的版本"


def _without_set_print(tmp_path: Path) -> Path:
    return _variant(tmp_path, [("    setPrint,\n", "")])


def test_print_pdf_old_engine_raises_clear_error(tmp_path):
    mod = _load_print_pdf()
    old = _without_set_print(tmp_path)
    out = tmp_path / "old.pdf"
    with launch("chromium") as browser, pytest.raises(RuntimeError, match=OLD_ENGINE_ERROR):
        mod.print_pdf(old, out, browser=browser)
    assert not out.exists() and not list(old.parent.glob("_print_*.html"))


def test_print_pdf_cli_old_engine_exits_1_without_traceback(tmp_path):
    with launch("chromium"):
        pass
    old = _without_set_print(tmp_path)
    r = subprocess.run(
        [sys.executable, "-B", "-X", "utf8", str(PRINT_PDF), str(old), str(tmp_path / "old.pdf")],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    assert r.returncode == 1 and OLD_ENGINE_ERROR in r.stderr and "Traceback" not in r.stderr, r.stderr


def test_print_pdf_main_catches_playwright_error(tmp_path, monkeypatch, capsys):
    from playwright.sync_api import Error as PlaywrightError

    mod = _load_print_pdf()

    def boom(*_a, **_k):
        raise PlaywrightError("browserType.launch: Executable doesn't exist\nlong log line")

    monkeypatch.setattr(mod, "print_pdf", boom)
    assert mod.main(["print_pdf.py", str(tmp_path / "x.html"), str(tmp_path / "x.pdf")]) == 1
    err = capsys.readouterr().err
    assert "Executable doesn't exist" in err and "long log line" not in err and "Traceback" not in err


def test_print_pdf_shell_matches_build_script():
    from browser_helpers import build_walkthrough_md

    mod = _load_print_pdf()
    assert mod.SHELL_HEAD == build_walkthrough_md._SHELL_HEAD
    assert mod.SHELL_TAIL == build_walkthrough_md._SHELL_TAIL


def test_print_pdf_and_build_share_missing_value_rule():
    """兩支腳本對「頁面 console 回報缺值」與「圖片載入失敗」用同一條判定。"""
    from browser_helpers import build_walkthrough_md

    mod = _load_print_pdf()
    assert mod.MISSING.pattern == build_walkthrough_md.MISSING.pattern
    assert mod.IMAGE_HOOK == build_walkthrough_md.IMAGE_HOOK


# ---- 缺值、跳脫與引擎邊界


def _console(browser: Any, path: Path, tmp_path: Path) -> tuple[Any, list[str]]:
    errors: list[str] = []
    return open_page(browser, path, tmp_path / "out", viewport=(1180, 900), console_errors=errors), errors


@demo_only
def test_missing_subject_is_missing_value_everywhere(tmp_path):
    variant = _variant(tmp_path, [("    subject: '示範主體',\n", "")])
    with launch("chromium") as browser:
        pg, errors = _console(browser, variant, tmp_path)
        pg.evaluate("walkthrough.go(3, 0)")
        assert "undefined" not in pg.text_content(".wrap")
        pg.evaluate("walkthrough.setPrint(true)")
        assert "undefined" not in pg.text_content("#printView")
        with pytest.raises(RuntimeError, match="META.subject 缺值"):
            _load_print_pdf().print_pdf(variant, tmp_path / "x.pdf", browser=browser)
    assert any("META.subject 缺值" in e for e in errors), errors
    assert not (tmp_path / "x.pdf").exists()


# 方法檔 5.1 沒有任何欄位寫明可以放 HTML，所以每個資料字串都當純文字
PLAIN = "Vg<Vth 與 <b>粗</b> & R&D &lt;"


@demo_only
def test_data_strings_are_plain_text(tmp_path):
    js = json.dumps(PLAIN, ensure_ascii=False)
    variant = _variant(
        tmp_path,
        [
            ("'示範細節：展開後的補充說明放在這裡，一段一個字串。'", js),
            ("label: '示範：主體成員署名的論文（虛構）'", f"label: {js}"),
            ("['示範提供者甲', 'S']", f"[{js}, 'S']"),
            ("{ name: '示範類別：基礎元件',", f"{{ name: {js},"),
            ("'demo-base': { name: '起點', en: 'Start', text: '示範元件：流程的第一個環節。' }", f"'demo-base': {{ name: {js}, en: {js}, text: {js} }}"),
            ("{ n: 1, name: '第一幕', title: '走過主線',", f"{{ n: 1, name: '第一幕', title: {js},"),
            ("supNote: '示範：這一步不列提供者。',\n      sources: ['demo_paper']", f"supNote: {js},\n      sources: ['demo_paper']"),
            ("    subject: '示範主體',\n", f"    subject: {js},\n    supCaveat: {js},\n"),
        ],
    )
    with launch("chromium") as browser:
        pg, errors = _console(browser, variant, tmp_path)
        pg.evaluate("walkthrough.go(1, 0)")
        assert pg.evaluate("document.querySelectorAll('#detail p')[0].textContent") == PLAIN
        assert PLAIN in pg.text_content(".act-name")
        pg.locator('#svgA [data-part="demo-base"].on').first.dispatch_event("click")
        assert pg.text_content("#part .part-name") == PLAIN and pg.text_content("#part .part-text") == PLAIN
        assert pg.text_content("#legend .chip") == PLAIN
        pg.evaluate("walkthrough.go(2, 0)")
        assert pg.text_content("#sources li a") == PLAIN
        assert pg.text_content("#suppliers") == PLAIN
        pg.evaluate("walkthrough.go(3, 0)")
        assert pg.text_content("#suppliers .supg b") == PLAIN
        assert pg.text_content("#suppliers .sup.S") == "● " + PLAIN
        assert pg.text_content(SUP_NOTE).count(PLAIN) == 2
        pg.evaluate("walkthrough.setPrint(true)")
        printed = pg.evaluate("[...document.querySelectorAll('#printView .pv-text p')].map(p => p.textContent)")
        assert PLAIN in printed, printed
        assert PLAIN in pg.evaluate("[...document.querySelectorAll('#printView ol.src a')].map(a => a.textContent)")
        assert pg.text_content('#printView .pv-step[data-step="3"] .supg b') == PLAIN
    assert not [e for e in errors if "缺值" in e], errors


def _open_raw(browser: Any, path: Path, tmp_path: Path) -> tuple[Any, list[str]]:
    """不等 window.walkthrough：載入時就丟例外的頁面也開得起來。"""
    from browser_helpers import wrap_fragment

    tmp_path.mkdir(parents=True, exist_ok=True)
    target = tmp_path / "raw.html"
    target.write_text(wrap_fragment(path.read_text(encoding="utf-8")), encoding="utf-8")
    pg = browser.new_page()
    errors: list[str] = []
    pg.on("pageerror", lambda e: errors.append(str(e)))
    pg.goto(target.as_uri())
    return pg, errors


STEPS_OPEN = "  const STEPS = [\n"


def test_empty_steps_throws_clear_error(tmp_path):
    variant = _variant(tmp_path, [(STEPS_OPEN, "  const STEPS = [];\n  const UNUSED = [\n")])
    with launch("chromium") as browser:
        pg, errors = _open_raw(browser, variant, tmp_path / "out")
        assert pg.evaluate("typeof window.walkthrough") == "undefined"
    assert any("STEPS 缺值" in e for e in errors), errors


ELEVEN_BEATS = ", ".join(f"{{ now: '第 {i} 拍。', a: 'a', b: 'b' }}" for i in range(1, 12))
STEP2_BEAT = "        { now: '兩個連接點各接在連線的一端，三者屬於同一個網路 n1。', a: '連接點、連線、連接點（示意）。', b: '標了網路的元件可以交給連接檢查工具。' },\n"


@demo_only
def test_more_than_nine_beats_is_missing_value(tmp_path):
    variant = _variant(tmp_path, [(STEP2_BEAT, f"        {ELEVEN_BEATS},\n")])
    with launch("chromium") as browser:
        pg, errors = _console(browser, variant, tmp_path)
        assert pg.evaluate("walkthrough.steps.find(s => s.n === 2).beats.length") == 9
        for b in range(9):
            pg.evaluate("b => walkthrough.go(2, b)", b)
            early = pg.evaluate("[...document.querySelectorAll('svg .el.on')].filter(e => e.dataset.on.startsWith('3.')).length")
            assert early == 0, b
    assert any("最多 9 拍" in e and "缺值" in e for e in errors), errors


@demo_only
def test_scene_key_with_beat_above_nine_is_missing_value(tmp_path):
    variant = _variant(tmp_path, [("T(A, 200, 40, '流程（示意）', '1.1', '2.1',", "T(A, 200, 40, '流程（示意）', '1.10', '2.1',")])
    with launch("chromium") as browser:
        _, errors = _console(browser, variant, tmp_path)
    assert any("1.10" in e and "缺值" in e for e in errors), errors


@demo_only
def test_hash_change_in_print_view_goes_to_that_step(tmp_path):
    with launch("chromium") as browser:
        pg, _ = _console(browser, SKELETON, tmp_path)
        pg.evaluate("walkthrough.go(1, 0)")
        pg.evaluate("walkthrough.setPrint(true)")
        pg.evaluate("location.hash = '#s2'")
        pg.wait_for_function("() => !document.body.classList.contains('printing')")
        pg.wait_for_function("() => location.hash === '#s2'")
        assert pg.text_content("#title") == pg.evaluate("walkthrough.steps.find(s => s.n === 2).title")


@demo_only
def test_empty_detail_hides_details(tmp_path):
    variant = _variant(tmp_path, [("      sources: ['demo_paper'] },", "      detail: [],\n      sources: ['demo_paper'] },")])
    with launch("chromium") as browser:
        pg, _ = _console(browser, variant, tmp_path)
        pg.evaluate("walkthrough.go(2, 0)")
        assert pg.locator("#detailWrap").is_hidden()


NET_LABEL = "    T(A, 200, 128, '連線', '2.1', '3.1', 'lbl-s', 'middle');\n"
NESTED_NET = (
    "    { const g = el(A, null, 'g', {}, '2.1', '3.1'); const r = document.createElementNS(NS, 'rect');\n"
    "      r.setAttribute('id', 'nested-w'); r.setAttribute('data-net', 'n9'); r.setAttribute('data-kind', 'wire');\n"
    "      r.setAttribute('x', 10); r.setAttribute('y', 20); r.setAttribute('width', 60); r.setAttribute('height', 6); g.appendChild(r); }\n"
)


@demo_only
def test_nested_data_net_is_reported_when_skipped(tmp_path):
    variant = _variant(tmp_path, [(NET_LABEL, NET_LABEL + NESTED_NET)])
    with launch("chromium") as browser:
        pg, errors = _console(browser, variant, tmp_path)
        pg.evaluate("walkthrough.go(2, 0)")
        ids = sorted(i["id"] for i in pg.evaluate("walkthrough.dumpScene()"))
    assert ids == ["demo-v1", "demo-v2", "demo-w1"]
    assert any(e.startswith("walkthrough：data-net 只支援") and "nested-w" in e for e in errors), errors


# ---- print_pdf：PDF 內文、圖片、主控台編碼、錯誤路徑


def _pdf_text(pdf: Path) -> str:
    from pypdf import PdfReader

    return "".join("".join((p.extract_text() or "").split()) for p in PdfReader(str(pdf)).pages)


def test_print_pdf_text_has_every_beat_and_no_undefined(tmp_path):
    mod = _load_print_pdf()
    src = tmp_path / "src"
    src.mkdir()
    page = src / "walkthrough.html"
    page.write_text(SKELETON.read_text(encoding="utf-8"), encoding="utf-8")
    with launch("chromium") as browser:
        pdf = mod.print_pdf(page, tmp_path / "out" / "w.pdf", browser=browser)
        pg = open_page(browser, page, tmp_path / "probe")
        steps = pg.evaluate("walkthrough.steps.map(s => ({ title: s.title, nows: s.beats.map(b => b.now) }))")
    text = _pdf_text(pdf)
    assert "undefined" not in text and "NaN" not in text
    for s in steps:
        assert "".join(s["title"].split()) in text, s["title"]
        for now in s["nows"]:
            assert "".join(now.split()) in text, now
    assert sorted(p.name for p in src.iterdir()) == ["walkthrough.html"]


def _with_photo(tmp_path: Path, src: str) -> Path:
    card = "    card('3.1', null, ['元件由誰提供？',"
    return _variant(tmp_path, [(card, f"    photo('{src}', '測試圖片', '3.1', null, 'https://example.com/photo');\n" + card)])


def test_print_pdf_loads_relative_image_outside_img_dir(tmp_path):
    page = _with_photo(tmp_path, "fig.svg")
    (page.parent / "fig.svg").write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" width="40" height="30"><rect width="40" height="30" fill="#3f9a85"/></svg>',
        encoding="utf-8",
    )
    with launch("chromium") as browser:
        pdf = _load_print_pdf().print_pdf(page, tmp_path / "x.pdf", browser=browser)
    assert "圖片無法載入" not in _pdf_text(pdf)
    assert sorted(p.name for p in page.parent.iterdir()) == ["fig.svg", SKELETON.name]


def test_print_pdf_stops_on_missing_image(tmp_path):
    page = _with_photo(tmp_path, "img/nope.png")
    with launch("chromium") as browser, pytest.raises(RuntimeError, match=re.escape("img/nope.png")) as info:
        _load_print_pdf().print_pdf(page, tmp_path / "x.pdf", browser=browser)
    assert "確認要用替代卡片交付時，加 --allow-missing-images" in str(info.value)
    assert not (tmp_path / "x.pdf").exists()
    assert sorted(p.name for p in page.parent.iterdir()) == [SKELETON.name]


def test_print_pdf_allow_missing_images_uses_fallback_card(tmp_path, capsys):
    page = _with_photo(tmp_path, "img/nope.png")
    with launch("chromium") as browser:
        pdf = _load_print_pdf().print_pdf(page, tmp_path / "x.pdf", browser=browser, allow_missing_images=True)
    assert "替代卡片：步驟 3 第 1 拍的圖「測試圖片」（來源：img/nope.png）載入失敗" in capsys.readouterr().err
    text = _pdf_text(pdf)
    assert "圖片無法載入" in text and "測試圖片" in text
    assert sorted(p.name for p in page.parent.iterdir()) == [SKELETON.name]


def test_print_pdf_allow_missing_images_still_stops_on_missing_value(tmp_path):
    card = "    card('3.1', null, ['元件由誰提供？',"
    variant = _variant(
        tmp_path,
        [
            (card, "    photo('img/nope.png', '測試圖片', '3.1', null, 'https://example.com/photo');\n" + card),
            ("{ n: 2, act: 1, title: '用連線把兩個連接點接起來', ", "{ n: 2, act: 1, "),
        ],
    )
    with launch("chromium") as browser, pytest.raises(RuntimeError, match="步驟 2 的 title 缺值"):
        _load_print_pdf().print_pdf(variant, tmp_path / "x.pdf", browser=browser, allow_missing_images=True)
    assert not (tmp_path / "x.pdf").exists()


GOOD_PNG = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=="


def test_print_pdf_names_every_failed_image(tmp_path, capsys):
    """兩張前 40 字相同的壞 data URI、缺檔、壞檔：預設停止時與帶旗標時，四張都各自列出。"""
    card = "    card('3.1', null, ['元件由誰提供？',"
    broken1, broken2 = "data:image/png;base64," + GOOD_PNG[:40], "data:image/png;base64," + GOOD_PNG[:44] + "AAAA"
    photos = (
        f"    photo('{broken1}', '甲圖', '1.1', '1.2', 'https://example.com/a');\n"
        f"    photo('{broken2}', '乙圖', '1.2', '2.1', 'https://example.com/b');\n"
        "    photo('img/nope.png', '缺檔', '3.1', null, 'https://example.com/c');\n"
        "    photo('img/corrupt.png', '壞檔', '3.1', null, 'https://example.com/d');\n"
    )
    page = _variant(tmp_path, [(card, photos + card)])
    (page.parent / "img").mkdir()
    (page.parent / "img" / "corrupt.png").write_bytes(b"not a png")
    reports = (
        "步驟 1 第 1 拍的圖「甲圖」（來源：data:image/png，62 字元）",
        "步驟 1 第 2 拍的圖「乙圖」（來源：data:image/png，70 字元）",
        "步驟 3 第 1 拍的圖「缺檔」（來源：img/nope.png）",
        "步驟 3 第 1 拍的圖「壞檔」（來源：img/corrupt.png）",
    )
    mod = _load_print_pdf()
    with launch("chromium") as browser:
        with pytest.raises(RuntimeError) as info:
            mod.print_pdf(page, tmp_path / "x.pdf", browser=browser)
        pdf = mod.print_pdf(page, tmp_path / "y.pdf", browser=browser, allow_missing_images=True)
    assert all(r in str(info.value) for r in reports), info.value
    err = capsys.readouterr().err.splitlines()
    assert all(sum(r in line for line in err) == 1 for r in reports), err
    text = _pdf_text(pdf)
    assert all(c in text for c in ("甲圖", "乙圖", "缺檔", "壞檔"))


def test_print_pdf_hanging_image_counts_as_failed_when_allowed(tmp_path, monkeypatch, capsys):
    import contextlib
    import socket
    import threading

    server = socket.socket()
    server.bind(("127.0.0.1", 0))
    server.listen(50)
    conns: list[Any] = []

    def accept() -> None:  # 接受連線但不回應；伺服器關掉時 accept() 丟 OSError，結束迴圈
        with contextlib.suppress(OSError):
            while True:
                conns.append(server.accept()[0])

    threading.Thread(target=accept, daemon=True).start()
    try:
        page = _with_photo(tmp_path, f"http://127.0.0.1:{server.getsockname()[1]}/slow.png")
        mod = _load_print_pdf()
        monkeypatch.setattr(mod._bw, "IMAGE_TIMEOUT_MS", 2_000)
        with launch("chromium") as browser:
            pdf = mod.print_pdf(page, tmp_path / "x.pdf", browser=browser, allow_missing_images=True)
        err = capsys.readouterr().err
        assert "步驟 3 第 1 拍的圖「測試圖片」" in err and "逾時" in err, err
        assert "圖片無法載入" in _pdf_text(pdf)
    finally:
        server.close()
        for c in conns:
            c.close()


def test_print_pdf_stops_on_js_error_thrown_after_load(tmp_path):
    """載入後才由計時器丟出的 JS 例外：不得交付 PDF。"""
    label = "    T(A, 200, 128, '連線', '2.1', '3.1', 'lbl-s', 'middle');\n"
    variant = _variant(tmp_path, [(label, label + "    setTimeout(() => { throw new Error('boom-late'); }, 300);\n")])
    with launch("chromium") as browser, pytest.raises(RuntimeError, match="boom-late"):
        _load_print_pdf().print_pdf(variant, tmp_path / "x.pdf", browser=browser)
    assert not (tmp_path / "x.pdf").exists()


def test_print_pdf_cleans_its_own_stale_shell_files(tmp_path):
    page = tmp_path / "walkthrough.html"
    page.write_text(SKELETON.read_text(encoding="utf-8"), encoding="utf-8")
    from browser_helpers import build_walkthrough_md

    p = subprocess.Popen([sys.executable, "-c", "pass"])
    p.wait()
    stale, other = tmp_path / f"_print_{p.pid}_x.html", tmp_path / f"_build_{p.pid}_x.html"
    for f, prefix in ((stale, "_print_"), (other, "_build_")):
        f.write_text(build_walkthrough_md.shell_marker(prefix, p.pid) + "\n<p>x</p>", encoding="utf-8")
    unmarked = tmp_path / f"_print_{p.pid}_mine.html"  # 名稱對、沒有標記：使用者的檔案
    user_files = [tmp_path / "_print_20261112_final.pdf", unmarked]
    for f in user_files:
        f.write_text("使用者的檔案", encoding="utf-8")
    with launch("chromium") as browser:
        _load_print_pdf().print_pdf(page, tmp_path / "x.pdf", browser=browser)
    assert not stale.exists() and other.exists()
    assert all(f.read_text(encoding="utf-8") == "使用者的檔案" for f in user_files)


@demo_only
def test_dump_scene_matches_drawn_geometry(tmp_path):
    """dumpScene 回報的框要和畫面上實際畫出的位置一致：被骨架 CSS 蓋掉的 transform 屬性不算（el() 畫的元件
    與群組，`.el.on` 與 reduced motion 都設 transform: none），真的生效的都算（inline style 的 transform、
    巢狀 <svg x y>、不是 el() 畫的 <g transform>、百分比尺寸）。"""
    card = "    card('3.1', null, ['元件由誰提供？',"
    scene = (
        "    el(A, null, 'rect', { id: 'rot90', 'data-net': 'a', 'data-kind': 'wire', transform: 'rotate(90 50 50)', ...R(0, 49, 100, 2) }, '3.1', null);\n"
        "    el(A, null, 'rect', { id: 'rot45', 'data-net': 'b', 'data-kind': 'wire', transform: 'rotate(45 200 50)', ...R(150, 49, 100, 2) }, '3.1', null);\n"
        "    el(A, null, 'rect', { id: 'scale2', 'data-net': 'c', 'data-kind': 'wire', transform: 'scale(2)', ...R(10, 100, 20, 2) }, '3.1', null);\n"
        "    { const g1 = el(A, null, 'g', { transform: 'translate(10,10) scale(2)' }, '3.1', null);\n"
        "      const g2 = el(g1, null, 'g', { transform: 'translate(5,0)' }, '3.1', null);\n"
        "      el(g2, null, 'rect', { id: 'nested', 'data-net': 'd', 'data-kind': 'node', ...R(0, 0, 10, 10) }, '3.1', null); }\n"
        "    el(A, null, 'rect', { id: 'cssT', 'data-net': 'e', 'data-kind': 'node', style: 'transform: translate(100px, 50px)', ...R(0, 200, 10, 10) }, '3.1', null);\n"
        "    { const inner = el(A, null, 'svg', { x: 300, y: 200, width: 50, height: 50 }, '3.1', null);\n"
        "      el(inner, null, 'rect', { id: 'innerSvg', 'data-net': 'f', 'data-kind': 'node', ...R(0, 0, 10, 10) }, '3.1', null); }\n"
        "    { const g0 = document.createElementNS('http://www.w3.org/2000/svg', 'g'); g0.setAttribute('transform', 'translate(0,250) rotate(90 5 5)'); A.appendChild(g0);\n"
        "      el(g0, null, 'rect', { id: 'plainG', 'data-net': 'h', 'data-kind': 'node', ...R(0, 0, 10, 4) }, '3.1', null); }\n"
        "    el(A, null, 'rect', { id: 'pct', 'data-net': 'g', 'data-kind': 'node', x: '10%', y: '50%', width: '5%', height: '5%' }, '3.1', null);\n"
    )
    variant = _variant(tmp_path, [(card, scene + card)])
    from browser_helpers import wrap_fragment

    (tmp_path / "out").mkdir()
    shell = tmp_path / "out" / "page.html"
    shell.write_text(wrap_fragment(variant.read_text(encoding="utf-8")), encoding="utf-8")
    drawn_js = """() => { const svg = document.getElementById('svgA'), inv = svg.getScreenCTM().inverse();
      return Object.fromEntries([...svg.querySelectorAll('[data-net]')].map(e => { const r = e.getBoundingClientRect();
        const a = new DOMPoint(r.left, r.top).matrixTransform(inv), b = new DOMPoint(r.right, r.bottom).matrixTransform(inv);
        return [e.id, { x: a.x, y: a.y, w: b.x - a.x, h: b.y - a.y }]; })); }"""
    hit_js = """boxes => { const ctm = document.getElementById('svgA').getScreenCTM();
      return boxes.filter(b => b.svg === 'A').map(b => { const p = new DOMPoint(b.x + b.w / 2, b.y + b.h / 2).matrixTransform(ctm);
        const e = document.elementFromPoint(p.x, p.y); return [b.id, e ? e.id : null]; }); }"""
    for motion in ("reduce", "no-preference"):
        with launch("chromium") as browser:
            ctx = browser.new_context(viewport={"width": 1180, "height": 1000}, reduced_motion=motion)
            pg = ctx.new_page()
            pg.goto(shell.as_uri())
            pg.evaluate("walkthrough.go(3, 0)")
            pg.wait_for_timeout(900)  # 等 transition 跑完，比的是畫好之後的位置
            dump = pg.evaluate("walkthrough.dumpScene()")
            drawn = pg.evaluate(drawn_js)
            hits = dict(pg.evaluate(hit_js, dump))
            ctx.close()
        got = {b["id"]: b for b in dump}
        assert set(got) >= {"rot90", "rot45", "scale2", "nested", "cssT", "innerSvg", "plainG", "pct"}, got
        for i, b in got.items():
            assert (b["x"], b["y"], b["w"], b["h"]) == pytest.approx(tuple(drawn[i][k] for k in "xywh"), abs=0.6), (motion, i, b, drawn[i])
        assert (got["rot90"]["x"], got["rot90"]["y"], got["rot90"]["w"], got["rot90"]["h"]) == pytest.approx((0, 49, 100, 2), abs=0.01)
        assert (got["nested"]["x"], got["nested"]["y"]) == pytest.approx((0, 0), abs=0.01)
        assert (got["cssT"]["x"], got["cssT"]["y"]) == pytest.approx((100, 250), abs=0.01)
        assert (got["innerSvg"]["x"], got["innerSvg"]["y"]) == pytest.approx((300, 200), abs=0.01)
        assert (got["plainG"]["x"], got["plainG"]["y"], got["plainG"]["w"], got["plainG"]["h"]) == pytest.approx((6, 250, 4, 10), abs=0.01)
        for i in ("rot90", "scale2", "cssT", "innerSvg", "plainG", "pct"):
            assert hits[i] == i, (motion, i, hits)


def test_print_pdf_cli_allow_missing_images_flag(tmp_path):
    page = _with_photo(tmp_path, "img/nope.png")
    r = _print_cli([str(page), str(tmp_path / "x.pdf"), "--allow-missing-images"], _clean_env())
    err = r.stderr.decode("utf-8")
    assert r.returncode == 0 and "替代卡片：步驟 3 第 1 拍的圖「測試圖片」（來源：img/nope.png）載入失敗" in err, err
    assert (tmp_path / "x.pdf").stat().st_size > 0


def _clean_env(**extra: str) -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if k not in ("PYTHONIOENCODING", "PYTHONUTF8")}
    env.update(extra)
    return env


def _print_cli(args: list[str], env: dict[str, str]) -> subprocess.CompletedProcess[bytes]:
    with launch("chromium"):
        pass
    return subprocess.run([sys.executable, "-B", str(PRINT_PDF), *args], capture_output=True, env=env, check=False)


def test_print_pdf_cli_prints_utf8_without_utf8_mode(tmp_path):
    page = tmp_path / "walkthrough.html"
    page.write_text(SKELETON.read_text(encoding="utf-8"), encoding="utf-8")
    r = _print_cli([str(page), str(tmp_path / "o−1.pdf")], _clean_env())
    assert r.returncode == 0, r.stderr.decode("utf-8")
    assert "o−1.pdf" in r.stdout.decode("utf-8")


def test_print_pdf_cli_reports_load_time_js_error_at_once(tmp_path):
    variant = _variant(tmp_path, [(STEPS_OPEN, "  const STEPS = [];\n  const UNUSED = [\n")])
    start = time.monotonic()
    r = _print_cli([str(variant), str(tmp_path / "x.pdf")], _clean_env())
    err = r.stderr.decode("utf-8")
    assert r.returncode == 1 and "Traceback" not in err and "STEPS" in err, err
    assert time.monotonic() - start < 20


def test_print_pdf_cli_os_errors_are_one_line(tmp_path):
    page = tmp_path / "walkthrough.html"
    page.write_text(SKELETON.read_text(encoding="utf-8"), encoding="utf-8")
    blocker = tmp_path / "afile.txt"
    blocker.write_text("x", encoding="utf-8")
    (tmp_path / "adir.pdf").mkdir()
    for out in (blocker / "o.pdf", tmp_path / "adir.pdf"):
        r = _print_cli([str(page), str(out)], _clean_env())
        err = r.stderr.decode("utf-8")
        assert r.returncode == 1 and "Traceback" not in err, (out, err)
        assert len(err.strip().splitlines()) == 1 and err.startswith("停止輸出："), (out, err)
