"""示意圖連接關係檢查：從互動頁逐拍傾印帶 `data-net` 的矩形，檢查連線、連接點的連接是否合理。

用法：python schematic_topology.py <互動頁.html> [--step N --beat B]

- 元件標 `data-net`（網路名）與 `data-kind`（wire／via／node，省略視為 node），且只能是 `<rect>`。
- 檢查四種連接問題：懸空端點、短路、過近、孤立連接點；另外報出寬或高為 0 的元件與不認得的 `data-kind`。
  同網路、同方向而且互相重疊的連線先合併成一段再判斷端點，不互相當成接觸。
  純函式 `gap`、`check`、`connection_table` 不需瀏覽器。
- 只有 CLI 才會啟動 headless chromium，以 `walkthrough.go()` 切到每一拍，再呼叫 `dumpScene()`。
- exit code：1＝任一拍有問題；0＝沒有問題且至少一拍有標註元件；2＝受檢的拍全都沒有標註元件
  （不算通過）；3＝用法或頁面錯誤（找不到步驟、頁面 JS 例外、標了 `data-net` 卻被略過的元件）。
- `data-net` 是人標的：標錯時本工具會把錯的連接驗成對的，所以它只是審查的輔助證據，不能取代逐條人工核對。
"""

from __future__ import annotations

import argparse
import importlib.util
import math
import sys
from pathlib import Path
from typing import Any, NoReturn, TypedDict

Box = TypedDict(
    "Box",
    {
        "id": str,
        "svg": str,
        "part": str,
        "net": str,
        "kind": str,
        "x": float,
        "y": float,
        "w": float,
        "h": float,
    },
)
Issue = TypedDict("Issue", {"kind": str, "ids": list[str], "detail": str})

DANGLING = "懸空端點"
SHORT = "短路"
NEAR = "過近"
ISOLATED_VIA = "孤立連接點"
DEGENERATE = "零尺寸元件"
UNKNOWN_KIND = "不認得的類型"
KINDS = ("wire", "via", "node")

NO_NET_MESSAGE = "沒有標註網路的元件"
_SKIPPED_PREFIX = "walkthrough：data-net 只支援"


def gap(a: Box, b: Box) -> float:
    """兩矩形的最短距離；重疊或相接為 0。不同張圖（`svg` 不同）不比較，回傳 inf。"""
    if a["svg"] != b["svg"]:
        return math.inf
    dx = max(a["x"] - (b["x"] + b["w"]), b["x"] - (a["x"] + a["w"]), 0.0)
    dy = max(a["y"] - (b["y"] + b["h"]), b["y"] - (a["y"] + a["h"]), 0.0)
    return math.hypot(dx, dy)


def _touching(box: Box, boxes: list[Box], tol: float) -> list[Box]:
    """同一張圖、同網路、與 box 相距 <= tol 的其他元件。"""
    return [o for o in boxes if o is not box and o["net"] == box["net"] and gap(box, o) <= tol]


def _horizontal(box: Box) -> bool:
    return box["w"] >= box["h"]


def _overlap_along(a: Box, b: Box, horizontal: bool) -> float:
    """兩矩形在長軸方向重疊的長度（頭尾相接為 0）。"""
    if horizontal:
        return min(a["x"] + a["w"], b["x"] + b["w"]) - max(a["x"], b["x"])
    return min(a["y"] + a["h"], b["y"] + b["h"]) - max(a["y"], b["y"])


def _wire_groups(wires: list[Box], tol: float) -> list[list[Box]]:
    """同一張圖、同網路、同方向、相碰而且長軸重疊超過 tol 的連線併成一組（重疊的線不算彼此的接觸）。"""
    parent = list(range(len(wires)))

    def find(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for i, a in enumerate(wires):
        for j in range(i + 1, len(wires)):
            b = wires[j]
            same = a["net"] == b["net"] and _horizontal(a) == _horizontal(b)
            if same and gap(a, b) <= tol and _overlap_along(a, b, _horizontal(a)) > tol:
                parent[find(i)] = find(j)
    groups: dict[int, list[Box]] = {}
    for i, w in enumerate(wires):
        groups.setdefault(find(i), []).append(w)
    return list(groups.values())


def _union(group: list[Box]) -> Box:
    x0 = min(b["x"] for b in group)
    y0 = min(b["y"] for b in group)
    x1 = max(b["x"] + b["w"] for b in group)
    y1 = max(b["y"] + b["h"] for b in group)
    return {**group[0], "x": x0, "y": y0, "w": x1 - x0, "h": y1 - y0}


def _dangling(wire: Box, contacts: list[Box], stub: float) -> str | None:
    if len(contacts) < 2:
        return f"只有 {len(contacts)} 個接觸，連線需要兩端都接上"
    horizontal = _horizontal(wire)
    start, length = (wire["x"], wire["w"]) if horizontal else (wire["y"], wire["h"])
    end = start + length
    lows = [c["x"] if horizontal else c["y"] for c in contacts]
    highs = [c["x"] + c["w"] if horizontal else c["y"] + c["h"] for c in contacts]
    head, tail = min(lows) - start, end - max(highs)
    if head > stub:
        return f"起端伸出最外側接觸點 {head:g}，超過 stub={stub:g}"
    if tail > stub:
        return f"末端伸出最外側接觸點 {tail:g}，超過 stub={stub:g}"
    return None


def check(boxes: list[Box], tol: float = 0.5, near: float = 6.0, stub: float = 2.0) -> list[Issue]:
    """回傳所有問題。懸空端點只看 wire；node 參與短路、過近與連通計算，不做端點檢查。

    重疊的同網路連線先併成一段：彼此不算接觸，接觸點與兩端都以合併後的那一段判斷，問題記在每一條上。
    """
    issues: list[Issue] = []
    for box in boxes:
        if box["w"] <= 0 or box["h"] <= 0:
            detail = f"寬 {box['w']:g}、高 {box['h']:g}：畫面上看不到，連接關係無從判斷"
            issues.append({"kind": DEGENERATE, "ids": [box["id"]], "detail": detail})
        if box["kind"] not in KINDS:
            detail = f"{box['id']} 的 data-kind 是 {box['kind']!r}，只能是 {'、'.join(KINDS)}（省略視為 node）"
            issues.append({"kind": UNKNOWN_KIND, "ids": [box["id"]], "detail": detail})
    wires = [b for b in boxes if b["kind"] == "wire"]
    for group in _wire_groups(wires, tol):
        merged = _union(group)
        contacts = [o for o in _touching(merged, boxes, tol) if not any(o is g for g in group)]
        reason = _dangling(merged, contacts, stub)
        if reason:
            if len(group) > 1:
                reason = f"與重疊的 {'、'.join(g['id'] for g in group)} 合併成一段後，{reason}"
            issues.append({"kind": DANGLING, "ids": [g["id"] for g in group], "detail": reason})
    for box in boxes:
        if box["kind"] == "via" and not _touching(box, boxes, tol):
            issues.append({"kind": ISOLATED_VIA, "ids": [box["id"]], "detail": "沒有碰到任何同網路元件"})
    for i, a in enumerate(boxes):
        for b in boxes[i + 1 :]:
            if a["net"] == b["net"]:
                continue
            d = gap(a, b)
            pair = f"{a['id']}（{a['net']}）與 {b['id']}（{b['net']}）"
            if d <= tol:
                issues.append({"kind": SHORT, "ids": [a["id"], b["id"]], "detail": f"{pair}不同網路卻相接"})
            elif d < near:
                issues.append({"kind": NEAR, "ids": [a["id"], b["id"]], "detail": f"{pair}相距 {d:g}，小於 {near:g}"})
    return issues


def _cell(text: str) -> str:
    return text.replace("|", "\\|")


def connection_table(boxes: list[Box], issues: list[Issue], tol: float = 0.5) -> str:
    """md 表格 `| 元件 | 網路 | 接到 | 問題 |`；「接到」列出同網路接觸元件的 id。"""
    rows = ["| 元件 | 網路 | 接到 | 問題 |", "| --- | --- | --- | --- |"]
    for box in boxes:
        linked = "、".join(o["id"] for o in _touching(box, boxes, tol)) or "—"
        found = "、".join(dict.fromkeys(i["kind"] for i in issues if box["id"] in i["ids"])) or "無"
        rows.append(f"| {_cell(box['id'])} | {_cell(box['net'])} | {_cell(linked)} | {found} |")
    return "\n".join(rows)


# ---------------------------------------------------------------- CLI（需要瀏覽器，延遲 import）


def _load_build_module() -> Any:
    """以檔案路徑載入同資料夾的 build_walkthrough_md（目錄名含連字號，無法用一般 import）。"""
    path = Path(__file__).resolve().with_name("build_walkthrough_md.py")
    spec = importlib.util.spec_from_file_location("build_walkthrough_md", path)
    if spec is None or spec.loader is None:
        raise ImportError(f"無法載入 {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    old = sys.dont_write_bytecode
    sys.dont_write_bytecode = True  # 不在 plugin 目錄寫 __pycache__
    try:
        spec.loader.exec_module(module)
    finally:
        sys.dont_write_bytecode = old
    return module


def _scenes(page: Path, step: int | None, beat: int) -> list[tuple[int, int, list[Box]]]:
    """逐拍傾印。回傳 [(步號, 拍索引, boxes)]；頁面錯誤、步驟不存在或 Playwright 失敗時 raise RuntimeError。"""
    from playwright.sync_api import Error as PlaywrightError
    from playwright.sync_api import TimeoutError as PlaywrightTimeout
    from playwright.sync_api import sync_playwright

    page = page.resolve()
    if not page.is_file():
        raise RuntimeError(f"找不到互動頁：{page}")
    bw = _load_build_module()
    # 中間檔放在頁面所在目錄，相對路徑圖片才不會破圖；用完刪除（被強制終止留下的，下一次執行時清掉）
    work = bw.write_shell(page, page.read_text(encoding="utf-8"), "_topology_")
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=True)
            try:
                ctx = browser.new_context(viewport={"width": 1180, "height": 1000}, reduced_motion="reduce")
                pg = ctx.new_page()
                errors: list[str] = []
                skipped: list[str] = []
                pg.on("pageerror", lambda e: errors.append(str(e)))
                pg.on(
                    "console",
                    lambda m: skipped.append(m.text) if m.type == "error" and m.text.startswith(_SKIPPED_PREFIX) else None,
                )
                pg.goto(work.as_uri())
                pg.evaluate("0")  # 來回一次，讓載入期間的事件都送到
                if errors:  # 載入時的 JS 例外：直接回報原因，不等 window.walkthrough 逾時
                    raise RuntimeError("頁面載入時發生 JS 例外：" + "；".join(dict.fromkeys(errors)))
                pg.wait_for_function("() => window.walkthrough !== undefined")
                outline = pg.evaluate("walkthrough.steps.flatMap(s => s.beats.map((_, b) => [s.n, b]))")
                targets = [(int(n), int(b)) for n, b in outline]
                if step is not None:
                    targets = [t for t in targets if t == (step, beat)]
                    if not targets:
                        raise RuntimeError(f"沒有步驟 {step} 的第 {beat} 拍（拍索引從 0 起算）")
                result: list[tuple[int, int, list[Box]]] = []
                for n, b in targets:
                    pg.evaluate("([n, b]) => walkthrough.go(n, b)", [n, b])
                    result.append((n, b, pg.evaluate("walkthrough.dumpScene()")))
                if errors:
                    raise RuntimeError("頁面錯誤：" + "; ".join(errors))
                if skipped:
                    raise RuntimeError("有元件標了 data-net 卻被略過，未受檢：" + "; ".join(dict.fromkeys(skipped)))
                return result
            finally:
                browser.close()
    except (PlaywrightError, PlaywrightTimeout) as exc:  # 啟動失敗、等待逾時、頁面 JS 例外
        first = str(exc).strip().splitlines()[0] if str(exc).strip() else type(exc).__name__
        raise RuntimeError(f"Playwright 失敗：{first}") from exc
    finally:
        work.unlink(missing_ok=True)


class _UsageError(Exception):
    """argparse 的用法錯誤；改由 main() 回 exit 3（文件規定），不用 argparse 預設的 2。"""


class _Parser(argparse.ArgumentParser):
    def error(self, message: str) -> NoReturn:
        self.print_usage(sys.stderr)
        print(f"{self.prog}: error: {message}", file=sys.stderr)
        raise _UsageError(message)


def main(argv: list[str]) -> int:
    for stream in (sys.stdout, sys.stderr):  # cp950 主控台印中文會 UnicodeEncodeError
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(encoding="utf-8")
    parser = _Parser(description="逐拍檢查互動頁示意圖的連接關係")
    parser.add_argument("page", type=Path, help="互動頁 .html（沒有外殼的片段）")
    parser.add_argument("--step", type=int, help="只看這一步（步號）")
    parser.add_argument("--beat", type=int, default=0, help="搭配 --step：拍索引，從 0 起算（預設 0）")
    try:
        args = parser.parse_args(argv[1:])
        if args.beat != 0 and args.step is None:
            parser.error("--beat 必須搭配 --step")
    except _UsageError:
        return 3
    try:
        scenes = _scenes(args.page, args.step, args.beat)
    except ImportError:
        print("停止檢查：這個環境沒有 Playwright，請依方法檔 6.1 從 buildScene() 的座標手算連接表", file=sys.stderr)
        return 3
    except (RuntimeError, OSError) as exc:
        print(f"停止檢查：{exc}", file=sys.stderr)
        return 3

    any_issue = False
    any_boxes = False
    for n, b, boxes in scenes:
        print(f"### step {n} beat {b}")
        if not boxes:
            print(NO_NET_MESSAGE)
            print()
            continue
        any_boxes = True
        issues = check(boxes)
        any_issue = any_issue or bool(issues)
        print(connection_table(boxes, issues))
        for issue in issues:
            print(f"- {issue['kind']}：{issue['detail']}")
        print()
    if any_issue:
        return 1
    if any_boxes:
        return 0
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
