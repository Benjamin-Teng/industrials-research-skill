# report-front-matter Specification

## Purpose

規定研究報告 md 的 front matter 在產出 PDF 之前要通過哪些檢查，讓寫錯的 front matter 停止產檔並說明原因，而不是靜默產出內容殘缺的封面。

## Requirements

### Requirement: KPI 卡只接受已知欄位

產檔器 SHALL 在產出 PDF 前檢查 front matter 的 `kpi`：每張卡的 key 只能是 `label`、`value`、`note`、`tone`。出現其他 key 時，產檔器 MUST 停止、不產出 PDF，錯誤訊息 MUST 指出第幾張卡（從 1 起算）與多出的 key，並提示含半形逗號的值要加雙引號。

#### Scenario: 未加引號的千分位金額被切成多餘的 key

- **WHEN** KPI 卡寫成 `{label: 市值, value: "NT$1,234", note: 合計 NT$1,234 億}`
- **THEN** 產檔器停止並以非 0 結束碼結束，不產出 PDF
- **AND** 錯誤訊息含「第 1 張」、多出的 key `234 億`，以及「雙引號」

#### Scenario: 值都加了引號的 KPI 卡照常產出

- **WHEN** KPI 卡寫成 `{label: 市值, value: "NT$1,234", note: "合計 NT$1,234 億", tone: bull}`
- **THEN** 檢查通過，首頁 KPI 卡印出完整的「合計 NT$1,234 億」

### Requirement: KPI 區塊的結構必須是對照表清單

產檔器 SHALL 要求 `kpi` 為清單、清單中每一項為 key: value 對照表。`kpi` 不存在或為空時視為沒有 KPI 卡。結構不符時，產檔器 MUST 停止、不產出 PDF，錯誤訊息 MUST 指出 `kpi` 本身或第幾張卡的結構錯誤。

#### Scenario: 卡片寫成一般字串

- **WHEN** `kpi` 底下寫成 `- 現價 NT$28.5`
- **THEN** 產檔器停止並以非 0 結束碼結束，錯誤訊息指出第 1 張卡不是 key: value 對照表

#### Scenario: kpi 不是清單

- **WHEN** front matter 寫成 `kpi: 現價 NT$28.5`
- **THEN** 產檔器停止並以非 0 結束碼結束，錯誤訊息指出 `kpi` 必須是清單

#### Scenario: 沒有 kpi

- **WHEN** front matter 沒有 `kpi`，或寫成 `kpi:` 不填值
- **THEN** 檢查通過，首頁不出現 KPI 卡

### Requirement: KPI 卡的空值印成空白

已知欄位的值為空（YAML null，例如 `tone:` 不填）時，產檔器 SHALL 把該欄當成空白處理，KPI 卡 MUST NOT 印出 `None` 字樣。

#### Scenario: tone 與 note 留空

- **WHEN** KPI 卡寫成 `{label: 現價, value: "NT$28.5", note: , tone: }`
- **THEN** 檢查通過，產出的 KPI 卡 HTML 不含 `None`，也不含 note 區塊
