"""build_walkthrough_md.py（互動頁 → md）的測試。

純函式測試不需要瀏覽器；`build()` 的測試用 Playwright，頁面一律先複製到 tmp_path，
不在 plugin 目錄底下產生任何檔案。
"""

from __future__ import annotations

import contextlib
import html
import importlib.util
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path
from types import ModuleType

import pytest
import yaml
from browser_helpers import PTW, SCRIPT, SKELETON, build_walkthrough_md, launch

front_matter = build_walkthrough_md.front_matter
split_items = build_walkthrough_md.split_items
badge_class = build_walkthrough_md.badge_class
wrap_fragment = build_walkthrough_md.wrap_fragment
build = build_walkthrough_md.build

LONG = "良率 90%，功耗降 25%，密度增 15%，" + "說明" * 30

META_SAMPLE = {
    "title": "示範產品：從材料到出貨",
    "subtitle": "骨架示範",
    "subject": "示範公司",
    "market": "TW",
    "ticker": "TWSE:0000",
    "type": "產品技術研究",
    "methodology_version": "product-technology-v1",
    "framework": "個人研究筆記（互動頁靜態版）",
    "date": "2026-11-07",
    "version": "v0.1",
    "footer_right": "個人研究筆記 · 非投資建議",
    "disclaimer": "本頁為示範：內容虛構，非投資建議。",
    "kpi": [
        {"label": "示範指標", "value": "−5%", "note": "虛構，示範用"},
        {"label": "含冒號：的標籤", "value": "2026 Q4", "note": 'He said "x"'},
    ],
}


def copy_skeleton(
    tmp_path: Path, empty_plain_step: int | None = None, replacements: tuple[tuple[str, str], ...] = ()
) -> Path:
    """把骨架複製到 tmp_path；empty_plain_step 指定哪一步的 plain 改成空字串。

    replacements 是 (原字串, 新字串)，每組都必須剛好命中一次。
    """
    text = SKELETON.read_text(encoding="utf-8")
    if empty_plain_step is not None:
        pattern = rf"(\{{ n: {empty_plain_step}, act:.*?\n\s+plain: )'[^']*'"
        text, count = re.subn(pattern, r"\1''", text, count=1, flags=re.DOTALL)
        assert count == 1, "找不到要清空的 plain"
    for old, new in replacements:
        assert text.count(old) == 1, old
        text = text.replace(old, new)
    tmp_path.mkdir(parents=True, exist_ok=True)
    target = tmp_path / "walkthrough.html"
    target.write_text(text, encoding="utf-8")
    return target


def test_front_matter_takes_values_from_meta():
    fm = yaml.safe_load(front_matter(META_SAMPLE).strip().strip("-"))
    assert fm["type"] == "產品技術研究" and fm["methodology_version"] == "product-technology-v1"
    assert fm["title"] == META_SAMPLE["title"]
    assert fm["ticker"] == "TWSE:0000"
    assert str(fm["date"]) == "2026-11-07"
    assert fm["kpi"] == META_SAMPLE["kpi"]


def test_front_matter_missing_required_field_raises():
    broken = {k: v for k, v in META_SAMPLE.items() if k != "disclaimer"}
    with pytest.raises(ValueError, match="disclaimer"):
        front_matter(broken)


def test_split_items():
    assert split_items(LONG) == ["良率 90%", "功耗降 25%", "密度增 15%", "說明" * 30]
    assert split_items("短句 1、2、3") == ["短句 1、2、3"]


def test_badge_class_follows_level_mapping():
    assert [badge_class(i) for i in range(1, 6)] == ["l1", "l1", "l2", "l2", "l3"]


def test_badge_class_rejects_unknown_level():
    with pytest.raises(ValueError):
        badge_class(6)


def test_wrap_fragment_is_a_full_document():
    html = wrap_fragment("<p>x</p>")
    assert html.startswith("<!doctype html>") and html.endswith("</body></html>")
    assert "<p>x</p>" in html


def test_no_hardcoded_absolute_path():
    text = SCRIPT.read_text(encoding="utf-8")
    assert "D:/projects" not in text
    assert ".innerText" not in text  # 擷取一律用 textContent


def test_output_is_utf8_with_minus_sign(tmp_path):
    with launch("chromium") as browser:
        md = build(copy_skeleton(tmp_path), tmp_path, "demo.md", browser=browser)
    assert "−5%" in md.read_bytes().decode("utf-8")
    assert not list(tmp_path.glob("_build_*.html"))


def test_output_structure_follows_skeleton(tmp_path):
    with launch("chromium") as browser:
        md = build(copy_skeleton(tmp_path), tmp_path, "demo.md", browser=browser)
    text = md.read_text(encoding="utf-8")
    fm = yaml.safe_load(text.split("---")[1])
    assert fm["methodology_version"] == "product-technology-v1"
    assert "## 閱讀說明" in text
    assert "## 第一幕　走過主線" in text and "## 第二幕　靠什麼撐起來" in text
    assert "主線：跟著最小單位" in text  # actLead[1]
    assert "### 步驟 1／3　流程：從起點經過處理到終點" in text
    # 骨架共 4 拍：s01-1、s01-2、s02-1、s03-1
    for name in ("s01-1", "s01-2", "s02-1", "s03-1"):
        assert f"![](pdf-img/demo/{name}.png)" in text
        assert (tmp_path / "pdf-img" / "demo" / f"{name}.png").stat().st_size > 0
    assert "示範提供者甲" in text and "<span class=\"tag l1\">官方正式文件</span>" in text
    assert "● 有公開資料顯示與示範主體有供貨、合作或採用關係" in text
    assert "示範：這一步不列提供者。" in text
    assert "#### 相關提供者" in text and "| 類別 | 提供者 |" in text
    assert "market:" not in text.split("---")[1] and "ticker:" not in text.split("---")[1]
    # 預設收合的 <details> 內容也要抓得到
    assert "示範細節：展開後的補充說明" in text


def test_empty_required_field_raises(tmp_path):
    broken = copy_skeleton(tmp_path, empty_plain_step=1)
    with launch("chromium") as browser, pytest.raises(ValueError, match="plain 為空"):
        build(broken, tmp_path, "x.md", browser=browser)
    assert not list(tmp_path.glob("_build_*.html"))


def test_failed_rebuild_leaves_existing_output_untouched(tmp_path):
    """重產跑到第 2 步才失敗：原有的 md 與圖片逐位元組不變，暫存區清乾淨。"""
    out = tmp_path / "out"
    (out / "pdf-img" / "demo").mkdir(parents=True)
    old = {
        out / "demo.md": b"OLD MD",
        out / "pdf-img" / "demo" / "s01-1.png": b"OLD PNG",
        out / "pdf-img" / "demo" / "s09-9.png": b"STALE",
    }
    for path, data in old.items():
        path.write_bytes(data)
    broken = copy_skeleton(tmp_path / "src", empty_plain_step=2)
    with launch("chromium") as browser, pytest.raises(ValueError, match="step 2.1: plain 為空"):
        build(broken, out, "demo.md", browser=browser)
    assert {p: p.read_bytes() for p in old} == old
    assert sorted(p.name for p in out.rglob("*") if p.is_file()) == sorted(p.name for p in old)
    assert not list(out.glob("_build_tmp*")) and not list(broken.parent.glob("_build_*.html"))


def test_successful_rebuild_replaces_old_output(tmp_path):
    """重產只替換這份 md 自己的圖片子目錄；pdf-img 底下其他檔案不動。"""
    out = tmp_path / "out"
    (out / "pdf-img" / "demo").mkdir(parents=True)
    (out / "demo.md").write_bytes(b"OLD MD")
    (out / "pdf-img" / "demo" / "s09-9.png").write_bytes(b"STALE")
    (out / "pdf-img" / "s01-1.png").write_bytes(b"OTHER")  # 不屬於 demo.md 的檔案
    with launch("chromium") as browser:
        md = build(copy_skeleton(tmp_path / "src"), out, "demo.md", browser=browser)
    assert md == (out / "demo.md").resolve() and "第一幕" in md.read_text(encoding="utf-8")
    assert sorted(p.name for p in (out / "pdf-img" / "demo").iterdir()) == STEP_IMAGES
    assert (out / "pdf-img" / "s01-1.png").read_bytes() == b"OTHER"
    assert not list(out.glob("_build_tmp*"))


STEP_IMAGES = ["s01-1.png", "s01-2.png", "s02-1.png", "s03-1.png"]


def test_new_version_leaves_old_version_images_untouched(tmp_path):
    """同一個資料夾先產 v1.0 再產 v1.1：v1.0 的 md 與圖片逐位元組不變，v1.1 的圖在自己的子目錄。"""
    out = tmp_path / "out"
    v10, v11 = "demo_v1.0_20261101.md", "demo_v1.1_20261107.md"
    old_dir, new_dir = out / "pdf-img" / "demo_v1.0_20261101", out / "pdf-img" / "demo_v1.1_20261107"
    changed = copy_skeleton(tmp_path / "src11", replacements=(("'成本：−5%'", "'成本：−6%'"),))
    with launch("chromium") as browser:
        build(copy_skeleton(tmp_path / "src10"), out, v10, browser=browser)
        old_md = (out / v10).read_bytes()
        old_imgs = {p.name: p.read_bytes() for p in old_dir.iterdir()}
        build(changed, out, v11, browser=browser)
    assert (out / v10).read_bytes() == old_md
    assert "![](pdf-img/demo_v1.0_20261101/s01-1.png)" in old_md.decode("utf-8")
    assert {p.name: p.read_bytes() for p in old_dir.iterdir()} == old_imgs
    assert sorted(old_imgs) == STEP_IMAGES
    assert sorted(p.name for p in new_dir.iterdir()) == STEP_IMAGES
    assert "![](pdf-img/demo_v1.1_20261107/s01-1.png)" in (out / v11).read_text(encoding="utf-8")
    assert (new_dir / "s01-1.png").read_bytes() != old_imgs["s01-1.png"]  # 確認兩版的圖確實不同


@pytest.mark.parametrize("name", ["sub/demo.md", "demo.txt", "有 空白.md", "demo(1).md", "..md", "...md", ".md"])
def test_md_name_must_be_plain_file_name(tmp_path, name):
    """md 檔名會變成圖片子目錄名與 md 內的圖片路徑，不得含目錄、空白或括號；去掉 .md 後不得是 `.`、`..` 或空字串。"""
    with pytest.raises(ValueError, match="md 檔名"):
        build(tmp_path / "unused.html", tmp_path, name)
    assert not list(tmp_path.glob("_build_tmp*"))


@pytest.mark.parametrize("name", ["..md", "...md"])
def test_dot_stem_leaves_other_versions_untouched(tmp_path, name):
    """`..md` 的 stem 是 `.`，圖片子目錄會折回 pdf-img 本身：要在擷取前擋下，既有版本的圖片與 md 逐位元組不變。"""
    out = tmp_path / "out"
    (out / "pdf-img" / "demo_v1.0").mkdir(parents=True)
    old = {
        out / "demo_v1.0.md": b"OLD MD",
        out / "pdf-img" / "demo_v1.0" / "s01-1.png": b"OLD PNG",
        out / "pdf-img" / "note.txt": b"OTHER",
    }
    for path, data in old.items():
        path.write_bytes(data)
    with pytest.raises(ValueError, match="md 檔名"):
        build(copy_skeleton(tmp_path / "src"), out, name)
    assert {p: p.read_bytes() for p in old} == old
    assert sorted(p.name for p in out.rglob("*") if p.is_file()) == sorted(p.name for p in old)


@pytest.mark.parametrize("target", ["root", "dotdot", "nested", "sibling"])
def test_publish_refuses_target_that_is_not_a_direct_child_of_pdf_img(tmp_path, target):
    """發布前的第二道防線：圖片目標不是 pdf-img 的直接子目錄（或等於 pdf-img 本身）就拒絕，什麼都不搬。"""
    out = tmp_path / "out"
    (out / "pdf-img" / "demo_v1.0").mkdir(parents=True)
    (out / "pdf-img" / "demo_v1.0" / "s01-1.png").write_bytes(b"OLD PNG")
    tmp = out / "_build_tmp"
    (tmp / "pdf-img").mkdir(parents=True)
    (tmp / "x.md").write_text("NEW", encoding="utf-8")
    final_img = {
        "root": out / "pdf-img",
        "dotdot": out / "pdf-img" / "a" / "..",
        "nested": out / "pdf-img" / "a" / "b",
        "sibling": out / "other",
    }[target]
    state = build_walkthrough_md._PublishState()
    with pytest.raises(ValueError, match="pdf-img 的直接子目錄"):
        build_walkthrough_md._publish(tmp / "pdf-img", tmp / "x.md", final_img, out / "x.md", tmp / "backup", state)
    assert (out / "pdf-img" / "demo_v1.0" / "s01-1.png").read_bytes() == b"OLD PNG"
    assert not (out / "x.md").exists() and not (tmp / "backup").exists()


# 來源缺值：骨架第 1 步的 sources 是 ['demo_ar', 'demo_generic']
AR = "demo_ar: { t: 'official', label: '示範：主體的官方文件（虛構）', url: 'https://example.com/annual-report' }"


@pytest.mark.parametrize(
    ("replacement", "message"),
    [
        ((AR, "demo_ar: { t: 'official', url: 'https://example.com/annual-report' }"), "step 1.1: 來源 demo_ar 缺 label"),
        ((AR, "demo_ar: { t: 'official', label: '示範：主體的官方文件（虛構）' }"), "step 1.1: 來源 demo_ar 缺 url"),
        (
            (AR, "demo_ar: { t: 'official', label: '示範：主體的官方文件（虛構）', url: 'annual-report.html' }"),
            "step 1.1: 來源 demo_ar 的 url 不是 http(s)",
        ),
        (("sources: ['demo_ar', 'demo_generic'] }", "sources: ['demo_ar', 'demo_nope'] }"), "step 1.1: 來源 demo_nope 不在 SRC"),
    ],
    ids=["missing-label", "missing-url", "non-http-url", "unknown-key"],
)
def test_source_defect_raises(tmp_path, replacement, message):
    broken = copy_skeleton(tmp_path / "src", replacements=(replacement,))
    with launch("chromium") as browser, pytest.raises(ValueError, match=re.escape(message)):
        build(broken, tmp_path / "out", "x.md", browser=browser)
    assert not (tmp_path / "out" / "x.md").exists()


def test_user_file_source_becomes_plain_text_with_file_name(tmp_path):
    page = copy_skeleton(
        tmp_path / "src", replacements=((AR, AR.replace("https://example.com/annual-report", "user-file:annual-report.pdf")),)
    )
    with launch("chromium") as browser:
        text = build(page, tmp_path / "out", "x.md", browser=browser).read_text(encoding="utf-8")
    assert '- <span class="tag l1">官方正式文件</span> 示範：主體的官方文件（虛構）（使用者提供的檔案：annual-report.pdf）' in text
    assert "[示範：主體的官方文件（虛構）]" not in text


def test_user_file_source_with_empty_name_raises(tmp_path):
    page = copy_skeleton(tmp_path / "src", replacements=((AR, AR.replace("https://example.com/annual-report", "user-file:")),))
    with launch("chromium") as browser, pytest.raises(ValueError, match=re.escape("step 1.1: 來源 demo_ar 缺 url")):
        build(page, tmp_path / "out", "x.md", browser=browser)
    assert not (tmp_path / "out" / "x.md").exists()


def test_missing_research_report_output_gives_one_line_error(tmp_path, monkeypatch, capsys):
    """模組載入不依賴 research-report-output；缺少時 main() 印一行錯誤、exit 非 0，不丟 traceback。"""
    monkeypatch.setattr(build_walkthrough_md, "_FA_CHECK", tmp_path / "nope" / "fa_check.py")
    monkeypatch.setattr(build_walkthrough_md, "_fa_cache", None)
    code = build_walkthrough_md.main(["build_walkthrough_md.py", str(tmp_path / "w.html"), str(tmp_path / "out"), "x.md"])
    err = capsys.readouterr().err
    assert code == 1
    assert err.strip() == "找不到同一個 plugin 內的 research-report-output，無法產 md；PDF 改用 scripts/print_pdf.py"
    assert not (tmp_path / "out").exists()


def test_supplier_caption_kept_verbatim(tmp_path):
    """META.supCaveat 只出現在頁面的提供者區；md 要有那一段說明的完整原文。"""
    caveat = "也沒有任何一家明確指出供應示範產品"
    page = copy_skeleton(
        tmp_path / "src",
        replacements=(("    subject: '示範主體',\n", f"    subject: '示範主體',\n    supCaveat: '{caveat}',\n"),),
    )
    with launch("chromium") as browser:
        text = build(page, tmp_path / "out", "demo.md", browser=browser).read_text(encoding="utf-8")
    full = (
        "● 有公開資料顯示與示範主體有供貨、合作或採用關係（官方名單、雙方公告或媒體報導）"
        f"　○ 該類主要提供者。名單依類別列出，沒有逐家證明用在這一步，{caveat}。"
    )
    assert f"> {full}" in text


def _seed_old_output(out: Path) -> dict[Path, bytes]:
    (out / "pdf-img" / "demo").mkdir(parents=True)
    old = {out / "demo.md": b"OLD MD", out / "pdf-img" / "demo" / "s01-1.png": b"OLD PNG"}
    for path, data in old.items():
        path.write_bytes(data)
    return old


def _fail_md_replace(monkeypatch, exc: BaseException) -> None:
    """讓「新 md 換入正式位置」這一步拋出 exc，其餘 os.replace 照常。"""
    real = os.replace

    def fake(src, dst, *a, **kw):
        if Path(dst).name == "demo.md":
            raise exc
        return real(src, dst, *a, **kw)

    monkeypatch.setattr(build_walkthrough_md.os, "replace", fake)


def test_interrupt_during_publish_restores_old_output(tmp_path, monkeypatch):
    """發布中途 KeyboardInterrupt：舊 md 與舊圖都還原，例外照樣往上拋，暫存區清掉。"""
    out = tmp_path / "out"
    old = _seed_old_output(out)
    _fail_md_replace(monkeypatch, KeyboardInterrupt())
    with launch("chromium") as browser, pytest.raises(KeyboardInterrupt):
        build(copy_skeleton(tmp_path / "src"), out, "demo.md", browser=browser)
    assert {p: p.read_bytes() for p in old} == old
    assert sorted(p.name for p in out.rglob("*") if p.is_file()) == sorted(p.name for p in old)
    assert not list(out.glob("_build_tmp*"))


def test_restore_failure_keeps_backup_and_reports_path(tmp_path, monkeypatch, capsys):
    """發布失敗、還原也失敗：保留暫存區與備份，stderr 印出備份路徑，原例外照樣拋出。"""
    out = tmp_path / "out"
    _seed_old_output(out)
    _fail_md_replace(monkeypatch, OSError("replace 失敗"))
    real_rename = Path.rename

    def fake_rename(self, target):
        if self.name == "pdf-img" and self.parent.name == "backup":  # 還原那一步
            raise OSError("還原失敗")
        return real_rename(self, target)

    monkeypatch.setattr(Path, "rename", fake_rename)
    with launch("chromium") as browser, pytest.raises(OSError, match="replace 失敗"):
        build(copy_skeleton(tmp_path / "src"), out, "demo.md", browser=browser)
    backup = next(out.glob("_build_tmp_*")) / "backup"
    assert (backup / "pdf-img" / "s01-1.png").read_bytes() == b"OLD PNG"
    assert (out / "demo.md").read_bytes() == b"OLD MD"
    assert str(backup) in capsys.readouterr().err


def test_backup_kept_even_when_marker_file_cannot_be_written(tmp_path, monkeypatch):
    """發布失敗、還原失敗、標記檔也寫不進去，三者同時發生：備份仍然保留，原例外照拋。"""
    out = tmp_path / "out"
    _seed_old_output(out)
    _fail_md_replace(monkeypatch, OSError("replace 失敗"))
    real_rename, real_write = Path.rename, Path.write_text

    def fake_rename(self, target):
        if self.name == "pdf-img" and self.parent.name == "backup":
            raise OSError("還原失敗")
        return real_rename(self, target)

    def fake_write(self, *a, **kw):
        if self.name == "RESTORE_FAILED.txt":
            raise OSError("磁碟已滿")
        return real_write(self, *a, **kw)

    monkeypatch.setattr(Path, "rename", fake_rename)
    monkeypatch.setattr(Path, "write_text", fake_write)
    with launch("chromium") as browser, pytest.raises(OSError, match="replace 失敗"):
        build(copy_skeleton(tmp_path / "src"), out, "demo.md", browser=browser)
    assert (next(out.glob("_build_tmp_*")) / "backup" / "pdf-img" / "s01-1.png").read_bytes() == b"OLD PNG"


def _run_cli(args: list[str], cwd: Path) -> subprocess.CompletedProcess[str]:
    """先用共用機制確認 Chromium 可用（缺時 skip，REQUIRE_BROWSER=1 時 fail），再在獨立 process 跑 CLI。"""
    with launch("chromium"):
        pass
    return subprocess.run(
        [sys.executable, "-B", "-X", "utf8", str(SCRIPT), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        cwd=cwd,
        check=False,
    )


def test_cli_runs_without_browser_argument(tmp_path):
    """CLI 自己啟動 Playwright（獨立 process，不受測試共用的 Playwright 影響）。"""
    page = copy_skeleton(tmp_path)
    r = _run_cli([str(page), str(tmp_path), "cli.md"], tmp_path)
    assert r.returncode == 0, r.stderr
    assert "steps=3 beats=4" in r.stdout
    assert (tmp_path / "cli.md").is_file()


def test_cli_accepts_relative_paths(tmp_path):
    copy_skeleton(tmp_path)
    r = _run_cli(["walkthrough.html", ".", "rel.md"], tmp_path)
    assert r.returncode == 0, r.stderr
    assert (tmp_path / "rel.md").is_file() and (tmp_path / "pdf-img" / "rel" / "s01-1.png").is_file()


def test_front_matter_omits_empty_optional_market_and_ticker():
    meta = {**META_SAMPLE, "market": "", "ticker": None}
    text = front_matter(meta)
    fm = yaml.safe_load(text.strip().strip("-"))
    assert "market" not in fm and "ticker" not in fm
    assert fm["title"] == META_SAMPLE["title"]
    absent = {k: v for k, v in META_SAMPLE.items() if k not in ("market", "ticker")}
    assert front_matter(absent) == text


def test_md_without_market_and_ticker_has_neither_in_front_matter(tmp_path):
    with launch("chromium") as browser:
        md = build(copy_skeleton(tmp_path), tmp_path, "demo.md", browser=browser)
    front = md.read_text(encoding="utf-8").split("---")[1]
    assert "market" not in front and "ticker" not in front


def test_md_with_market_and_ticker_keeps_them(tmp_path):
    page = copy_skeleton(
        tmp_path,
        replacements=(("    subject: '示範主體',\n", "    subject: '示範主體',\n    market: 'TW',\n    ticker: 'TWSE:0000',\n"),),
    )
    with launch("chromium") as browser:
        md = build(page, tmp_path / "out", "demo.md", browser=browser)
    fm = yaml.safe_load(md.read_text(encoding="utf-8").split("---")[1])
    assert fm["market"] == "TW" and fm["ticker"] == "TWSE:0000"


def test_sup_label_flows_into_md(tmp_path):
    page = copy_skeleton(
        tmp_path / "src", replacements=(("    subject: '示範主體',\n", "    subject: '示範主體',\n    supLabel: '廠商',\n"),)
    )
    with launch("chromium") as browser:
        text = build(page, tmp_path / "out", "demo.md", browser=browser).read_text(encoding="utf-8")
    assert "#### 相關廠商" in text and "| 類別 | 廠商 |" in text
    assert "該類主要廠商。" in text
    assert "#### 相關提供者" not in text and "| 類別 | 提供者 |" not in text


def test_blank_supplier_name_error_uses_sup_label(tmp_path):
    page = copy_skeleton(
        tmp_path / "src",
        replacements=(
            ("    subject: '示範主體',\n", "    subject: '示範主體',\n    supLabel: '廠商',\n"),
            ("name: '示範類別：基礎元件', list: [['示範提供者甲', 'S']", "name: '示範類別：基礎元件', list: [[null, 'S']"),
        ),
    )
    with launch("chromium") as browser, pytest.raises(ValueError, match="廠商類別 .* 有空白的廠商名稱"):
        build(page, tmp_path / "out", "demo.md", browser=browser)


def test_kpi_card_missing_value_raises():
    """KPI 卡的 label 與 value 必填（方法檔 5.1 `kpi`）：缺了不得靜默少一欄。"""
    meta = {**META_SAMPLE, "kpi": [{"label": "良率", "note": "缺 value"}]}
    with pytest.raises(ValueError, match=re.escape("META.kpi[0].value 缺值")):
        front_matter(meta)
    for empty in (None, ""):
        with pytest.raises(ValueError, match=re.escape("META.kpi[0].label 缺值")):
            front_matter({**META_SAMPLE, "kpi": [{"label": empty, "value": "1%"}]})


@pytest.mark.parametrize("card", [{"label": "庫存變化", "value": 0, "note": "單位：億"}, {"label": 0, "value": "1%"}, {"label": "x", "value": False}])
def test_kpi_falsy_values_are_kept(card):
    """0、False 是有給的值：通過必填檢查就要照樣寫進 front matter；布林值寫成頁面資料（JS）的 false／true。"""
    fm = yaml.safe_load(front_matter({**META_SAMPLE, "kpi": [card]}).strip().strip("-"))
    page_form = {True: "true", False: "false"}
    assert fm["kpi"] == [{k: page_form[v] if isinstance(v, bool) else str(v) for k, v in card.items()}]


@pytest.mark.parametrize("name", ["a&amp;b.md", "a&#38;b.md", "x&lt;y.md"])
def test_md_name_rejects_html_entities(tmp_path, name):
    with pytest.raises(ValueError, match="實體"):
        build(tmp_path / "unused.html", tmp_path, name)


def test_md_name_allows_plain_ampersand():
    build_walkthrough_md.check_md_name("R&D.md")
    build_walkthrough_md.check_md_name("A&B_v1.0.md")


# ---- 圖片失敗的回報：每張指得出第幾步第幾拍、caption 與來源

GOOD_PNG = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=="
BROKEN1 = "data:image/png;base64," + GOOD_PNG[:40]
BROKEN2 = "data:image/png;base64," + GOOD_PNG[:44] + "AAAA"  # 與 BROKEN1 前 40 字相同


def _broken_images_page(tmp_path: Path) -> Path:
    photos = (
        f"    photo('{BROKEN1}', '甲圖', '1.1', '1.2', 'https://example.com/a');\n"
        f"    photo('{BROKEN2}', '乙圖', '1.2', '2.1', 'https://example.com/b');\n"
        "    photo('img/nope.png', '缺檔', '3.1', null, 'https://example.com/c');\n"
        "    photo('img/corrupt.png', '壞檔', '3.1', null, 'https://example.com/d');\n"
    )
    page = copy_skeleton(tmp_path / "src", replacements=((CARD_3, photos + CARD_3),))
    (page.parent / "img").mkdir()
    (page.parent / "img" / "corrupt.png").write_bytes(b"not a png")
    return page


IMAGE_REPORTS = (
    "步驟 1 第 1 拍的圖「甲圖」（來源：data:image/png，62 字元）",
    "步驟 1 第 2 拍的圖「乙圖」（來源：data:image/png，70 字元）",
    "步驟 3 第 1 拍的圖「缺檔」（來源：img/nope.png）",
    "步驟 3 第 1 拍的圖「壞檔」（來源：img/corrupt.png）",
)


def test_every_failed_image_is_named_when_stopping(tmp_path):
    page = _broken_images_page(tmp_path)
    with launch("chromium") as browser, pytest.raises(RuntimeError) as info:
        build(page, tmp_path / "out", "x.md", browser=browser)
    message = str(info.value)
    for report in IMAGE_REPORTS:
        assert report in message, message
    assert "net::ERR_FILE_NOT_FOUND" in message and "--allow-missing-images" in message


def test_every_failed_image_is_listed_when_allowed(tmp_path, capsys):
    page = _broken_images_page(tmp_path)
    with launch("chromium") as browser:
        md = build(page, tmp_path / "out", "x.md", browser=browser, allow_missing_images=True)
    err = capsys.readouterr().err.splitlines()
    for report in IMAGE_REPORTS:
        assert sum(report in line for line in err) == 1, err
    text = md.read_text(encoding="utf-8")
    for caption in ("甲圖", "乙圖", "缺檔", "壞檔"):
        assert f"> 圖片無法載入：{caption}" in text


# ---- 圖片主機接受連線但不回應


@pytest.fixture
def hanging_server():
    server = socket.socket()
    server.bind(("127.0.0.1", 0))
    server.listen(50)
    conns: list[socket.socket] = []

    def accept() -> None:
        with contextlib.suppress(OSError):
            while True:
                conns.append(server.accept()[0])

    threading.Thread(target=accept, daemon=True).start()
    yield f"http://127.0.0.1:{server.getsockname()[1]}"
    server.close()
    for c in conns:
        c.close()


def _slow_page(tmp_path: Path, base_url: str) -> Path:
    photo = f"    photo('{base_url}/slow.png', '慢圖', '3.1', null, 'https://example.com/p');\n"
    return copy_skeleton(tmp_path / "src", replacements=((CARD_3, photo + CARD_3),))


def test_hanging_image_times_out_and_names_it(tmp_path, hanging_server, monkeypatch):
    monkeypatch.setattr(build_walkthrough_md, "IMAGE_TIMEOUT_MS", 2_000)
    page = _slow_page(tmp_path, hanging_server)
    start = time.monotonic()
    with launch("chromium") as browser, pytest.raises(RuntimeError) as info:
        build(page, tmp_path / "out", "x.md", browser=browser)
    assert time.monotonic() - start < 25
    assert "逾時" in str(info.value) and "步驟 3 第 1 拍的圖「慢圖」" in str(info.value), info.value


def test_hanging_image_counts_as_failed_when_allowed(tmp_path, hanging_server, monkeypatch, capsys):
    monkeypatch.setattr(build_walkthrough_md, "IMAGE_TIMEOUT_MS", 2_000)
    page = _slow_page(tmp_path, hanging_server)
    with launch("chromium") as browser:
        md = build(page, tmp_path / "out", "x.md", browser=browser, allow_missing_images=True)
    err = capsys.readouterr().err
    assert "步驟 3 第 1 拍的圖「慢圖」" in err and "逾時" in err, err
    assert "> 圖片無法載入：慢圖" in md.read_text(encoding="utf-8")


# ---- 中間檔與暫存目錄：強制終止後的殘留、同時執行


def _dead_pid() -> int:
    p = subprocess.Popen([sys.executable, "-c", "pass"])
    p.wait()
    return p.pid


def _stale_shell(directory: Path, prefix: str, pid: int, tail: str) -> Path:
    """模擬被強制終止留下的中間檔：檔名與第一行標記都和工具寫出的一樣。"""
    path = directory / f"{prefix}{pid}_{tail}.html"
    path.write_text(build_walkthrough_md.shell_marker(prefix, pid) + "\n<p>x</p>", encoding="utf-8")
    return path


def _stale_tmp(out: Path, pid: int, tail: str) -> Path:
    path = out / f"{build_walkthrough_md.BUILD_TMP_PREFIX}{pid}_{tail}"
    (path / "pdf-img").mkdir(parents=True)
    (path / build_walkthrough_md.TMP_MARKER_NAME).write_text(build_walkthrough_md.tmp_marker(pid), encoding="utf-8")
    return path


# 使用者自己的檔案：名稱剛好像中間檔，但沒有工具的標記，一律不碰
USER_LOOKALIKES = ("_print_20261112_final.pdf", "_build_1_notes.md", "_topology_2026_review.txt", "_build_99999_draft.html")


def test_stale_shell_files_are_cleaned_but_live_ones_kept(tmp_path):
    page = copy_skeleton(tmp_path / "src")
    sleeper = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    try:
        stale = _stale_shell(page.parent, "_build_", _dead_pid(), "x")
        live = _stale_shell(page.parent, "_build_", sleeper.pid, "y")
        other_tool = _stale_shell(page.parent, "_print_", _dead_pid(), "z")  # 別支工具的殘留：不歸 build 清
        out = tmp_path / "out"
        out.mkdir()
        stale_tmp = _stale_tmp(out, _dead_pid(), "q")
        user_files = [page.parent / n for n in USER_LOOKALIKES] + [out / "_build_tmp_2025_backup" / "keep.txt"]
        for f in user_files:
            f.parent.mkdir(exist_ok=True)
            f.write_text("使用者的檔案", encoding="utf-8")
        unmarked_tmp = out / f"_build_tmp_{_dead_pid()}_mine"  # 名稱對、沒有標記檔：不是工具建的
        unmarked_tmp.mkdir()
        with launch("chromium") as browser:
            build(page, out, "x.md", browser=browser)
        assert not stale.exists() and live.exists() and other_tool.exists()
        assert not stale_tmp.exists() and unmarked_tmp.is_dir()
        assert all(f.read_text(encoding="utf-8") == "使用者的檔案" for f in user_files)
    finally:
        sleeper.kill()
        sleeper.wait()


def test_marked_shell_is_still_standards_mode():
    """中間檔第一行是標記註解：放在 doctype 前不得讓頁面進入 quirks mode。"""
    with launch("chromium") as browser:
        pg = browser.new_page()
        pg.set_content(build_walkthrough_md.shell_marker("_build_", 1) + "\n" + wrap_fragment("<p>x</p>"))
        assert pg.evaluate("document.compatMode") == "CSS1Compat"
        pg.close()


def test_link_urls_survive_pandoc_exactly(tmp_path):
    """網址結尾是反斜線、或含 `&amp;` 字樣：md 經 pandoc 後的 href 要和頁面上的 href 相同。"""
    md2pdf = _load_md2pdf()
    urls = {"demo_ar": "https://example.com/a?x=1&amp;y=2", "demo_generic": "https://example.com/p?q=a\\\\"}
    replacements = tuple(
        (f"url: '{old}' }}", f"url: '{new}' }}")
        for old, new in (("https://example.com/annual-report", urls["demo_ar"]), ("https://example.com/textbook", urls["demo_generic"]))
    )
    page = copy_skeleton(tmp_path / "src", replacements=replacements)
    with launch("chromium") as browser:
        probe = browser.new_page()  # about:blank：只借瀏覽器的 URL 解析器，算出頁面上 a.href 會是什麼
        want = probe.evaluate("urls => urls.map(u => { const a = document.createElement('a'); a.href = u; return a.href; })",
                              [urls["demo_ar"], urls["demo_generic"].replace("\\\\", "\\")])
        probe.close()
        md = build(page, tmp_path / "out", "x.md", browser=browser)
    _, body = md2pdf.split_front_matter(md.read_text(encoding="utf-8"))
    out = md2pdf.md_to_html(body)
    hrefs = [html.unescape(h) for h in re.findall(r'href="([^"]*)"', out)]
    for w in want:
        assert w in hrefs, (w, hrefs)
    line = next(x for x in out.splitlines() if "example.com/p?q=" in x)
    assert line.count("<a ") == 1 and "示範：同類技術的教科書說明（虛構）" in line, line


def test_two_versions_build_into_the_same_folder_at_once(tmp_path):
    page = copy_skeleton(tmp_path / "src")
    out = tmp_path / "out"
    with launch("chromium"):
        pass
    procs = [
        subprocess.Popen([sys.executable, "-B", str(SCRIPT), str(page), str(out), name], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        for name in ("v1.md", "v2.md")
    ]
    results = [(p.wait(timeout=300), p.stderr.read().decode("utf-8") if p.stderr else "") for p in procs]
    assert all(code == 0 for code, _ in results), results
    for stem in ("v1", "v2"):
        assert (out / f"{stem}.md").is_file()
        assert sorted(p.name for p in (out / "pdf-img" / stem).iterdir()) == STEP_IMAGES
    assert not list(out.glob("_build_tmp*")) and sorted(p.name for p in page.parent.iterdir()) == ["walkthrough.html"]


# ---- 頁面 console 的缺值：與 print_pdf 判定一致（方法檔 5.1 STEPS 欄位表、5.2）

STEP2_PA = "      pa: ['①', '連接點與連線（示意）'], pb: ['②', '說明'],\n"
STEP2_SOURCES = "      supNote: '示範：這一步不列提供者。',\n      sources: ['demo_paper'] },"
ACT_LEAD_2 = "      2: '支撐層：這一步靠什麼元件、由誰提供。',\n"


@pytest.mark.parametrize(
    ("replacements", "message"),
    [
        (((STEP2_PA, "      pb: ['②', '說明'],\n"),), "步驟 2 的 pa 缺值"),
        (((STEP2_PA, "      pa: ['①', '連接點與連線（示意）'],\n"),), "步驟 2 的 pb 缺值"),
        (((STEP2_SOURCES, "      supNote: '示範：這一步不列提供者。' },"),), "步驟 2 的 sources 缺值"),
        (
            (("{ n: 3, act: 2, title:", "{ n: 3, act: 9, title:"), (ACT_LEAD_2, ACT_LEAD_2 + "      9: '不存在的幕。',\n")),
            "步驟 3 所屬的幕 缺值",
        ),
    ],
    ids=["pa", "pb", "sources", "act"],
)
def test_missing_required_step_field_stops_build(tmp_path, replacements, message):
    page = copy_skeleton(tmp_path / "src", replacements=replacements)
    with launch("chromium") as browser, pytest.raises(ValueError, match=re.escape(message)):
        build(page, tmp_path / "out", "x.md", browser=browser)
    assert not (tmp_path / "out" / "x.md").exists()
    assert sorted(p.name for p in page.parent.iterdir()) == ["walkthrough.html"]  # 中間檔已刪


# ---- md 跳脫：md2pdf 的 pandoc 解析後，文字與頁面顯示的一致

MD2PDF = PTW.parent / "research-report-output" / "scripts" / "md2pdf.py"
# 用空白分隔，避免 F1 拆項把分隔符號拿掉；每一段都是 pandoc 會另作解釋的寫法
TRICKY = (
    "星號 4*4 與 8*8 範圍 2~3倍 5~10nm 底線 _W_ 與 a_b 次方 x^2^ 錢 $5$ 豎線 a|b "
    "角括號 Vg<Vth 與 <b>粗</b> 實體 &lt; 與 R&D 引號 \"q\" 與 's' 破折 a--b 刪節 ... "
    "方括號 [x](y) 反引號 `c` 反斜線 \\ 引用 @key 與 C# 結尾 {#x} #"
)
TRICKY_SUP = "A|B 聯盟 <C> & *D* @x"


def _load_md2pdf() -> ModuleType:
    if shutil.which("pandoc") is None:
        if os.environ.get("REQUIRE_BROWSER") == "1":
            pytest.fail("REQUIRE_BROWSER=1，但沒有 pandoc")
        pytest.skip("沒有 pandoc")
    spec = importlib.util.spec_from_file_location("_ptw_md2pdf", MD2PDF)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    old = sys.dont_write_bytecode
    sys.dont_write_bytecode = True
    try:
        spec.loader.exec_module(module)
    finally:
        sys.dont_write_bytecode = old
    return module


def _html_text(fragment: str) -> str:
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", fragment)).split())


def test_md_text_survives_pandoc_as_shown_on_page(tmp_path):
    md2pdf = _load_md2pdf()
    js = json.dumps(TRICKY, ensure_ascii=False)
    page = copy_skeleton(
        tmp_path / "src",
        replacements=(
            ("plain: '示範步驟：兩個連接點各接在連線的一端。", f"plain: {js} + '示範步驟：兩個連接點各接在連線的一端。"),
            ("'示範細節：展開後的補充說明放在這裡，一段一個字串。'", js),
            ("label: '示範：主體成員署名的論文（虛構）'", f"label: {js}"),
            ("['示範提供者甲', 'S']", f"[{json.dumps(TRICKY_SUP, ensure_ascii=False)}, 'S']"),
            ("{ n: 2, act: 1, title: '用連線把兩個連接點接起來', ", f"{{ n: 2, act: 1, title: {js}, "),
            ("{ now: '兩個連接點各接在連線的一端，三者屬於同一個網路 n1。'", f"{{ now: {js}"),
            ("      supNote: '示範：這一步不列提供者。',\n      sources: ['demo_paper']", f"      supNote: {js},\n      sources: ['demo_paper']"),
            ("{ label: '示範指標一', value: '2026 Q4'", f"{{ label: {js}, value: {js}"),
            (CARD_3, f"    photo('img/nope.png', {js}, '3.1', null, 'https://example.com/photo');\n" + CARD_3),
        ),
    )
    with launch("chromium") as browser:
        md = build(page, tmp_path / "out", "x.md", browser=browser, allow_missing_images=True)
    fm, body = md2pdf.split_front_matter(md.read_text(encoding="utf-8"))
    assert fm["kpi"][0]["label"] == TRICKY and fm["kpi"][0]["value"] == TRICKY
    text = _html_text(md2pdf.md_to_html(body))
    want = " ".join(TRICKY.split())
    # 標題、白話說明、now、細節、supNote、來源 label、替代卡片 caption 各一次
    assert text.count(want) >= 7, text
    table = md2pdf.md_to_html("\n".join(line for line in body.splitlines() if line.startswith("|")))
    cells = [_html_text(c) for c in re.findall(r"<td[^>]*>(.*?)</td>", table, re.DOTALL)]
    assert any(c.startswith("● " + " ".join(TRICKY_SUP.split())) for c in cells), cells


# 每一個都是 pandoc（md2pdf 的 markdown 格式）會另作解釋的寫法，多數放在段首
PAYLOADS = [
    "(1) 括號編號 a. b",
    "(@) 範例清單",
    "a. 字母清單",
    "i. 羅馬開頭",
    "A.  大寫兩空格",
    "1) 右括號編號",
    "1. 編號開頭 結尾 ##",
    "#. 井號點",
    ": 冒號開頭",
    "~ 波浪開頭",
    "- 清單開頭 結尾 #",
    "+ 加號開頭",
    "> 引言開頭",
    "# 標題開頭",
    "| 豎線開頭 |",
    "Rank #",
    "C# 與 F# 結尾 #",
    "@ref 引用開頭 與 名稱@字",
    "--- 三連字號",
    "*** 星號",
    "&nbsp x 與 &amp;amp; 與 &#38;",
    "\\*not\\* 與 a\\",
    "x_v1.2_y 與 2*3*4 與 [^1] 與 ^[註]",
    "Table: 表格標題",
]
URL = "https://example.com/a_(b)_c/d?x=1&y=2#f_g"


def _data_page(path: Path, meta: dict, src: dict, steps: list, sup: dict, step_sup: dict, acts: list, scene: str) -> Path:
    """把骨架的資料區塊換成給定的資料（引擎不動）。"""
    text = SKELETON.read_text(encoding="utf-8")
    start, end = text.index("  const META = {"), text.index("  // ==================== 引擎")
    j = lambda v: json.dumps(v, ensure_ascii=False)
    parts = {"p1": {"name": "元件", "en": "Part", "text": "說明"}}
    block = (
        f"  const META = {j(meta)};\n  const SRC = {j(src)};\n"
        "  const TAG = { official: { name: '官方正式文件', level: 1 } };\n"
        f"  const SUP = {j(sup)};\n  const PARTS = {j(parts)};\n  const PART_ORDER = ['p1'];\n"
        "  const SWATCH = { p1: 'm-base' };\n"
        f"  const ACTS = {j(acts)};\n  const STEPS = {j(steps)};\n  const STEP_SUP = {j(step_sup)};\n"
        "  STEPS.forEach(s => { if (STEP_SUP[s.n]) s.sup = STEP_SUP[s.n]; });\n"
        f"  function buildScene(A, B, {{ el, R, T, C, card, photo }}) {{\n{scene}\n  }}\n"
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text[:start] + block + text[end:], encoding="utf-8")
    return path


def _meta(**over: object) -> dict:
    m = {
        "title": "測試主題", "subtitle": "副標", "subject": "主體", "type": "產品技術研究",
        "methodology_version": "product-technology-v1", "framework": "框架", "date": "2026-11-12",
        "version": "v0.1", "footer_right": "右", "disclaimer": "免責", "readingGuide": ["導言", "條列一"],
        "kpi": [{"label": "指標", "value": "1%", "note": "註"}], "actLead": {"1": "第一幕導語"},
        "kicker": "K", "lede": "L", "notice": "N", "footer": "F。",
    }
    m.update(over)
    return m


def _ws(s: str) -> str:
    """只合併 ASCII 空白；全形空白（標題裡的「　」）照原樣比對。"""
    return re.sub(r"[ \t\r\n]+", " ", s).strip()


def _norm(fragment: str) -> str:
    """HTML 片段 → 顯示的文字：拿掉標籤、解碼實體、合併 ASCII 空白。"""
    return _ws(html.unescape(re.sub(r"<[^>]+>", "", fragment)))


def test_md_matches_page_for_every_field(tmp_path):
    """每個 payload 放進一步的 title、plain、now、detail、來源 label、替代卡片 caption，以及 supNote 或提供者名稱：
    md 經 md2pdf 的 pandoc 格式解析後要與頁面逐字相同，也不得多出清單、引言、標題、程式碼等結構。"""
    md2pdf = _load_md2pdf()
    steps, src, sup, step_sup, scene = [], {}, {}, {}, []
    for i, p in enumerate(PAYLOADS, 1):
        src[f"s{i}"] = {"t": "official", "label": p, "url": f"{URL}&i={i}"}
        st = {"n": i, "act": 1, "title": p, "pa": ["①", "左"], "pb": ["②", "右"], "plain": p, "detail": [p],
              "beats": [{"now": p, "a": "a", "b": "b"}], "sources": [f"s{i}"]}
        if i % 2:
            st["supNote"] = p
        else:
            sup[f"g{i}"] = {"name": p, "list": [[p, "S"], [p + "@字", "M"]]}
            step_sup[i] = [f"g{i}"]
        steps.append(st)
        scene.append(f"    el(A, 'p1', 'rect', R(10, 10, 50, 50), '{i}.1', null);")
        scene.append(f"    photo('img/missing{i}.png', {json.dumps(p, ensure_ascii=False)}, '{i}.1', '{i + 1}.1', '{URL}&p={i}');")
    acts = [{"n": 1, "name": "第一幕 *x*", "title": "Part #", "line": "product"}]
    page = _data_page(tmp_path / "src" / "page.html", _meta(), src, steps, sup, step_sup, acts, "\n".join(scene))
    with launch("chromium") as browser:
        md = build(page, tmp_path / "out", "t.md", browser=browser, allow_missing_images=True)
    _, body = md2pdf.split_front_matter(md.read_text(encoding="utf-8"))
    out = md2pdf.md_to_html(body)
    h2 = [_norm(x) for x in re.findall(r"<h2[^>]*>(.*?)</h2>", out, re.DOTALL)]
    assert h2 == ["閱讀說明", "第一幕 *x*　Part #"], h2
    sections = [s for s in re.split(r"(?=<h3)", out) if s.startswith("<h3")]
    assert len(sections) == len(PAYLOADS)
    problems = []
    for i, (p, sec) in enumerate(zip(PAYLOADS, sections, strict=True), 1):
        want = _ws(p)
        head_match = re.match(r"<h3[^>]*>(.*?)</h3>", sec, re.DOTALL)
        head = _norm(head_match.group(1)) if head_match else ""
        if head != f"步驟 {i}／{len(PAYLOADS)}　{want}":
            problems.append(("標題", i, head))
        paras = [_norm(x) for x in re.findall(r"<(?:p|li|td)>(.*?)</(?:p|li|td)>", sec, re.DOTALL)]
        for label, expect in (("白話說明／now／細節／supNote", want), ("來源", f"官方正式文件 {want}"), ("替代卡片", f"圖片無法載入：{want}（開啟圖片來源）")):
            if expect not in paras:
                problems.append((label, i, paras))
        if i % 2 == 0 and f"● {want}○ {want}@字" not in paras:  # <br> 拿掉後兩家相連
            problems.append(("提供者", i, paras))
        if sum(1 for x in paras if x == want) < (3 if i % 2 == 0 else 4):  # plain、now、detail（＋supNote）
            problems.append(("次數", i, paras))
        for tag in ("<ol", "<dl", "<code", "<em", "<sup>", "<sub>", "<del>", 'class="math', 'class="citation', "<hr", "<h1", "<caption"):
            if tag in sec:
                problems.append(("結構", i, tag))
        if sec.count("<blockquote") > 1 + (1 if i % 2 == 0 else 0):  # 替代卡片一行（＋提供者說明）
            problems.append(("引言", i, sec.count("<blockquote")))
        hrefs = [html.unescape(h) for h in re.findall(r'href="([^"]*)"', sec)]
        if f"{URL}&i={i}" not in hrefs or f"{URL}&p={i}" not in hrefs:
            problems.append(("網址", i, hrefs))
    assert not problems, "\n".join(map(str, problems))


# ---- md 檔名：會讓截圖目錄共用或圖片路徑失效的字元（方法檔 5.2）


@pytest.mark.parametrize(
    ("name", "reason"),
    [
        ("a..md", "結尾是點"),
        ("v1#2.md", "#"),
        ("a:b.md", ":"),
        ("a%20b.md", "%"),
        ("a?b.md", "?"),
        ("a*b.md", "*"),
        ('a"b.md', '"'),
        ("a|b.md", "|"),
        ("con.md", "Windows 保留名稱"),
        ("LPT1.md", "Windows 保留名稱"),
    ],
)
def test_md_name_rejects_names_that_break_image_paths(tmp_path, name, reason):
    with pytest.raises(ValueError, match="md 檔名") as info:
        build(tmp_path / "unused.html", tmp_path, name)
    assert reason in str(info.value)
    assert not list(tmp_path.glob("_build_tmp*"))


# ---- 中間檔與圖片（方法檔第七章：中間檔放在原始文件目錄）

CARD_3 = "    card('3.1', null, ['元件由誰提供？',"


def _with_photo(tmp_path: Path, src: str) -> Path:
    photo = f"    photo('{src}', '測試圖片', '3.1', null, 'https://example.com/photo');\n"
    return copy_skeleton(tmp_path / "src", replacements=((CARD_3, photo + CARD_3),))


def test_relative_image_outside_img_dir_loads(tmp_path):
    page = _with_photo(tmp_path, "fig.svg")
    (page.parent / "fig.svg").write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" width="40" height="30"><rect width="40" height="30" fill="#3f9a85"/></svg>',
        encoding="utf-8",
    )
    with launch("chromium") as browser:
        build(page, tmp_path / "out", "x.md", browser=browser)
    assert sorted(p.name for p in page.parent.iterdir()) == ["fig.svg", "walkthrough.html"]


def test_missing_image_stops_build_and_names_it(tmp_path):
    page = _with_photo(tmp_path, "img/nope.png")
    with launch("chromium") as browser, pytest.raises(RuntimeError, match=re.escape("img/nope.png")) as info:
        build(page, tmp_path / "out", "x.md", browser=browser)
    assert str(info.value).endswith("確認要用替代卡片交付時，加 --allow-missing-images")
    assert not (tmp_path / "out" / "x.md").exists()
    assert sorted(p.name for p in page.parent.iterdir()) == ["walkthrough.html"]


def test_allow_missing_images_builds_with_fallback_and_lists_them(tmp_path, capsys):
    """明說要用替代卡片交付：照樣產出、stderr 逐張列出，md 那一拍寫出卡片上的字。"""
    page = _with_photo(tmp_path, "img/nope.png")
    with launch("chromium") as browser:
        md = build(page, tmp_path / "out", "x.md", browser=browser, allow_missing_images=True)
    err = capsys.readouterr().err
    assert "替代卡片：步驟 3 第 1 拍的圖「測試圖片」（來源：img/nope.png）載入失敗" in err, err
    text = md.read_text(encoding="utf-8")
    assert "> 圖片無法載入：測試圖片（[開啟圖片來源](<https://example.com/photo>)）" in text
    assert sorted(p.name for p in page.parent.iterdir()) == ["walkthrough.html"]


def test_allow_missing_images_still_stops_on_missing_value(tmp_path):
    page = copy_skeleton(
        tmp_path / "src",
        replacements=(
            (CARD_3, "    photo('img/nope.png', '測試圖片', '3.1', null, 'https://example.com/photo');\n" + CARD_3),
            (STEP2_PA, "      pb: ['②', '說明'],\n"),
        ),
    )
    with launch("chromium") as browser, pytest.raises(ValueError, match=re.escape("步驟 2 的 pa 缺值")):
        build(page, tmp_path / "out", "x.md", browser=browser, allow_missing_images=True)
    assert not (tmp_path / "out" / "x.md").exists()


def test_cli_allow_missing_images_flag(tmp_path):
    page = _with_photo(tmp_path, "img/nope.png")
    r = _run_cli_raw([str(page), str(tmp_path / "out"), "x.md"], tmp_path, _clean_env())
    err = r.stderr.decode("utf-8")
    assert r.returncode == 1 and "--allow-missing-images" in err, err
    r = _run_cli_raw([str(page), str(tmp_path / "out"), "x.md", "--allow-missing-images"], tmp_path, _clean_env())
    err = r.stderr.decode("utf-8")
    assert r.returncode == 0, err
    assert "替代卡片：步驟 3 第 1 拍的圖「測試圖片」（來源：img/nope.png）載入失敗" in err and "Traceback" not in err, err
    r = _run_cli_raw([str(page), str(tmp_path / "out"), "x.md", "--nope"], tmp_path, _clean_env())
    assert r.returncode == 2 and "用法" in r.stderr.decode("utf-8")


# ---- CLI：主控台編碼、載入時的 JS 例外、OSError 與 Playwright 錯誤


def _clean_env(**extra: str) -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if k not in ("PYTHONIOENCODING", "PYTHONUTF8")}
    env.update(extra)
    return env


def _run_cli_raw(args: list[str], cwd: Path, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[bytes]:
    """不加 `-X utf8`：主控台編碼由腳本自己負責。"""
    with launch("chromium"):
        pass
    return subprocess.run([sys.executable, "-B", str(SCRIPT), *args], capture_output=True, cwd=cwd, env=env, check=False)


def test_cli_prints_utf8_without_utf8_mode(tmp_path):
    page = copy_skeleton(tmp_path)
    r = _run_cli_raw([str(page), str(tmp_path / "out"), "v−1.md"], tmp_path, _clean_env())
    out, err = r.stdout.decode("utf-8"), r.stderr.decode("utf-8")
    assert r.returncode == 0, err
    assert "v−1.md" in out and "steps=3 beats=4" in out


STEPS_OPEN = "  const STEPS = [\n"


def test_cli_reports_load_time_js_error_at_once(tmp_path):
    page = copy_skeleton(tmp_path, replacements=((STEPS_OPEN, "  const STEPS = [];\n  const UNUSED = [\n"),))
    start = time.monotonic()
    r = _run_cli_raw([str(page), str(tmp_path / "out"), "x.md"], tmp_path, _clean_env())
    err = r.stderr.decode("utf-8")
    assert r.returncode == 1 and "Traceback" not in err, err
    assert "STEPS" in err and "JS 例外" in err, err
    assert time.monotonic() - start < 20
    assert sorted(p.name for p in tmp_path.iterdir()) == ["out", "walkthrough.html"]


def test_cli_os_and_playwright_errors_are_one_line(tmp_path):
    page = copy_skeleton(tmp_path / "src")
    blocker = tmp_path / "afile.txt"
    blocker.write_text("x", encoding="utf-8")
    no_browsers = tmp_path / "no-browsers"
    no_browsers.mkdir()
    cases = [
        ([str(tmp_path / "nope.html"), str(tmp_path / "out"), "x.md"], {}),
        ([str(page), str(blocker), "x.md"], {}),
        ([str(page), str(tmp_path / "out"), "x.md"], {"PLAYWRIGHT_BROWSERS_PATH": str(no_browsers)}),
    ]
    for args, extra in cases:
        r = _run_cli_raw(args, tmp_path, _clean_env(**extra))
        err = r.stderr.decode("utf-8")
        assert r.returncode == 1 and "Traceback" not in err, (args, err)
        assert len(err.strip().splitlines()) == 1 and err.startswith("停止產出："), (args, err)


def test_loading_fa_check_writes_no_bytecode(tmp_path):
    """照方法檔 5.2 的寫法（python 不加 -B）執行時，不在 research-report-output 寫 __pycache__。"""
    skills = tmp_path / "skills"
    (skills / "ptw" / "scripts").mkdir(parents=True)
    (skills / "research-report-output" / "scripts").mkdir(parents=True)
    shutil.copy(SCRIPT, skills / "ptw" / "scripts" / SCRIPT.name)
    fa = PTW.parent / "research-report-output" / "scripts" / "fa_check.py"
    shutil.copy(fa, skills / "research-report-output" / "scripts" / "fa_check.py")
    script = skills / "ptw" / "scripts" / SCRIPT.name
    r = subprocess.run(
        [sys.executable, str(script), str(tmp_path / "nope.html"), str(tmp_path / "out"), "x.md"],
        capture_output=True,
        env=_clean_env(),
        check=False,
    )
    assert r.returncode == 1, r.stderr.decode("utf-8")
    assert not list(tmp_path.rglob("__pycache__"))
