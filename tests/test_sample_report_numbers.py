"""範例報告 `examples/sample-report.md` 的推導數字守門測試。

範例報告的每個推導值都以 `valuation_math` 重算，斷言報告印出來的值等於完整精度值
四捨五入到報告上的位數。定位一律用表頭、列名或該行的固定字樣，不用行號。

固定示範案例的輸入（進場價、期限、股數、三情境參數）取自
`expectations-and-decisions.md` 第 14 節；`k_e` 輸入、股利與成本、三組機率、反解的
固定假設與壓力測試條件取自範例報告本身。
"""

from __future__ import annotations

import importlib.util
import math
import re
import sys
from pathlib import Path
from types import ModuleType

import pytest

_ROOT = Path(__file__).resolve().parent.parent
_SCRIPTS_DIR = _ROOT / "plugins" / "research-report-kit" / "skills" / "equity-valuation-discipline" / "scripts"
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

_spec = importlib.util.spec_from_file_location("valuation_math", _SCRIPTS_DIR / "valuation_math.py")
assert _spec is not None and _spec.loader is not None
vm: ModuleType = importlib.util.module_from_spec(_spec)
sys.modules["valuation_math"] = vm
_spec.loader.exec_module(vm)

SAMPLE = _ROOT / "plugins" / "research-report-kit" / "examples" / "sample-report.md"
TEXT = SAMPLE.read_text(encoding="utf-8")
LINES = TEXT.splitlines()

# ---- 第 14 節固定示範案例 ----
P0 = 2450.0
SHARES_BN = 25.932
SCEN = {"熊": (6000.0, 0.44, 18.0), "基準": (6800.0, 0.48, 22.0), "牛": (7600.0, 0.50, 26.0)}
ORDER = ["熊", "基準", "牛"]

# ---- 範例報告自設的假設 ----
KE = vm.cost_of_equity(rf=0.0165, beta=1.05, erp=0.07)
DIVIDEND, COST = 70.0, 10.0
PROBS = {"A": [0.25, 0.50, 0.25], "B": [0.45, 0.45, 0.10], "C": [0.50, 0.40, 0.10]}
STRESS_PROBS = [0.60, 0.30, 0.10]
STRESS_BEAR_PE = 16.0
UNREVALUED_PE = 17.0


def _eps(rev_bn: float, margin: float, shares: float = SHARES_BN) -> float:
    return rev_bn * margin / shares


def _p_h(rev_bn: float, margin: float, pe: float, shares: float = SHARES_BN) -> float:
    return _eps(rev_bn, margin, shares) * pe


def _v0(p_h: float, ke: float = KE) -> float:
    """範例 6.5：V0 ＝（P_H ＋ 持有期股利）÷（1＋k_e）；交易成本不進 V0。"""
    return (p_h + DIVIDEND) / (1.0 + ke)


P_H = {k: _p_h(*SCEN[k]) for k in ORDER}
V0 = {k: _v0(P_H[k]) for k in ORDER}
R_PRICE = {k: vm.price_return(p_end=P_H[k], p_entry=P0) for k in ORDER}
R_H = {k: vm.scenario_return(p_end=P_H[k], dividend=DIVIDEND, p_entry=P0, cost=COST) for k in ORDER}
R_LIST = [R_PRICE[k] for k in ORDER]
E_V0 = vm.expected_value(probabilities=PROBS["A"], values=[V0[k] for k in ORDER])
E_R_H = vm.expected_value(probabilities=PROBS["A"], values=[R_H[k] for k in ORDER])


def _reverse_revenue() -> vm.ParameterSolveResult:
    """固定本益比 17x、淨利率 48%，反解（EPS × 本益比 ＋ D_H）÷（1＋k_e）＝ P0 的出場年營收（十億元）。"""
    return vm.solve_scalar_parameter(lambda rev: _v0(_p_h(rev, 0.48, UNREVALUED_PE)) / P0 - 1.0, 4000.0, 10000.0, samples=33)


def _reverse_pe() -> vm.ParameterSolveResult:
    """固定營收 6.8 兆、淨利率 48%，反解（EPS × 本益比 ＋ D_H）÷（1＋k_e）＝ P0 的出場本益比。"""
    return vm.solve_scalar_parameter(lambda pe: _v0(_p_h(6800.0, 0.48, pe)) / P0 - 1.0, 10.0, 35.0, samples=33)


REV_SOLVE = _reverse_revenue()
PE_SOLVE = _reverse_pe()

# ---- 解析工具 ----
# 黏在識別字後面的數字（V0_base 的 0、P0、FY2029）不是數值
_NUM = re.compile(r"(?<![A-Za-z_\d.])[−\-+]?\d[\d,]*(?:\.\d+)?")


def _numbers(text: str) -> list[tuple[float, int]]:
    out = []
    for m in _NUM.finditer(text.replace("**", "")):
        raw = m.group()
        neg = raw[0] in "−-"
        digits = raw.lstrip("−-+").replace(",", "")
        dec = len(digits.split(".")[1]) if "." in digits else 0
        out.append((-float(digits) if neg else float(digits), dec))
    return out


def _shown_equals(shown: tuple[float, int], value: float) -> bool:
    v, d = shown
    return math.isclose(v, round(value, d), abs_tol=10 ** -(d + 6))


def _assert_shown(text: str, value: float, index: int = 0) -> None:
    nums = _numbers(text)
    assert len(nums) > index, f"找不到數字：{text!r}"
    v, d = nums[index]
    assert _shown_equals(nums[index], value), f"{text!r} 印 {v}，重算 {value:.6f} 四捨五入到 {d} 位應為 {round(value, d)}"


def _cells(line: str) -> list[str]:
    return [c.strip() for c in re.split(r"(?<!\\)\|", line.strip())[1:-1]]


def _table(marker: str) -> dict[str, list[str]]:
    """回傳表頭含 marker 的表格：第一欄（去掉粗體）→ 該列各欄。"""
    heads = [i for i, ln in enumerate(LINES) if ln.startswith("|") and marker in ln]
    assert len(heads) == 1, f"表頭 {marker!r} 應恰好一張，找到 {len(heads)}"
    rows: dict[str, list[str]] = {}
    for ln in LINES[heads[0] + 2:]:
        if not ln.startswith("|"):
            break
        cells = _cells(ln)
        rows[cells[0].replace("**", "")] = cells
    return rows


def _line(marker: str) -> str:
    hits = [ln for ln in LINES if marker in ln]
    assert len(hits) == 1, f"含 {marker!r} 的行應恰好一行，找到 {len(hits)}"
    return hits[0]


# =====================================================================
# 6.2 EPS 與 P_H
# =====================================================================
@pytest.mark.parametrize("k", ORDER)
def test_cycle_normalized_eps(k: str) -> None:
    _assert_shown(_table("常態化 EPS（NT$）")[k][4], _eps(SCEN[k][0], SCEN[k][1]))


@pytest.mark.parametrize("k", ORDER)
def test_cycle_normalized_p_h(k: str) -> None:
    _assert_shown(_table("常態化 EPS（NT$）")[k][5], P_H[k])


# =====================================================================
# 6.5 V0、P_H、R_H、E[V0]、E[R_H] 與 k_e
# =====================================================================
@pytest.mark.parametrize("k", ORDER)
def test_three_outputs_table(k: str) -> None:
    row = _table("`V0_i`（每股，NT$）")[k]
    _assert_shown(row[1], V0[k])
    _assert_shown(row[2], P_H[k])
    _assert_shown(row[5], R_H[k] * 100)


def test_expected_v0_in_three_outputs_table() -> None:
    _assert_shown(_table("`V0_i`（每股，NT$）")["`E[V0]`"][1], E_V0)


def test_expected_total_return_in_three_outputs_table() -> None:
    _assert_shown(_table("`V0_i`（每股，NT$）")["`E[R_H]`（配置 A）"][5], E_R_H * 100)


def test_cost_of_equity_line() -> None:
    _assert_shown(_line("股權成本 `k_e`："), KE * 100)


def test_v0_base_gap_quote() -> None:
    line = _line("**`V0_base` 為 NT$")
    _assert_shown(line, V0["基準"], 0)
    _assert_shown(line, V0["基準"] / P0 * 100 - 100, 2)


# =====================================================================
# 6.6 R/R 與 6.7 價差報酬、示範機率
# =====================================================================
@pytest.mark.parametrize(("name", "up"), [("牛／熊", "牛"), ("基準／熊", "基準")])
def test_reward_risk_table(name: str, up: str) -> None:
    row = _table("分子（上檔 `P_H − P0`）")[name]
    _assert_shown(row[1], P_H[up] - P0)
    _assert_shown(row[2], P0 - P_H["熊"])
    _assert_shown(row[3], vm.reward_risk(p_upside=P_H[up], p_entry=P0, p_downside=P_H["熊"]))


@pytest.mark.parametrize("k", ORDER)
def test_price_return_table(k: str) -> None:
    row = _table("對照：含股利與成本的 `R_H,i`")[k]
    _assert_shown(row[1], P_H[k])
    _assert_shown(row[2], R_PRICE[k] * 100)
    _assert_shown(row[3], R_H[k] * 100)


@pytest.mark.parametrize("cfg", ["A", "B", "C"])
def test_probability_configs(cfg: str) -> None:
    row = _table("| 配置 | 機率性質 |")[cfg]
    _assert_shown(row[5], vm.expected_value(probabilities=PROBS[cfg], values=R_LIST) * 100)


def test_config_a_contributions() -> None:
    line = _line("各情境對加權報酬的貢獻")
    nums = _numbers(line)
    contrib = [p * r * 100 for p, r in zip(PROBS["A"], R_LIST, strict=True)]
    assert _shown_equals(nums[-3], contrib[2]) and _shown_equals(nums[-2], contrib[1]) and _shown_equals(nums[-1], contrib[0]), line


def test_breakeven_row() -> None:
    p_bear = vm.breakeven_bear_probability(r_bear=R_LIST[0], r_base=R_LIST[1], r_bull=R_LIST[2], p_base=0.5)
    cell = _table("| 測試 | 條件 | 結果 |")["損益兩平"][2]
    _assert_shown(cell, p_bear * 100, 0)
    _assert_shown(cell, (0.5 - p_bear) * 100, 1)


def test_stress_adverse_probability() -> None:
    cell = _table("| 測試 | 條件 | 結果 |")["不利機率移動"][2]
    _assert_shown(cell, vm.expected_value(probabilities=STRESS_PROBS, values=R_LIST) * 100)


def test_stress_bear_multiple_shrink() -> None:
    row = _table("| 測試 | 條件 | 結果 |")["再疊加價格情境縮水"]
    shrunk = _p_h(6000.0, 0.44, STRESS_BEAR_PE)
    nums = _numbers(row[1])
    assert _shown_equals(nums[-1], shrunk), row[1]
    r_shrunk = vm.price_return(p_end=shrunk, p_entry=P0)
    _assert_shown(row[2], vm.expected_value(probabilities=STRESS_PROBS, values=[r_shrunk, R_LIST[1], R_LIST[2]]) * 100)


# =====================================================================
# 第七章 敏感度
# =====================================================================
_FACTORS = [0.8, 0.9, 1.0, 1.1, 1.2]
_BASE = P_H["基準"]


def _sens_row(name: str) -> list[float]:
    if name == "出場年股數（稀釋）":
        return [_p_h(6800.0, 0.48, 22.0, SHARES_BN * f) for f in _FACTORS]
    if name == "`V0` 折現率 `k_e`":
        return [_v0(_BASE, KE * f) for f in _FACTORS]
    return [_BASE * f for f in _FACTORS]


@pytest.mark.parametrize("name", ["出場年營收", "出場年淨利率", "出場本益比", "出場年股數（稀釋）", "`V0` 折現率 `k_e`"])
def test_sensitivity_matrix_row(name: str) -> None:
    row = _table("| 假設 | −20% | −10% | 基準 | +10% | +20% |")[name]
    for cell, value in zip(row[1:6], _sens_row(name), strict=True):
        _assert_shown(cell, value)


def test_sensitivity_probability_row() -> None:
    row = _table("| 假設 | −20% | −10% | 基準 | +10% | +20% |")["情境機率（僅定義 ±10pp，配置 A 起點）"]
    _assert_shown(row[2], vm.expected_value(probabilities=[0.35, 0.50, 0.15], values=R_LIST) * 100)
    _assert_shown(row[4], vm.expected_value(probabilities=[0.15, 0.50, 0.35], values=R_LIST) * 100)


@pytest.mark.parametrize("name", ["出場年營收", "出場年股數（稀釋）", "`V0` 折現率 `k_e`"])
def test_sensitivity_ranking_swing(name: str) -> None:
    row = _table("絕對擺幅")[name]
    vals = _sens_row(name)
    swing = abs(vals[-1] - vals[0])
    base = vals[2]
    _assert_shown(row[1], swing / base / 0.4)
    _assert_shown(row[2], swing)


def test_sensitivity_ranking_order() -> None:
    rows = _table("絕對擺幅")
    swings = {n: abs(_sens_row(n)[-1] - _sens_row(n)[0]) for n in rows}
    for name, cells in rows.items():
        expected = 1 + sum(1 for s in swings.values() if s > swings[name] + 1e-9)
        assert _numbers(cells[4])[0][0] == expected, f"{name} 排序印 {cells[4]}，應為 {expected}"


def test_shares_by_multiple_matrix() -> None:
    rows = _table("| 出場年股數變動 | 出場本益比 | 每股價值 |")
    _assert_shown(rows["−20%"][2], _p_h(6800.0, 0.48, 22.0, SHARES_BN * 0.8))
    _assert_shown(rows["+20%"][2], _p_h(6800.0, 0.48, 22.0, SHARES_BN * 1.2))


# =====================================================================
# 價格隱含預期（V0 ＝ P0）
# =====================================================================
def test_reverse_solver_status() -> None:
    assert REV_SOLVE.status == "single_candidate" and REV_SOLVE.value is not None
    assert PE_SOLVE.status == "single_candidate" and PE_SOLVE.value is not None


def test_reverse_revenue_line() -> None:
    assert REV_SOLVE.value is not None
    line = _line("解出隱含出場年營收")
    assert "`single_candidate`" in line, line
    _assert_shown(line.split("解出隱含出場年營收")[1], REV_SOLVE.value / 1000)


def test_reverse_pe_line() -> None:
    assert PE_SOLVE.value is not None
    line = _line("解出隱含出場本益比")
    assert "`single_candidate`" in line, line
    _assert_shown(line.split("解出隱含出場本益比")[1], PE_SOLVE.value)


@pytest.mark.parametrize("marker", ["label: 核心價格隱含要求", "| 現價隱含的出場條件 |", "| 3 | 現價已隱含"])
def test_reverse_results_quoted_consistently(marker: str) -> None:
    assert REV_SOLVE.value is not None and PE_SOLVE.value is not None
    nums = _numbers(_line(marker))
    assert any(_shown_equals(n, PE_SOLVE.value) and n[1] == 1 for n in nums), marker
    assert any(_shown_equals(n, REV_SOLVE.value / 1000) and n[1] == 2 for n in nums), marker


def test_feasibility_demand_gap() -> None:
    assert REV_SOLVE.value is not None
    line = _line("  - 需求：")
    _assert_shown(line.split("較基準情境高")[1], (REV_SOLVE.value / 6800.0 - 1) * 100)


def test_divergence_pe_gap() -> None:
    """3.3 的分歧大小＝基準本益比 ÷ 價格隱含本益比 − 1。"""
    assert PE_SOLVE.value is not None
    cell = _table("| 命題 ID | 變數／期間 |")["T1"][5]
    _assert_shown(cell.split("高約")[1], (SCEN["基準"][2] / PE_SOLVE.value - 1) * 100)


def test_divergence_and_v0_gap_are_not_identical() -> None:
    """V0 計入股利後，本益比分歧與 V0 缺口接近但不再恆等；報告不得再寫成恆等。"""
    assert PE_SOLVE.value is not None
    gap_pe = SCEN["基準"][2] / PE_SOLVE.value - 1
    gap_v0 = V0["基準"] / P0 - 1
    assert abs(gap_pe - gap_v0) > 1e-4
    assert "恆等" not in TEXT
    line = _line("- 這個差距與 `V0_base` 較現價的差距")
    _assert_shown(line.split("本益比分歧")[1], gap_pe * 100)
    _assert_shown(line.split("`V0` 缺口")[1], gap_v0 * 100)


_STALE = ["27x", "8.7 兆", "21.2x", "8.49 兆", "24.8%", "2,540.45", "1,681.18", "3,495.38", "2,564.36", "2,564.37", "1,681–3,495"]


@pytest.mark.parametrize("stale", _STALE)
def test_no_stale_values_remain(stale: str) -> None:
    assert stale not in TEXT


def test_no_stale_three_point_seven_percent() -> None:
    assert not re.search(r"(?<![\d.])3\.7%", TEXT)


# =====================================================================
# KPI、TL;DR 與監控儀表板引用的數字
# =====================================================================
def test_kpi_v0_range() -> None:
    nums = _numbers(_line("label: 內在價值區間 V0").split("value:")[1])
    assert _shown_equals(nums[0], V0["熊"]) and _shown_equals(nums[1], V0["牛"])


def test_kpi_expected_total_return() -> None:
    _assert_shown(_line("label: \"指定持有期成本後預期報酬 E[R_H]\"").split("value:")[1], E_R_H * 100)


def test_kpi_bear_total_return() -> None:
    _assert_shown(_line("label: 熊情境持有期損失").split("value:")[1], R_H["熊"] * 100)


def test_tldr_v0_base() -> None:
    _assert_shown(_line("| `V0_base` | NT$"), V0["基準"])
    _assert_shown(_line("| 與現價的差距 |"), V0["基準"] / P0 * 100 - 100)


def test_dashboard_expected_v0_and_bear_v0() -> None:
    row = _table("| 命題 ID／KPI | 層級 |")["股價 vs 三情境區間與 `E[V0]`"]
    _assert_shown(row[4], E_V0)
    _assert_shown(row[5], V0["熊"])


def test_consensus_implied_multiple() -> None:
    cell = _table("| 命題 ID | 變數／期間 |")["T1"][2]
    _assert_shown(cell.split("隱含約")[1], 2680.0 / _eps(6800.0, 0.48))


# =====================================================================
# 收斂係數敏感度：P_H(c) ＝ P0 ＋ c ×（P_H − P0）
# =====================================================================
@pytest.mark.parametrize("c", [0.50, 0.75, 1.00])
def test_convergence_coefficient_table(c: float) -> None:
    row = _table("| 收斂係數 `c` |")[f"{round(c * 100)}%"]
    ph_c = {k: P0 + c * (P_H[k] - P0) for k in ORDER}
    for cell, k in zip(row[1:4], ORDER, strict=True):
        _assert_shown(cell, ph_c[k])
    r_c = [vm.price_return(p_end=ph_c[k], p_entry=P0) for k in ORDER]
    _assert_shown(row[4], vm.expected_value(probabilities=PROBS["A"], values=r_c) * 100)
    _assert_shown(row[5], vm.reward_risk(p_upside=ph_c["牛"], p_entry=P0, p_downside=ph_c["熊"]))
    _assert_shown(row[6], vm.reward_risk(p_upside=ph_c["基準"], p_entry=P0, p_downside=ph_c["熊"]))


def test_v0_formula_includes_dividend() -> None:
    line = _line("- 折現公式：")
    assert "D_H" in line and "P_H_i" in line, line
