"""schematic_topology.py（示意圖連接關係檢查）的測試。

純函式測試不需要瀏覽器；CLI 測試用 subprocess 跑腳本（同一個 process 只能有一個 sync Playwright，
測試 process 已有共用的一個），頁面一律先複製到 tmp_path，不在 plugin 目錄底下產生任何檔案。
"""

from __future__ import annotations

import importlib.util
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Self

import pytest
from browser_helpers import PTW, SKELETON, _unavailable, launch

TOPOLOGY = PTW / "scripts" / "schematic_topology.py"
DEMO_PLAIN_STEP = 1  # 與 test_walkthrough_skeleton.py 相同：沒有 data-net 元件
DEMO_NET_STEP = 2  # 連接點—連線—連接點，網路 n1

_spec = importlib.util.spec_from_file_location("schematic_topology", TOPOLOGY)
assert _spec is not None and _spec.loader is not None
topology = importlib.util.module_from_spec(_spec)
sys.modules["schematic_topology"] = topology
_old = sys.dont_write_bytecode
sys.dont_write_bytecode = True
try:
    _spec.loader.exec_module(topology)
finally:
    sys.dont_write_bytecode = _old
check = topology.check
gap = topology.gap
connection_table = topology.connection_table


def wire(id: str, net: str, x: float, y: float, w: float, h: float) -> dict[str, Any]:
    return {"id": id, "svg": "A", "part": "m", "net": net, "kind": "wire", "x": x, "y": y, "w": w, "h": h}


def via(id: str, net: str, x: float, y: float) -> dict[str, Any]:
    return {"id": id, "svg": "A", "part": "v", "net": net, "kind": "via", "x": x, "y": y, "w": 4, "h": 4}


def node(id: str, net: str, x: float, y: float, w: float, h: float) -> dict[str, Any]:
    return {"id": id, "svg": "A", "part": "n", "net": net, "kind": "node", "x": x, "y": y, "w": w, "h": h}


def kinds(issues: list[dict[str, Any]]) -> list[str]:
    return [i["kind"] for i in issues]


def test_end_contacts_ok():
    assert check([via("v1", "n1", 0, 0), wire("w1", "n1", 4, 0, 36, 4), via("v2", "n1", 40, 0)]) == []


def test_face_contacts_ok():  # 連接點從上方接在連線兩端附近
    assert check([wire("w1", "n1", 0, 4, 40, 4), via("v1", "n1", 0, 0), via("v2", "n1", 36, 0)]) == []


def test_stub_beyond_last_contact():  # 連線右端多伸出 20，超過 stub
    assert kinds(check([wire("w1", "n1", 0, 4, 60, 4), via("v1", "n1", 0, 0), via("v2", "n1", 36, 0)])) == ["懸空端點"]


def test_stub_within_limit_ok():  # 多伸出 2 剛好不超過預設 stub
    assert check([wire("w1", "n1", 0, 4, 42, 4), via("v1", "n1", 0, 0), via("v2", "n1", 36, 0)]) == []


def test_stub_past_large_node_is_dangling():  # 寬 40 的 node 蓋住連線右段，連線又從 node 右緣伸出 20
    boxes = [wire("w1", "n1", 0, 4, 100, 4), via("v1", "n1", 0, 0), node("n", "n1", 40, 0, 40, 12)]
    issues = check(boxes)
    assert kinds(issues) == ["懸空端點"]
    assert "末端伸出最外側接觸點 20" in issues[0]["detail"]


def test_node_extending_past_wire_end_is_not_a_stub():  # node 長軸範圍超出連線末端：末端在 node 內，不算懸空
    assert check([wire("w1", "n1", 0, 4, 60, 4), via("v1", "n1", 0, 0), node("n", "n1", 40, 0, 40, 12)]) == []


def test_short_wire_with_contacts_past_its_end_is_dangling():  # 短連線：兩個接觸都在連線末端之外，起端伸出 2.1
    def short(id: str, kind: str, x: float, y: float, w: float, h: float) -> dict[str, Any]:
        return {"id": id, "svg": "A", "part": "p", "net": "n1", "kind": kind, "x": x, "y": y, "w": w, "h": h}

    horizontal = [short("w1", "wire", 0, 0, 1.8, 0.1), short("a", "node", 2.1, 0, 1, 0.1), short("b", "node", 2.2, 0, 1, 0.1)]
    vertical = [short("w1", "wire", 0, 0, 0.1, 1.8), short("a", "node", 0, 2.1, 0.1, 1), short("b", "node", 0, 2.2, 0.1, 1)]
    for boxes in (horizontal, vertical):
        issues = check(boxes, tol=0.5, stub=2)
        assert kinds(issues) == ["懸空端點"], issues
        assert "起端伸出最外側接觸點 2.1" in issues[0]["detail"]


def test_single_contact_is_dangling():
    assert kinds(check([via("v1", "n1", 0, 0), wire("w1", "n1", 4, 0, 36, 4)])) == ["懸空端點"]


def test_vertical_wire_uses_y_axis():  # h > w 的連線沿 y 軸判斷
    ok = [via("v1", "n1", 0, 0), wire("w1", "n1", 0, 4, 4, 36), via("v2", "n1", 0, 40)]
    assert check(ok) == []
    stub = [via("v1", "n1", 0, 0), wire("w1", "n1", 0, 4, 4, 60), via("v2", "n1", 0, 40)]
    assert kinds(check(stub)) == ["懸空端點"]


def test_isolated_via():
    assert kinds(check([via("v1", "n1", 0, 0)])) == ["孤立連接點"]


def test_via_touching_other_net_is_still_isolated():
    issues = check([via("v1", "n1", 0, 0), wire("w2", "n2", 4, 0, 36, 4)])
    assert "孤立連接點" in kinds(issues) and "短路" in kinds(issues)


def test_short_and_near_between_nets():
    assert "短路" in kinds(check([wire("a", "n1", 0, 0, 10, 4), wire("b", "n2", 10, 0, 10, 4)]))
    assert "過近" in kinds(check([wire("a", "n1", 0, 0, 10, 4), wire("b", "n2", 13, 0, 10, 4)]))


def test_far_between_nets_ok():
    boxes = [wire("a", "n1", 0, 0, 10, 4), wire("b", "n2", 16, 0, 10, 4)]
    assert "過近" not in kinds(check(boxes)) and "短路" not in kinds(check(boxes))


def test_other_svg_not_compared():
    a = wire("a", "n1", 0, 0, 10, 4)
    b = {**wire("b", "n2", 0, 0, 10, 4), "svg": "B"}
    assert "短路" not in kinds(check([a, b]))


def test_node_joins_shorts_and_connectivity_but_no_end_check():
    # node 當作接觸點，讓連線兩端都有接；node 本身不做端點檢查
    ok = [node("n_a", "n1", 0, 0, 10, 10), wire("w1", "n1", 10, 4, 20, 2), node("n_b", "n1", 30, 0, 10, 10)]
    assert check(ok) == []
    assert "短路" in kinds(check([node("n_a", "n1", 0, 0, 10, 10), node("n_b", "n2", 10, 0, 10, 10)]))
    assert check([node("n_a", "n1", 0, 0, 10, 10)]) == []


def test_gap_distance():
    a, b = wire("a", "n1", 0, 0, 10, 4), wire("b", "n2", 13, 8, 10, 4)
    assert gap(a, b) == 5.0  # dx=3, dy=4
    assert gap(a, wire("c", "n2", 5, 2, 10, 4)) == 0  # 重疊
    assert gap(a, wire("d", "n2", 10, 0, 10, 4)) == 0  # 相接
    assert gap(a, {**b, "svg": "B"}) == float("inf")  # 不同圖不比較


def test_connection_table_shape():
    boxes = [via("v1", "n1", 0, 0), wire("w1", "n1", 4, 0, 36, 4), via("v2", "n1", 40, 0)]
    table = connection_table(boxes, check(boxes)).splitlines()
    assert table[0] == "| 元件 | 網路 | 接到 | 問題 |"
    assert len(table) == 2 + len(boxes)
    assert all(row.count("|") == 5 for row in table)  # 4 欄
    w1_row = next(r for r in table if r.startswith("| w1 |"))
    assert "v1" in w1_row and "v2" in w1_row


def test_overlapping_same_net_wires_are_not_each_others_contact():
    # 兩條完全重疊的連線只接左端：合併後右端懸空，兩條都要報
    dup = [wire("w1", "n1", 0, 2, 100, 6), wire("w2", "n1", 0, 2, 100, 6), via("vL", "n1", 0, 3)]
    issues = check(dup)
    assert kinds(issues) == ["懸空端點"], issues
    assert sorted(issues[0]["ids"]) == ["w1", "w2"]
    # 共線、部分重疊：合併成 0..150，只接左端 → 懸空
    partial = [wire("w1", "n1", 0, 2, 100, 6), wire("w2", "n1", 50, 2, 100, 6), via("vL", "n1", 0, 3)]
    assert kinds(check(partial)) == ["懸空端點"]
    # 合併後的兩端都有接觸：不報
    both = [*partial, via("vR", "n1", 146, 3)]
    assert check(both) == []


def test_abutting_collinear_wires_still_connect():  # 頭尾相接（沒有重疊）仍是一般的接觸
    boxes = [via("vL", "n1", 0, 0), wire("w1", "n1", 4, 0, 46, 4), wire("w2", "n1", 50, 0, 46, 4), via("vR", "n1", 96, 0)]
    assert check(boxes) == []


def test_zero_size_element_is_reported():
    issues = check([via("v1", "n1", 0, 0), wire("w0", "n1", 4, 2, 0, 0), via("v2", "n1", 4, 0)])
    assert topology.DEGENERATE in kinds(issues), issues


def test_unknown_kind_is_reported():
    boxes = [via("v1", "n1", 0, 0), {**wire("w1", "n1", 4, 0, 36, 4), "kind": "Wire"}, via("v2", "n1", 40, 0)]
    issues = check(boxes)
    assert kinds(issues) == [topology.UNKNOWN_KIND], issues
    assert "Wire" in issues[0]["detail"]


def test_connection_table_marks_issue():
    boxes = [via("v1", "n1", 0, 0)]
    table = connection_table(boxes, check(boxes))
    assert "孤立連接點" in table


def test_pure_functions_do_not_import_playwright():
    code = (
        "import importlib.util, sys;"
        f"s = importlib.util.spec_from_file_location('t', {str(TOPOLOGY)!r});"
        "m = importlib.util.module_from_spec(s); s.loader.exec_module(m);"
        "m.check([]); m.connection_table([], []);"
        "assert 'playwright' not in sys.modules"
    )
    r = subprocess.run([sys.executable, "-B", "-c", code], capture_output=True, text=True, encoding="utf-8", check=False)
    assert r.returncode == 0, r.stderr


def run_cli(page: Path, *args: object) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-B", str(TOPOLOGY), str(page), *map(str, args)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=120,
        check=False,
    )


def skeleton_copy(tmp_path: Path) -> Path:
    page = tmp_path / "page.html"
    page.write_text(SKELETON.read_text(encoding="utf-8"), encoding="utf-8")
    return page


def test_cli_exit_codes(tmp_path):  # 瀏覽器測試
    with launch():  # 缺瀏覽器時依 REQUIRE_BROWSER skip 或 fail
        pass
    page = skeleton_copy(tmp_path)
    r = run_cli(page, "--step", DEMO_NET_STEP, "--beat", 0)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "| 元件 | 網路 | 接到 | 問題 |" in r.stdout and "demo-w1" in r.stdout
    r = run_cli(page, "--step", DEMO_PLAIN_STEP, "--beat", 0)
    assert r.returncode == 2 and "沒有標註網路的元件" in r.stdout
    assert sorted(p.name for p in tmp_path.iterdir()) == ["page.html"]  # 中間檔已刪


def test_cli_whole_page_and_bad_step(tmp_path):
    with launch():
        pass
    page = skeleton_copy(tmp_path)
    r = run_cli(page)  # 逐拍：至少有一拍有標註元件、沒有問題
    assert r.returncode == 0, r.stdout + r.stderr
    assert "demo-v1" in r.stdout and "沒有標註網路的元件" in r.stdout
    r = run_cli(page, "--step", 99)
    assert r.returncode == 3 and "沒有步驟 99" in r.stderr


def test_cli_reports_problem_with_exit_1(tmp_path):
    with launch():
        pass
    page = skeleton_copy(tmp_path)
    text = page.read_text(encoding="utf-8")
    moved = "R(288, 136, 16, 94)"
    assert text.count(moved) == 1
    page.write_text(text.replace(moved, "R(288, 236, 16, 94)"), encoding="utf-8")  # 右連接點移到連線下方遠處
    r = run_cli(page, "--step", DEMO_NET_STEP, "--beat", 0)
    assert r.returncode == 1, r.stdout + r.stderr
    assert "懸空端點" in r.stdout and "孤立連接點" in r.stdout


@pytest.mark.parametrize("args", [[], ["--beat", "1"], ["--step", "x"]], ids=["no-page", "beat-without-step", "bad-step"])
def test_usage_errors_exit_3(tmp_path, args):
    page = [] if not args else [str(skeleton_copy(tmp_path))]
    r = subprocess.run(
        [sys.executable, "-B", str(TOPOLOGY), *page, *args], capture_output=True, text=True, encoding="utf-8", timeout=60, check=False
    )
    assert r.returncode == 3, r.stderr
    assert "Traceback" not in r.stderr


def test_cli_reports_load_time_js_error_at_once(tmp_path):
    with launch():
        pass
    page = skeleton_copy(tmp_path)
    text = page.read_text(encoding="utf-8")
    page.write_text(text.replace("  const STEPS = [\n", "  const STEPS = [];\n  const UNUSED = [\n", 1), encoding="utf-8")
    start = time.monotonic()
    r = run_cli(page)
    assert r.returncode == 3 and "STEPS" in r.stderr and "Traceback" not in r.stderr, r.stderr
    assert time.monotonic() - start < 20
    assert sorted(p.name for p in tmp_path.iterdir()) == ["page.html"]


def test_cli_stops_on_nested_data_net(tmp_path):
    with launch():
        pass
    page = skeleton_copy(tmp_path)
    label = "    T(A, 200, 128, '連線', '2.1', '3.1', 'lbl-s', 'middle');\n"
    nested = (
        "    { const g = el(A, null, 'g', {}, '2.1', '3.1'); const r = document.createElementNS(NS, 'rect');\n"
        "      r.setAttribute('id', 'nested-w'); r.setAttribute('data-net', 'n9'); r.setAttribute('data-kind', 'wire');\n"
        "      r.setAttribute('x', 10); r.setAttribute('y', 20); r.setAttribute('width', 60); r.setAttribute('height', 6); g.appendChild(r); }\n"
    )
    text = page.read_text(encoding="utf-8")
    assert text.count(label) == 1
    page.write_text(text.replace(label, label + nested), encoding="utf-8")
    r = run_cli(page, "--step", DEMO_NET_STEP)
    assert r.returncode == 3 and "nested-w" in r.stderr, r.stdout + r.stderr


NET_LABEL = "    T(A, 200, 128, '連線', '2.1', '3.1', 'lbl-s', 'middle');\n"


def _with_scene(tmp_path: Path, extra: str) -> Path:
    page = skeleton_copy(tmp_path)
    text = page.read_text(encoding="utf-8")
    assert text.count(NET_LABEL) == 1
    page.write_text(text.replace(NET_LABEL, NET_LABEL + extra, 1), encoding="utf-8")
    return page


def test_cli_ignores_transform_attributes_the_skeleton_css_overrides(tmp_path):
    """el() 畫的元件，transform 屬性被骨架 CSS（.el.on 與 reduced motion 的 transform: none）蓋掉，畫面上沒有位移：
    連接檢查要照畫面判斷，接好的就是接好的（exit 0）。"""
    with launch():
        pass
    page = _with_scene(
        tmp_path,
        "    el(A, 'demo-via', 'rect', { id: 'tv1', 'data-net': 't', 'data-kind': 'via', ...R(0, 0, 8, 8) }, '2.1', '3.1');\n"
        "    el(A, 'demo-wire', 'rect', { id: 'tw', 'data-net': 't', 'data-kind': 'wire', transform: 'translate(150,80)', ...R(8, 3, 50, 2) }, '2.1', '3.1');\n"
        "    el(A, 'demo-via', 'rect', { id: 'tv2', 'data-net': 't', 'data-kind': 'via', ...R(58, 0, 8, 8) }, '2.1', '3.1');\n",
    )
    r = run_cli(page, "--step", DEMO_NET_STEP)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "| tw | t | tv1、tv2 | 無 |" in r.stdout, r.stdout


def test_cli_measures_transforms_that_take_effect(tmp_path):
    """不是 el() 畫的 <g transform> 真的會位移：裡面的連線離開兩端的連接點，要報懸空（exit 1）。"""
    with launch():
        pass
    page = _with_scene(
        tmp_path,
        "    el(A, 'demo-via', 'rect', { id: 'tv1', 'data-net': 't', 'data-kind': 'via', ...R(0, 0, 8, 8) }, '2.1', '3.1');\n"
        "    { const g = document.createElementNS(NS, 'g'); g.setAttribute('transform', 'translate(150,80)'); A.appendChild(g);\n"
        "      el(g, 'demo-wire', 'rect', { id: 'tw', 'data-net': 't', 'data-kind': 'wire', ...R(8, 3, 50, 2) }, '2.1', '3.1'); }\n"
        "    el(A, 'demo-via', 'rect', { id: 'tv2', 'data-net': 't', 'data-kind': 'via', ...R(58, 0, 8, 8) }, '2.1', '3.1');\n",
    )
    r = run_cli(page, "--step", DEMO_NET_STEP)
    assert r.returncode == 1, r.stdout + r.stderr
    tw_row = next(row for row in r.stdout.splitlines() if row.startswith("| tw |"))
    assert "懸空端點" in tw_row, r.stdout


def test_cli_missing_page_directory_names_the_page(tmp_path):
    page = tmp_path / "no-such-dir" / "page.html"
    r = run_cli(page)
    assert r.returncode == 3 and str(page) in r.stderr and "Traceback" not in r.stderr, r.stderr


def test_cli_cleans_its_own_stale_shell_files(tmp_path):
    with launch():
        pass
    page = skeleton_copy(tmp_path)
    p = subprocess.Popen([sys.executable, "-c", "pass"])
    p.wait()
    from browser_helpers import build_walkthrough_md

    stale, other = tmp_path / f"_topology_{p.pid}_x.html", tmp_path / f"_print_{p.pid}_x.html"
    for f, prefix in ((stale, "_topology_"), (other, "_print_")):
        f.write_text(build_walkthrough_md.shell_marker(prefix, p.pid) + "\n<p>x</p>", encoding="utf-8")
    user_files = [tmp_path / "_topology_2026_review.txt", tmp_path / f"_topology_{p.pid}_mine.html"]  # 沒有標記：使用者的
    for f in user_files:
        f.write_text("使用者的檔案", encoding="utf-8")
    r = run_cli(page, "--step", DEMO_NET_STEP)
    assert r.returncode == 0, r.stderr
    assert sorted(f.name for f in tmp_path.iterdir()) == sorted(["page.html", other.name, *(f.name for f in user_files)])


# ---- Playwright 例外一律轉成 exit 3（不開真的瀏覽器，用假的 sync_playwright 注入）


class _FakePage:
    def __init__(self, fail: str | None) -> None:
        self.fail = fail

    def on(self, *_: object) -> None:
        pass

    def goto(self, *_: object) -> None:
        pass

    def wait_for_function(self, *_: object) -> None:
        if self.fail == "timeout":
            from playwright.sync_api import TimeoutError as PlaywrightTimeout

            raise PlaywrightTimeout("Timeout 30000ms exceeded.")

    def evaluate(self, *_: object) -> list[Any]:
        if self.fail == "evaluate":
            from playwright.sync_api import Error as PlaywrightError

            raise PlaywrightError("Page.evaluate: ReferenceError: walkthrough is not defined")
        return [[1, 0]]


class _FakeBrowser:
    def __init__(self, fail: str | None) -> None:
        self.fail = fail
        self.closed = False

    def new_context(self, **_: object) -> Any:
        fail = self.fail

        class _Ctx:
            def new_page(self) -> _FakePage:
                return _FakePage(fail)

        return _Ctx()

    def close(self) -> None:
        self.closed = True


def _fake_sync_playwright(fail: str | None, browsers: list[_FakeBrowser]) -> Any:
    class _Chromium:
        def launch(self, **_: object) -> _FakeBrowser:
            if fail == "launch":
                from playwright.sync_api import Error as PlaywrightError

                raise PlaywrightError("BrowserType.launch: Executable doesn't exist")
            browser = _FakeBrowser(fail)
            browsers.append(browser)
            return browser

    class _Pw:
        chromium = _Chromium()

        def __enter__(self) -> Self:
            return self

        def __exit__(self, *_: object) -> None:
            pass

    return lambda: _Pw()


@pytest.mark.parametrize("fail", ["evaluate", "timeout", "launch"])
def test_playwright_errors_exit_3(fail, tmp_path, monkeypatch, capsys):
    try:
        from playwright import sync_api
    except ImportError:
        _unavailable("沒有安裝 playwright")
    browsers: list[_FakeBrowser] = []
    monkeypatch.setattr(sync_api, "sync_playwright", _fake_sync_playwright(fail, browsers))
    page = skeleton_copy(tmp_path)
    code = topology.main(["schematic_topology.py", str(page), "--step", str(DEMO_NET_STEP)])
    assert code == 3
    assert "停止檢查" in capsys.readouterr().err
    assert sorted(p.name for p in tmp_path.iterdir()) == ["page.html"]  # 中間檔已刪
    assert all(b.closed for b in browsers)  # 瀏覽器有關
