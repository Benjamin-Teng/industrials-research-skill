"""報告 schema 與實際輸出行為的驗收測試。

spec v1.3.0 第 9.2 節要求：新增檢查「不得只比對關鍵字，須涵蓋數值、反解狀態、
schema 時點與實際報告輸出的行為」。數值與反解狀態由 ``test_valuation_math.py`` 守護；
本檔負責另外兩類：

* **schema 時點**——四份模板與範例的 front matter 依 ``methodology_version`` 分流：
  估值方法論帶齊 expectations-v1 欄位，Layer 1 帶齊自己的欄位，且不帶估值欄位。
* **實際報告輸出的行為**——範例報告引用的數字，必須與 ``valuation_math`` 由同一組
  輸入實際算出來的值一致；模板不得殘留已退役的指令；表格不得超過七欄。
"""

from __future__ import annotations

import importlib.util
import re
import sys
import unittest
from pathlib import Path
from types import ModuleType
from typing import ClassVar

import yaml

ROOT = Path(__file__).resolve().parents[1]
PLUGIN = ROOT / "plugins" / "research-report-kit"
TEMPLATES = PLUGIN / "skills" / "research-report-output" / "templates"
SAMPLE = PLUGIN / "examples" / "sample-report.md"
SCRIPTS = PLUGIN / "skills" / "equity-valuation-discipline" / "scripts"
REFERENCES = PLUGIN / "skills" / "equity-valuation-discipline" / "references"
VALUATION_SKILL = PLUGIN / "skills" / "equity-valuation-discipline" / "SKILL.md"
OUTPUT_SKILL = PLUGIN / "skills" / "research-report-output" / "SKILL.md"
LOCALIZATION = PLUGIN / "skills" / "research-report-output" / "references" / "market-localization.md"

# 上層目錄含連字號，不是合法 package 名稱；沿用 test_valuation_math.py 的載入方式。
_spec = importlib.util.spec_from_file_location("valuation_math", SCRIPTS / "valuation_math.py")
assert _spec is not None and _spec.loader is not None
vm: ModuleType = importlib.util.module_from_spec(_spec)
sys.modules["valuation_math"] = vm
_spec.loader.exec_module(vm)

METHODOLOGY_VERSION = "expectations-v1"

#: 每份報告的 front matter 都必須帶的 expectations-v1 欄位。
REQUIRED_FIELDS = (
    "methodology_version",
    "research_question",
    "as_of",
    "strategy_type",
    "holding_horizon_months",
    "forecast_horizon_years",
    "valuation_methods",
    "expectations_status",
    "decision_status",
    "decision_policy_source",
)

LAYER1_METHODOLOGY = "business-industry-v1"

#: Layer 1（企業與產業研究）報告的 front matter 必填欄位。
LAYER1_REQUIRED_FIELDS = (
    "title", "subtitle", "type", "market", "ticker", "version", "date", "author",
    "framework", "methodology_version", "research_question", "as_of", "disclaimer", "kpi",
)

#: Layer 1 報告不得出現的估值欄位。
LAYER1_FORBIDDEN_FIELDS = (
    "strategy_type", "holding_horizon_months", "forecast_horizon_years", "valuation_methods",
    "expectations_status", "decision_status", "decision_policy_source", "edge_status",
    "rating", "price_asof",
)


def is_layer1(meta: dict) -> bool:
    return meta.get("methodology_version") == LAYER1_METHODOLOGY


ENUMS = {
    "strategy_type": {"fundamental", "catalyst", "monitoring", "unknown"},
    "expectations_status": {"supported", "insufficient", "no_material_gap"},
    "decision_status": {"actionable_candidate", "watch", "avoid"},
    "edge_status": {"hypothesis_only", "evidence_supported", "validated_with_limits", None},
}

#: 已退役、不得再以「有效指令」形式出現的規則。
#: value 是允許出現的語境（退役說明），命中這些字樣的行不算違規。
RETIRED_PATTERNS = {
    r"安全邊際\s*[＝=]": "退役|不再|取消|已改",
    r"EV\s*×\s*\(\s*1\s*[−-]\s*安全邊際\s*\)": "退役|不再|取消",
    r"逾期預設動作": "退役|不再|取消",
    r"min\(.*Kelly": "退役|不再|取消",
    r"衍生\s*P/NOPAT": "退役|不再|取消|不是",
    r"基礎折讓": "退役|不再|取消",
    # 退役表 2.2「財務品質警示只能調機率」的各種寫法；後果要進情境，機率才進權重
    r"只(?:能|准)?調機率": "舊|退役|取代|不得只|未只|後果進情境",
    r"由\**情境機率\**承接": "舊|退役",
    r"情境機率\**表達": "舊|退役",
    r"不得再砍營收": "舊|退役",
    r"反映(?:在|於).{0,12}情境機率": "舊|退役",
    r"只以.{0,8}權重表達": "舊|退役",
}

MARKDOWN_FILES = sorted(PLUGIN.rglob("*.md"))


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def front_matter(path: Path) -> dict:
    text = read(path)
    match = re.match(r"^---\n(.*?)\n---\n", text, re.DOTALL)
    assert match, f"{path.name} 缺少 front matter"
    return yaml.safe_load(match.group(1)) or {}


def report_files() -> list[Path]:
    return sorted(TEMPLATES.glob("*.md")) + [SAMPLE]


def section(text: str, heading: str) -> str:
    """回傳 ``heading`` 那一行之後、到下一個同級或更高級標題之前的內容。"""
    lines = text.splitlines()
    start = lines.index(heading)
    level = len(heading) - len(heading.lstrip("#"))
    for end in range(start + 1, len(lines)):
        stripped = lines[end].lstrip()
        if stripped.startswith("#") and len(stripped) - len(stripped.lstrip("#")) <= level:
            return "\n".join(lines[start + 1 : end])
    return "\n".join(lines[start + 1 :])


def table_rows(text: str) -> list[list[str]]:
    """抽出 Markdown 表格的每一列（含表頭，略過分隔列），各格去除前後空白。"""
    rows: list[list[str]] = []
    for line in text.splitlines():
        stripped = line.strip()
        if not (stripped.startswith("|") and stripped.endswith("|")):
            continue
        cells = [cell.strip() for cell in stripped[1:-1].split("|")]
        if all(re.fullmatch(r":?-{3,}:?", cell) for cell in cells):
            continue
        rows.append(cells)
    return rows


class TestFrontMatterSchema(unittest.TestCase):
    """schema 時點：欄位齊備、列舉值合法、持有期與預測期分開。"""

    def test_every_report_declares_required_fields(self) -> None:
        for path in report_files():
            with self.subTest(path.name):
                meta = front_matter(path)
                required = LAYER1_REQUIRED_FIELDS if is_layer1(meta) else REQUIRED_FIELDS
                missing = [f for f in required if f not in meta]
                self.assertEqual(missing, [], f"{path.name} 缺欄位：{missing}")

    def test_methodology_version_is_pinned_and_separate_from_report_version(self) -> None:
        for path in report_files():
            with self.subTest(path.name):
                meta = front_matter(path)
                self.assertIn(meta["methodology_version"], (METHODOLOGY_VERSION, LAYER1_METHODOLOGY))
                # 報告版本與方法論版本是兩個欄位，不得互相取代
                self.assertIn("version", meta)
                self.assertNotEqual(meta["version"], meta["methodology_version"])

    def test_horizon_fields_are_two_independent_fields(self) -> None:
        """持有期 ≠ 預測期：兩者必須各自存在，缺一即違反 FR-01。Layer 1 不帶這兩欄。"""
        for path in report_files():
            with self.subTest(path.name):
                meta = front_matter(path)
                if is_layer1(meta):
                    continue
                self.assertIn("holding_horizon_months", meta)
                self.assertIn("forecast_horizon_years", meta)

    def test_layer1_template_is_layer1(self) -> None:
        meta = front_matter(TEMPLATES / "D-business-industry.md")
        self.assertEqual(meta["methodology_version"], LAYER1_METHODOLOGY)
        self.assertEqual(meta["type"], "企業與產業研究")

    def test_valuation_reports_stay_on_valuation_methodology(self) -> None:
        names = ("A-single-stock.md", "B-industry-supplychain.md", "C-rotation-weekly.md")
        for path in [*(TEMPLATES / n for n in names), SAMPLE]:
            with self.subTest(path.name):
                self.assertEqual(front_matter(path)["methodology_version"], METHODOLOGY_VERSION)

    def test_layer1_reports_carry_no_valuation_fields(self) -> None:
        for path in report_files():
            with self.subTest(path.name):
                meta = front_matter(path)
                if is_layer1(meta):
                    self.assertEqual([f for f in LAYER1_FORBIDDEN_FIELDS if f in meta], [])

    def test_layer1_disclaimer_omits_valuation_and_market_data(self) -> None:
        text = front_matter(TEMPLATES / "D-business-industry.md")["disclaimer"]
        for word in ("估值", "市場數據", "基準日"):
            self.assertNotIn(word, text)

    def test_enum_fields_use_declared_values(self) -> None:
        for path in report_files():
            meta = front_matter(path)
            for field, allowed in ENUMS.items():
                if field not in meta:
                    continue
                value = meta[field]
                if isinstance(value, str) and value.startswith("〈"):
                    continue  # 模板佔位符
                with self.subTest(f"{path.name}:{field}"):
                    self.assertIn(value, allowed)

    def test_kpi_cards_between_three_and_five(self) -> None:
        for path in report_files():
            with self.subTest(path.name):
                kpi = front_matter(path).get("kpi") or []
                self.assertGreaterEqual(len(kpi), 3)
                self.assertLessEqual(len(kpi), 5)


class TestSampleReportMatchesComputedValues(unittest.TestCase):
    """實際報告輸出的行為：範例引用的數字須與模組實算值一致。

    這不是關鍵字比對——右側的期望值全部由 ``valuation_math`` 從同一組輸入現算，
    改了公式或改了範例任一邊，測試都會紅。
    """

    # expectations-and-decisions.md 第 14 節的固定示範輸入
    ENTRY = 2450.0
    SHARES_BN = 25.932
    SCENARIOS: ClassVar[dict[str, tuple[float, float, float]]] = {  # 名稱 -> (營收十億元, 淨利率, 本益比)
        "bear": (6000.0, 0.44, 18.0),
        "base": (6800.0, 0.48, 22.0),
        "bull": (7600.0, 0.50, 26.0),
    }

    @classmethod
    def setUpClass(cls) -> None:
        cls.text = read(SAMPLE)
        cls.prices = {
            name: revenue * margin / cls.SHARES_BN * pe
            for name, (revenue, margin, pe) in cls.SCENARIOS.items()
        }
        cls.returns = {
            name: vm.price_return(price, cls.ENTRY) for name, price in cls.prices.items()
        }

    #: 抓出文中所有數字（含千分位與小數），供容差比對用。
    NUMBER_RE: ClassVar[re.Pattern[str]] = re.compile(r"\d[\d,]*(?:\.\d+)?")

    def assert_number_present(self, value: float, digits: int, msg: str) -> None:
        """範例中必須有一個數字，與實算值在該顯示位數的容差內相符。

        不比對字串格式——文件寫 ``3,809.96`` 或 ``3,810`` 都算通過，只要數值對得上。
        這樣測試綁的是「數字正確」而不是「排版寫法」。
        """
        target = abs(value)
        tolerance = max(0.5 * 10 ** -digits, abs(target) * 1e-6)
        for token in self.NUMBER_RE.findall(self.text):
            try:
                candidate = float(token.replace(",", ""))
            except ValueError:  # pragma: no cover - 正規表示式已限制格式
                continue
            if abs(candidate - target) <= tolerance:
                return
        self.fail(f"{msg}：範例中找不到與 {target:,.{digits}f} 相符的數字（容差 {tolerance:g}）")

    def test_scenario_prices_match_recomputed_values(self) -> None:
        for name, price in self.prices.items():
            with self.subTest(name):
                self.assert_number_present(price, 0, f"{name} 期末價格")

    def test_price_returns_match_recomputed_values(self) -> None:
        for name, ret in self.returns.items():
            with self.subTest(name):
                self.assert_number_present(ret * 100, 2, f"{name} 價差報酬")

    def test_both_reward_risk_ratios_are_reported(self) -> None:
        """FR-15：牛/熊與基準/熊兩種都要列，不得只挑最大值。"""
        rr_bull = vm.reward_risk(self.prices["bull"], self.ENTRY, self.prices["bear"])
        rr_base = vm.reward_risk(self.prices["base"], self.ENTRY, self.prices["bear"])
        assert rr_bull is not None and rr_base is not None
        self.assert_number_present(rr_bull, 2, "牛/熊 R/R")
        self.assert_number_present(rr_base, 2, "基準/熊 R/R")

    def test_three_illustrative_probability_sets_are_reported(self) -> None:
        """FR-16：至少三組機率，涵蓋正期望、近損益兩平、負期望。"""
        configs = [(0.25, 0.50, 0.25), (0.45, 0.45, 0.10), (0.50, 0.40, 0.10)]
        expectations = []
        for p_bear, p_base, p_bull in configs:
            value = vm.expected_value(
                [p_bear, p_base, p_bull],
                [self.returns["bear"], self.returns["base"], self.returns["bull"]],
            )
            expectations.append(value)
            self.assert_number_present(value * 100, 2, "期望價差報酬")

        self.assertGreater(expectations[0], 0, "第一組應為正期望")
        self.assertLess(abs(expectations[1]), 0.01, "第二組應接近損益兩平")
        self.assertLess(expectations[2], 0, "第三組應為負期望")

    def test_probability_source_is_labelled_illustrative(self) -> None:
        """合成案例不得宣稱已驗證的 edge。"""
        self.assertIn("illustrative", self.text)
        self.assertIn("hypothesis_only", self.text)

    def test_holding_period_return_is_not_derived_from_intrinsic_value(self) -> None:
        """FR-07：禁止把 V0/P0 − 1 稱為持有期報酬。"""
        forbidden = re.compile(r"V0\s*/\s*P0\s*[−-]\s*1\s*[＝=]?\s*(持有期|預期)報酬")
        self.assertIsNone(forbidden.search(self.text))


class TestRetiredRulesAreNotActiveInstructions(unittest.TestCase):
    """已退役的規則只能以「退役說明」出現，不得留為有效指令。

    ``CHANGELOG.md`` 不在掃描範圍——變更紀錄的「移除」段本來就要逐條列出被拿掉的
    規則原文，那是歷史紀錄而非有效指令。
    """

    def test_no_retired_rule_survives_as_instruction(self) -> None:
        offenders: list[str] = []
        for path in MARKDOWN_FILES:
            if path.name == "CHANGELOG.md":
                continue
            for lineno, line in enumerate(read(path).splitlines(), 1):
                for pattern, allowed_context in RETIRED_PATTERNS.items():
                    if re.search(pattern, line) and not re.search(allowed_context, line):
                        offenders.append(f"{path.relative_to(PLUGIN)}:{lineno}  {line.strip()[:80]}")
        self.assertEqual(offenders, [], "退役規則仍以有效指令形式存在：\n" + "\n".join(offenders))


_UNESCAPED_PIPE = re.compile(r"(?<!\\)\|")
_DELIMITER_CELL = re.compile(r":?-+:?")
_FENCE_LINE = re.compile(r"^ {0,3}(`{3,}|~{3,})")


def _table_cells(line: str) -> list[str]:
    """依 GFM 切儲存格：只在未跳脫的 `|` 切（code span 裡的 `\\|` 也不切），去掉頭尾的管線。"""
    body = line.strip()
    body = body.removeprefix("|")
    if body.endswith("|") and not body.endswith("\\|"):
        body = body[:-1]
    return [cell.strip() for cell in _UNESCAPED_PIPE.split(body)]


def table_column_counts(text: str) -> list[tuple[int, int]]:
    """回傳每張 GFM 表格每一列的 (行號, 欄數)，含表頭與分隔列；略過 fenced code。

    表格的辨識跟 GFM 一樣看「表頭列＋分隔列」，所以頭尾沒有 `|` 的表格也抓得到；
    表格延續到空行或不含 `|` 的行為止。
    """
    lines = text.splitlines()
    counts: list[tuple[int, int]] = []
    fence: str | None = None
    i = 0
    while i < len(lines):
        line = lines[i]
        opener = _FENCE_LINE.match(line)
        if fence is not None:
            if opener and line.strip().startswith(fence) and set(line.strip()) == {fence[0]}:
                fence = None
            i += 1
            continue
        if opener:
            fence = opener.group(1)
            i += 1
            continue
        if i + 1 < len(lines) and _UNESCAPED_PIPE.search(line) and _UNESCAPED_PIPE.search(lines[i + 1]):
            delimiter = _table_cells(lines[i + 1])
            if all(_DELIMITER_CELL.fullmatch(c) for c in delimiter) and len(delimiter) == len(_table_cells(line)):
                j = i
                while j < len(lines) and lines[j].strip() and _UNESCAPED_PIPE.search(lines[j]):
                    counts.append((j + 1, len(_table_cells(lines[j]))))
                    j += 1
                i = j
                continue
        i += 1
    return counts


class TestTableWidth(unittest.TestCase):
    """PDF 版面上限：表格欄數不得超過 7，超過須拆表。"""

    def test_no_table_exceeds_seven_columns(self) -> None:
        offenders: list[str] = []
        for path in MARKDOWN_FILES:
            for lineno, columns in table_column_counts(read(path)):
                if columns > 7:
                    offenders.append(f"{path.relative_to(PLUGIN)}:{lineno}  {columns} 欄")
        self.assertEqual(offenders, [], "表格超過 7 欄：\n" + "\n".join(offenders))

    def test_counter_catches_tables_without_outer_pipes(self) -> None:
        eight = " | ".join("abcdefgh")
        bare = f"{eight}\n" + " | ".join(["---"] * 8) + "\n" + " | ".join("12345678") + "\n"
        no_trailing = f"| {eight}\n|" + "|".join(["---"] * 8) + "\n| " + " | ".join("12345678") + "\n"
        self.assertEqual(table_column_counts(bare), [(1, 8), (2, 8), (3, 8)])
        self.assertEqual(table_column_counts(no_trailing), [(1, 8), (2, 8), (3, 8)])

    def test_counter_ignores_escaped_pipes_and_code_blocks(self) -> None:
        seven = "| a | b | c | d | e | `x\\|y` | g\\|h |\n|---|---|---|---|---|---|---|\n| 1 | 2 | 3 | 4 | 5 | 6 | 7 |\n"
        self.assertEqual(table_column_counts(seven), [(1, 7), (2, 7), (3, 7)])
        fenced = "```text\n| a | b | c | d | e | f | g | h |\n|---|---|---|---|---|---|---|---|\n```\n"
        self.assertEqual(table_column_counts(fenced), [])

    def test_counter_ends_table_at_blank_line_and_ignores_lone_pipe_lines(self) -> None:
        text = "| a | b |\n|---|---|\n| 1 | 2 |\n\n| x | y | z |\n文字 | 不是表格\n"
        self.assertEqual(table_column_counts(text), [(1, 2), (2, 2), (3, 2)])


class TestPreEntryMinimumCheck(unittest.TestCase):
    """建倉／加碼前的最低檢查，以及決策段對財務品質警示的逐項回應。

    最低檢查只是既有檢核項的子集，不得自帶門檻；這裡驗的是引用關係接得上、
    被否決的提案沒有回來，而不只是關鍵字在不在。
    """

    paths_text: ClassVar[str]
    check: ClassVar[str]
    quality_rules: ClassVar[dict[str, str]]
    localization: ClassVar[dict[str, list[str]]]

    @classmethod
    def setUpClass(cls) -> None:
        cls.paths_text = read(REFERENCES / "valuation-paths.md")
        cls.check = section(cls.paths_text, "### 5.2 建倉／加碼前的最低檢查")
        quality_table = table_rows(section(cls.paths_text, "### 5.1 檢核項與警示門檻"))
        cls.quality_rules = {row[0]: row[1] for row in quality_table[1:]}
        cls.localization = {row[0]: row for row in table_rows(read(LOCALIZATION))}

    def test_every_item_points_to_an_existing_definition(self) -> None:
        items = table_rows(self.check)[1:]
        self.assertEqual(len(items), 5)
        for _number, item, source in items:
            refs = re.findall(r"「([^」]+)」", source)
            self.assertTrue(refs, f"{item} 沒有標出處")
            known = self.quality_rules if source.startswith("5.1") else self.localization
            for ref in refs:
                self.assertIn(ref, known, f"{item} 引用的檢核項不存在：{ref}")

    def test_minimum_check_sets_no_threshold_of_its_own(self) -> None:
        # 比較符號、帶單位的數字或「逾 N」一出現，就是在出處之外另抄了一份門檻
        body = "\n".join(line.removeprefix("> ") for line in self.check.splitlines())
        found = re.findall(r"[<>≤≥]|\d+(?:\.\d+)?\s*(?:[×%]|倍|天|個月|年)|逾\s*\d", body)
        self.assertEqual(found, [])

    def test_missing_benchmark_is_marked_unchecked(self) -> None:
        # 比較基準取不到時若暫判警示，體質乾淨的公司會被誤報；暫判正常則會漏報
        clause = next(line for line in self.check.splitlines() if line.startswith("- 查不到的項目"))
        self.assertIn("未查", clause)
        self.assertRegex(clause, r"⛔.*暫判警示.*暫判正常")
        # 證據只有一家公司，依治理 4.1 只用於最低檢查；5.1 全表是否比照列在觀察區
        self.assertNotIn("暫判警示", section(self.paths_text, "### 5.1 檢核項與警示門檻"))
        governance = section(read(REFERENCES / "calibration-and-governance.md"), "### 4.5 觀察區")
        self.assertIn("5.1 全表", governance)

    def test_sample_keeps_illustrative_weights_illustrative(self) -> None:
        # 範例的權重是示範先驗；說成「發生機率已放進權重」會讓範例看似完成 FR-09
        sample = read(SAMPLE)
        offenders = [
            line[:60]
            for line in sample.splitlines()
            if re.search(r"發生(?:可能性|機率).{0,6}(?:放在|在|進).{0,10}權重", line)
            and not re.search(r"未另行估計|不代表", line)
        ]
        self.assertEqual(offenders, [])
        # 6.7 的每一組配置都必須是示範性質（SSOT 8.3）
        rows = table_rows(section(sample, "### 6.7 示範機率與期望價差報酬"))
        configs = [row for row in rows if re.fullmatch(r"[A-Z]", row[0])]
        self.assertEqual([row[0] for row in configs], ["A", "B", "C"])
        for row in configs:
            self.assertEqual(row[1], "`illustrative`", f"配置 {row[0]} 的機率性質不是 illustrative")
        # 機率面沒有可靠估計時，依 SSOT 8.4 以示範配置呈現，配置 A 的 E[R_H] 不作正式預期報酬
        response = next(line for line in sample.splitlines() if line.startswith("**財務品質警示的回應**"))
        self.assertIn("8.4", response)
        self.assertIn("不作正式預期報酬", response)

    def test_sample_normal_rows_carry_their_benchmarks(self) -> None:
        # 「正常」要有門檻所需的比較資料，缺了應標未查；否則缺資料會被當成安全訊號
        quality = section(read(SAMPLE), "## 五、財務品質")
        rows = {row[0].strip("*"): row for row in table_rows(quality)}
        # 槓桿列的四個子項各自要有同業與自身歷史兩種基準，不能只靠其中一項帶過
        leverage = rows["負債比／流動比／利息保障／到期結構"][1]
        for name in ("負債比", "流動比", "利息保障", "到期"):
            part = next(item for item in leverage.split("；") if name in item)
            self.assertIn("同業中位", part, f"{name} 缺同業比較")
            self.assertIn("自身 5 年均值", part, f"{name} 缺自身歷史比較")
        self.assertIn("營收", rows["承諾與或有事項"][1])
        response = next(line for line in read(SAMPLE).splitlines() if line.startswith("**財務品質警示的回應**"))
        if "沒有未查項目" in response:
            self.assertFalse([row[0] for row in rows.values() if "未查" in row[-1]])

    def test_unrated_company_still_gets_a_credit_assessment(self) -> None:
        # 「未取得評等」只說明沒有外部評等，信用風險仍要用其他訊號評估，取不到才標未查
        rule = next(line for line in self.check.splitlines() if "未取得評等" in line)
        clause = rule.split("未取得評等", 1)[1]
        for signal in ("利差", "借款利率", "未查"):
            self.assertIn(signal, clause)

    def test_financial_route_swaps_in_its_own_indicators(self) -> None:
        # 銀行與保險套一般企業的槓桿與資本強度沒有經濟意義；改看路由表為該路徑列出的指標
        route = next(row for row in table_rows(self.paths_text) if row[0] == "`financial_equity`")
        rule = next(line for line in self.check.splitlines() if line.startswith("- 走 `financial_equity`"))
        quick = next(row for row in self.check.splitlines() if row.startswith("> **建倉前最低檢查（金融業）**"))
        fields = [field.split("＿", 1)[0] for field in quick.split("：", 1)[1].split("。", 1)[0].split("｜")]
        self.assertIn("第 1、3 項", rule)
        self.assertIn("不適用", rule)
        for indicator in ("監理資本", "資產品質"):
            self.assertIn(indicator, rule)
            self.assertIn(indicator, route[-1])
            self.assertIn(indicator, fields)
        # 表外承諾、信用與質押對金融業同樣有意義，規則與快速格式都要保留
        self.assertIn("第 2 項照常", rule)
        for kept in ("承諾", "信用", "質押"):
            self.assertIn(kept, fields)

    def test_quick_format_lists_every_item(self) -> None:
        line = next(row for row in self.check.splitlines() if row.startswith("> **建倉前最低檢查**"))
        fields = line.split("：", 1)[1].split("。", 1)[0].split("｜")
        labels = [field.split("＿", 1)[0] for field in fields]
        items = [row[1] for row in table_rows(self.check)[1:]]
        self.assertEqual(len(labels), len(items))
        for label, item in zip(labels, items):
            self.assertIn(label, item, f"快速格式的「{label}」對不到表格同位置的「{item}」")

    def test_commitment_rule_keeps_the_total_measure(self) -> None:
        rule = self.quality_rules["承諾與或有事項"]
        self.assertIn("總額 > 一年營收", rule)
        self.assertNotIn("24 個月", rule)
        # 不採納的短窗口提案要留在治理文件，擋住同一提案再被提一次
        governance = section(read(REFERENCES / "calibration-and-governance.md"), "### 4.5 觀察區")
        self.assertRegex(governance, r"24 個月.*現值")

    def test_decision_section_answers_each_warning(self) -> None:
        rules = section(
            read(REFERENCES / "expectations-and-decisions.md"),
            "## 11. 決策：條件門檻，不設萬能分數（FR-10）",
        )
        template = section(read(TEMPLATES / "A-single-stock.md"), "## 十、Recommendations")
        self.assertIn("逐項回應", rules)
        self.assertIn("valuation-paths.md", rules)
        response = next(line for line in template.splitlines() if line.startswith("**財務品質警示的回應**"))
        # 模板與第 11 節同一口徑：同一傳導鏈的警示合併回應，避免機率重複計入；
        # 未查的項目要在決策段列為待補資料，並判斷是否構成核心資料缺失
        for text in (rules, response):
            for requirement in ("只記一次", "未查", "待補資料", "核心資料缺失"):
                self.assertIn(requirement, text)
        # 回應是揭露要求，不是另一道自動改寫 decision_status 的燈號 gate
        self.assertNotRegex(rules + template, r"紅燈|快篩")

    def test_us_pledge_source_matches_between_reference_and_template(self) -> None:
        governance_table = section(read(TEMPLATES / "A-single-stock.md"), "### 5.2 治理與籌碼面")
        template = {row[0]: row for row in table_rows(governance_table)}
        dashboard = next(
            line
            for line in read(TEMPLATES / "A-single-stock.md").splitlines()
            if line.startswith("| 【US】Form 4")
        )
        for cell in (self.localization["內部人訊號"][2], template["內部人"][2], dashboard):
            self.assertIn("質押", cell)
            self.assertIn("DEF 14A", cell)

    def test_report_tables_use_the_5_1_row_name(self) -> None:
        # 列名與 5.1 不同步時，深度報告會漏掉 5.1 有、模板沒有的子項（例如到期結構）
        name = "負債比／流動比／利息保障／到期結構"
        self.assertIn(name, self.quality_rules)
        for path in (TEMPLATES / "A-single-stock.md", SAMPLE):
            rows = {row[0] for row in table_rows(section(read(path), "## 五、財務品質"))}
            self.assertIn(name, rows, f"{path.name} 的財務品質表沒有與 5.1 同名的列")

    def test_entry_briefing_keeps_the_minimum_check(self) -> None:
        briefing = section(read(OUTPUT_SKILL), "### Briefing（摘要，≤3 頁）").splitlines()
        keep = next(line for line in briefing if line.startswith("**保留**"))
        drop = next(line for line in briefing if line.startswith("**刪去**"))
        self.assertIn("5.2", keep)
        self.assertIn("未查項目的處置", keep)
        self.assertIn("建倉前最低檢查", drop.split("⛔", 1)[1])

    def test_entry_requests_trigger_the_valuation_skill(self) -> None:
        description = front_matter(VALUATION_SKILL)["description"]
        for word in ("建倉", "加碼", "要不要買"):
            self.assertIn(word, description)


if __name__ == "__main__":
    unittest.main()
