---
name: price-routing
description: "任何需要取得股票、ETF、期貨報價或歷史價格的場景自動路由：先偵測有哪些行情工具可用，再依標的市場選路（台股優先走 finmind-fetch，美股優先走券商 MCP），皆不可用時 fallback yfinance。在調用任何取價工具前先確認可用性。也在使用者說「查一下股價」「這檔現在多少」「抓歷史價」時使用。"
---

# 取價工具路由（Price Routing）

## 適用時機

任何需要取得股票、ETF、期貨報價或歷史價格的場景：研究報告、個股分析、價格比較、技術分析、估值計算。

**設計前提：不假設任何工具或 MCP 存在。** 本 skill 每次都先偵測可用工具再選路，沒有任何資料源時仍能透過 `yfinance` 完成任務。

---

## Step 1：判別市場

依以下順序判別標的所屬市場：

1. **明確指定**：使用者或 front matter 的 `market` 欄位（`TW`、`US`、`TW+US`）
2. **Ticker 格式推斷**：
   - 純數字 4–6 碼（如 `2330`、`00878`） → 台股
   - `TWSE:` / `TPEx:` 前綴 → 台股
   - 英文字母 1–5 碼（如 `AAPL`、`NVDA`） → 美股
   - `NYSE:` / `NASDAQ:` 前綴 → 美股
3. **中文名稱**：使用者用中文公司名（如「台積電」「鴻海」） → 台股
4. **其他市場**（港股、日股、歐股）→ 直接走 `yfinance`，用該市場的 Yahoo 後綴（`.HK`、`.T`、`.DE` 等）
5. **無法判別** → 詢問使用者

---

## Step 2：偵測可用工具

**在發出任何取價呼叫之前**，判斷下列各類是否存在。MCP 看當前 session 的工具清單，名稱依安裝方式而異，用關鍵字比對；`finmind-fetch` 是本機程式，看檔案在不在（只有台股標的需要查）：

| 類別 | 判斷方式 | 典型工具名 |
|---|---|---|
| **finmind-fetch**（只用於台股） | 檔案 `~/.claude/skills/toolbox/tools/finmind-fetch/finmind_fetch.py` 存在 | —（用 shell 執行，見下方「finmind-fetch 用法」） |
| **台股資料源 MCP** | 工具名含 `finmind`、或含 `taiwan` + `stock` | `finmind__get_stock_info`、`finmind__query_dataset`、`plugin_finmind-mcp_finmind__*` |
| **券商／美股行情 MCP** | 工具名含 `price_history`、`price_snapshot`、`quote`，或含券商名（`ibkr`、`interactive_brokers`、`schwab`、`alpaca`） | `Interactive_Brokers_IBKR__get_price_history`、`*__get_price_snapshot` |
| **yfinance** | 永遠可用（Python 環境安裝即可） | — |

工具可能被延遲載入（deferred）。若工具清單顯示某工具存在但尚未載入 schema，**先載入再呼叫**，不要因為「還沒載入」就判定不可用。

---

## Step 3：依市場執行取價

### 台股（`market: TW`）

```text
1. finmind-fetch   股價、月營收、三大法人、融資融券等台股特有欄位都在這裡
2. 台股資料源 MCP  涵蓋同樣的台股特有欄位
3. 券商 MCP        先用合約搜尋找到台股標的 → 取歷史價
4. yfinance        上市加 `.TW`、上櫃加 `.TWO`
```

由上往下，用第一個存在的來源；不存在或查詢失敗就往下一級。用到第 2 級以下時，依「告知原則」寫明實際來源。

### 美股（`market: US`）

來源只有券商／美股行情 MCP 與 yfinance 兩級。`finmind-fetch` 雖然查得到美股資料集，在本路由只用於台股。

```text
券商／美股行情 MCP 可用？
  ├─ 是 → 用它（取歷史價或即時快照）
  │       └─ 失敗 → fallback yfinance（直接用 ticker）
  └─ 否 → fallback yfinance
```

### 台＋美混合（`market: TW+US`）

各標的依上述規則**分別**路由。不要為了統一而把兩邊都降級到 yfinance。

---

## finmind-fetch 用法

選配的本機工具，檔案存在才用；沒有的人直接走下一級，不需要安裝。

```bash
uv run "$HOME/.claude/skills/toolbox/tools/finmind-fetch/finmind_fetch.py" TaiwanStockPrice --data-id 2330 --start 2026-12-01 --end 2026-12-18
```

- **何時用**：只用於台股的股價與台股特有欄位，美股照上面的美股路由。常用資料集：股價 `TaiwanStockPrice`、月營收 `TaiwanStockMonthRevenue`、
  三大法人 `TaiwanStockInstitutionalInvestorsBuySell`、融資融券 `TaiwanStockMarginPurchaseShortSale`。
- **參數、其他資料集、缺值規則與額度**：讀同一個資料夾的 `README.md`，以它為準。
- **查最近收盤價**：起始日往前抓約 10 天，取最後一列有成交價的資料，日期照該列的 `date` 寫。
- **輸出是 JSON**：`rows` 是資料；`missing` 列出的欄位是缺值，那一列的 0 不能當成價格。
- **結束碼不是 0**：查詢失敗（含 token 沒設、額度不足），不重試，改用下一級。
- **`rows` 是空的**：先確認代號與日期區間（可能是休市或資料還沒更新），仍然沒有再改用下一級。

---

## yfinance Fallback 用法

```bash
pip install yfinance --break-system-packages
```

```python
import yfinance as yf

# 台股：上市加 .TW、上櫃加 .TWO
df = yf.download("2330.TW", start="2026-06-01", end="2026-09-03")
otc = yf.download("6547.TWO", start="2026-06-01", end="2026-09-03")

# 美股：直接用 ticker
us = yf.download("AAPL", start="2026-06-01", end="2026-09-03")

# 其他市場：港股 .HK、日股 .T、德股 .DE
```

**限制**（使用時須知會使用者）：

- 資料可能有 15–20 分鐘延遲，不適合當「即時報價」
- **不含台股特有欄位**：三大法人、融資融券、月營收、質押比都取不到——這些欄位缺失時，報告的監控儀表板須改用替代指標並在 Caveats 註明
- 除權息調整口徑與台灣本地資料源可能不同，跨源比對前先確認是否為還原股價

---

## 價格書寫格式（強制）

取到價之後，寫進報告時**一律用「數值＋日期＋盤別」三件套**：

```text
US$218.98（2026-08-14 正常盤收盤）
NT$1,085（2026-09-02 收盤）
```

盤別要寫清楚：正常盤收盤／盤中／盤後／夜盤。**缺任一件即視為未查證數據，不得跨文件引用。**

---

## 告知原則

- **正常路由**（台股走 finmind-fetch、美股走券商 MCP）：不需特別說明。
- **台股用到第 2 級以下的來源時**：不論是上一級不存在還是查詢失敗，回答都要寫明實際來源（例：「來源：yfinance」）；寫成報告時，價格旁或資料來源段落也要寫。拿不到的台股特有欄位一併註明。
- **查詢失敗而發生 fallback 時**：簡短告知「〈原資料源〉暫時無法連線，改用〈替代源〉取價」。
- **使用 yfinance 時**：提醒資料可能有延遲，且部分進階欄位不可用。
- **只剩 yfinance 可用時**：第一次取價時說明一次「目前沒有連接行情資料源，改用 yfinance；要更即時或更完整的台股籌碼資料，可以連接對應的 MCP」，之後不再重複這段說明，實際來源仍照上面的規則寫。
