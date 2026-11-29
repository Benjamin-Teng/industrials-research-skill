# Design

## Context

`md2pdf.py` 的 `split_front_matter()` 用只認 null 的 SafeLoader 子類別解析 YAML，結構錯誤一律丟 `FrontMatterError`，`main()` 接住後以 `sys.exit("md2pdf：<檔名>：<原因>")` 停止。`kpi_html()` 直接對每張卡呼叫 `.get()`，沒有任何檢查：多出的 key 被忽略（靜默截斷，見 proposal.md Why）、卡片是字串時丟出 `AttributeError` traceback、`tone` 為 null 時 HTML 的 class 變成 `kpi None`（2026-11-28 實測）。

## Goals / Non-Goals

**Goals:**

- 三種 KPI 結構錯誤都在產檔前停止，走既有的 `FrontMatterError` → `sys.exit` 路徑，錯誤訊息一行說清楚。
- null 值印成空白。

**Non-Goals:**

- 不檢查 `label`、`value` 是否必填、`tone` 的值是否合法、KPI 卡張數（3–5 張屬內容檢查，不在產檔器擋）。
- 不處理純量裡「空白＋#」被當註解的截斷：YAML 解析後已看不到被吃掉的字，偵測要另寫一套原文比對，屬偏門（鐵則 11），只記錄。
- 不動 `build_walkthrough_md.py`：它產生的 KPI 卡只用 `label`、`value`、`note`，且一律加引號。

## Decisions

1. **檢查放在 `split_front_matter()` 回傳前，抽成 `_check_kpi(meta)`。**
   `main()` 已在同一個 `try` 裡接 `FrontMatterError`，放這裡不必新增錯誤處理路徑；`tests/test_build_walkthrough_md.py` 也透過 `split_front_matter()` 讀產生器的輸出，E 型產生的 front matter 因此自動受同一道檢查，不必另寫一份（見專案 memory「同一判定多處各寫一份」）。
   替代方案：放在 `kpi_html()` 裡 raise。缺點是 `kpi_html()` 在 `try` 外面呼叫，要另外接例外，而且檢查與解析分在兩處。
2. **白名單而不是偵測 null 值。** 被逗號切出來的 key 一定是白名單以外的字；以「值為 null」判斷會誤擋合法的 `tone:` 留空。
3. **null 值在 `kpi_html()` 以空字串處理**（`k.get(key) or ""`），不在檢查階段改寫 meta。

## Risks / Trade-offs

- [使用者原本在 KPI 卡放自訂 key 當備註，改版後會停止產檔] → 錯誤訊息直接列出多出的 key；CHANGELOG 列為行為變更。repo 內的模板、範例與產生器都不受影響（proposal.md Impact）。
- [被切出的 key 剛好和白名單同名（例：`note: a, tone: bull` 這種寫法本身就是合法的兩個欄位）] → 這是合法 YAML 的正常語意，不屬於本檢查要抓的情況。
