# Tasks

> 執行路徑：SDD｜觸發條件：①

## 1. KPI 結構檢查

- [x] 1.1 在 `tests/test_md2pdf.py` 新增測試：未加引號的千分位金額被切出多餘 key 時 `split_front_matter()` 丟 `FrontMatterError`，訊息含「第 1 張」、`234 億`、「雙引號」；先跑確認紅燈（需求：KPI 卡只接受已知欄位）（測試：tests/test_md2pdf.py::test_kpi_unquoted_comma_extra_key_raises）
- [x] 1.2 新增測試：值都加引號的 KPI 卡通過檢查，`kpi_html()` 印出完整 note「合計 NT$1,234 億」（需求：KPI 卡只接受已知欄位）（測試：tests/test_md2pdf.py::test_kpi_quoted_values_pass_and_render_whole）
- [x] 1.3 新增參數化測試：卡片寫成字串、`kpi` 寫成字串時丟 `FrontMatterError`，訊息分別指出第 1 張卡、`kpi` 必須是清單（需求：KPI 區塊的結構必須是對照表清單）（測試：tests/test_md2pdf.py::test_kpi_bad_structure_raises）
- [x] 1.4 新增參數化測試：沒有 `kpi`、`kpi:` 不填值時通過檢查且 `kpi_html()` 回傳空字串（需求：KPI 區塊的結構必須是對照表清單）（測試：tests/test_md2pdf.py::test_kpi_absent_or_empty_passes）
- [x] 1.5 在 `md2pdf.py` 實作 `_check_kpi(meta)`，於 `split_front_matter()` 回傳前呼叫；跑 1.1–1.4 轉綠（需求：KPI 卡只接受已知欄位、KPI 區塊的結構必須是對照表清單）
- [x] 1.6 新增 CLI 層測試：以 subprocess 跑 `md2pdf.py` 處理含多餘 key 的 md，結束碼非 0、stderr 含「第 1 張」、未產出 PDF（需求：KPI 卡只接受已知欄位）（測試：tests/test_md2pdf.py::test_cli_stops_on_kpi_extra_key）

## 2. 空值印成空白

- [x] 2.1 新增參數化測試：note 與 tone 留空、label 留空各一例，通過檢查，`kpi_html()` 輸出不含 `None` 也不含 note 區塊；先跑確認紅燈（需求：KPI 卡的空值印成空白）（測試：tests/test_md2pdf.py::test_kpi_null_values_render_blank）
- [x] 2.2 修改 `kpi_html()`，null 值以空字串處理，跑 2.1 轉綠（需求：KPI 卡的空值印成空白）

## 3. 文件與收尾

- [x] 3.1 `output-spec.md` 第二章 KPI 說明補一句「KPI 卡出現 `label`、`value`、`note`、`tone` 以外的欄位時，產檔器停止並列出多出的欄位」；`CHANGELOG.md` 新增 Unreleased 條目列為行為變更；跑 markdownlint 0 issue（infra）
- [x] 3.2 品質門檻全過並貼出輸出：`REQUIRE_BROWSER=1` pytest 全綠且 skipped 0、ruff、ty、markdownlint；四份模板與範例報告跑 `md2pdf.py` 仍產出 PDF（infra）

## Workflow follow-up

- 關卡 B（`openspec-verify-change`）→ Codex diff review → 品質 gate → 回報並停下。
- 使用者說併回 main 後：squash 併入、`/openspec-archive-change md2pdf-kpi-key-guard`、`openspec validate --specs --strict`。
- 版號是否進位（1.8.2）由使用者決定。
