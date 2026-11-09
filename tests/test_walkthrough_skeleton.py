"""互動頁骨架（product-technology-walkthrough/assets/walkthrough-skeleton.html）的瀏覽器測試。

環境變數 `WALKTHROUGH_PAGE` 可換成其他互動頁（例如正式成品）：通用檢查照跑，
依賴骨架示範內容的測試 skip。
"""

from __future__ import annotations

import importlib.util
import os
import subprocess
import sys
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


@demo_only
def test_missing_photo_shows_caption_card(page):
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


def test_print_snapshot_shows_missing_photo_fallback(tmp_path):
    """圖片載入失敗後才出現的替代卡片，列印版要重做快照後帶進去。"""
    with launch("chromium") as browser:
        pg = open_page(browser, PAGE, tmp_path, viewport=(1180, 900))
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
    assert not (src / "_printwork").exists()


def test_print_pdf_stops_on_missing_value(tmp_path):
    mod = _load_print_pdf()
    variant = _variant(tmp_path, [("{ n: 2, act: 1, title: '用連線把兩個連接點接起來', ", "{ n: 2, act: 1, ")])
    out = tmp_path / "out.pdf"
    with launch("chromium") as browser, pytest.raises(RuntimeError, match="缺值"):
        mod.print_pdf(variant, out, browser=browser)
    assert not out.exists() and not (variant.parent / "_printwork").exists()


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
    assert not out.exists() and not (old.parent / "_printwork").exists()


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
