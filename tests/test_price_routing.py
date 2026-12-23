"""結構測試：price-routing 的台股來源順序、選配工具的偵測方式與來源揭露。"""

from __future__ import annotations

import re
import unittest
from pathlib import Path

PLUGIN = Path(__file__).resolve().parent.parent / "plugins" / "research-report-kit"
SKILL = PLUGIN / "skills" / "price-routing" / "SKILL.md"
TOOL_PATH = ".claude/skills/toolbox/tools/finmind-fetch/finmind_fetch.py"


def section(text: str, heading: str) -> str:
    """取出標題到下一個同級或更高級標題之間的內容。"""
    level = len(heading) - len(heading.lstrip("#"))
    body = text.partition(f"\n{heading}\n")[2]
    return re.split(rf"^#{{1,{level}}} ", body, maxsplit=1, flags=re.MULTILINE)[0]


class TestPriceRouting(unittest.TestCase):
    def setUp(self) -> None:
        self.text = SKILL.read_text(encoding="utf-8")

    def test_taiwan_source_order(self) -> None:
        body = section(self.text, "### 台股（`market: TW`）")
        order = re.findall(r"^\d\. (finmind-fetch|台股資料源 MCP|券商 MCP|yfinance)", body, re.MULTILINE)
        self.assertEqual(order, ["finmind-fetch", "台股資料源 MCP", "券商 MCP", "yfinance"])

    def test_us_route_is_unchanged_and_excludes_finmind_fetch(self) -> None:
        body = section(self.text, "### 美股（`market: US`）")
        self.assertIn("券商／美股行情 MCP 可用？", body)
        self.assertIn("fallback yfinance", body)
        self.assertNotIn("finmind", body.partition("```text")[2].lower())
        self.assertIn("在本路由只用於台股", body)

    def test_finmind_fetch_is_detected_by_home_relative_file(self) -> None:
        self.assertIn(f"`~/{TOOL_PATH}` 存在", self.text)
        self.assertIn(f'uv run "$HOME/{TOOL_PATH}"', self.text)

    def test_lower_tier_source_must_be_disclosed(self) -> None:
        body = section(self.text, "## 告知原則")
        for word in ("第 2 級以下", "寫明實際來源", "報告"):
            self.assertIn(word, body)

    def test_plugin_has_no_machine_specific_path(self) -> None:
        for path in PLUGIN.rglob("*.md"):
            with self.subTest(path.name):
                self.assertNotRegex(path.read_text(encoding="utf-8"), r"[A-Za-z]:[\\/]Users[\\/]\w|/home/\w+/|/mnt/[a-z]/")


if __name__ == "__main__":
    unittest.main()
