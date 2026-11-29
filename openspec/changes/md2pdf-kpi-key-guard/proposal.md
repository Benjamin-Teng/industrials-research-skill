# Proposal

## Why

報告 front matter 的 KPI 卡用 YAML flow mapping 寫成 `{label: …, value: …, note: …}`。值沒加引號時，半形逗號後面的字會被當成另一個 key（例：`note: 合計 NT$1,234 億` 解析成 `note: 合計 NT$1` 加上多餘的 key `234 億`），`md2pdf.py` 照樣產出 PDF，首頁 KPI 卡只印前半句，沒有任何錯誤訊息。千分位金額與「10-K, Item 1A」這類出處寫法都很常見，屬於常規路徑會碰到的靜默錯誤（2026-11-28 工具鏈掃描實測重現）。模板端已改成一律加引號，但使用者自己寫的 KPI 卡仍會踩到，產檔器要擋下來。

## What Changes

- `md2pdf.py` 讀完 front matter 後檢查 `kpi`：必須是清單、每張卡必須是 key: value 對照表、key 只能是 `label`、`value`、`note`、`tone`。
- 違反時停止產檔，錯誤訊息指出第幾張卡與哪個 key，並提示把含半形逗號的值加雙引號。
- 已知 key 的值為空（YAML null）時，KPI 卡該欄印空白，不印出 `None`。

## Capabilities

### New Capabilities

- `report-front-matter`：研究報告 md 的 front matter 在產 PDF 前的讀取與驗證規則（目前只收 KPI 卡的結構檢查）。

### Modified Capabilities

（無）

## Impact

- 程式：`plugins/research-report-kit/skills/research-report-output/scripts/md2pdf.py`（單一模組，非高風險路徑）。
- 測試：`tests/test_md2pdf.py` 新增案例。
- 文件：`references/output-spec.md` 第二章補一句「KPI 卡出現未知欄位時產檔器會停止」；`CHANGELOG.md` 記錄行為變更。
- 相容性：原本靠 KPI 卡多寫自訂 key（不會顯示）而能產出的 md，改版後會停止產檔。四份模板、範例報告與 `build_walkthrough_md.py` 產生的 front matter 都只用這四個 key，不受影響。
