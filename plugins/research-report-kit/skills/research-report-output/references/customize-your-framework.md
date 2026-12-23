# 接上你自己的方法論

這個 plugin 分成兩層：

| 層 | 內容 | 該不該改 |
|---|---|---|
| **格式層**（`research-report-output`） | 檔名、front matter、章節骨架、F1–F5 排版鐵則、PDF 樣式、交付流程 | 多數人直接用；只需改署名與免責標語 |
| **內容層**（`equity-valuation-discipline`、`business-industry-analysis`、`product-cycle-rotation`、`product-technology-walkthrough`） | 估值路徑、參數紀律、情境機率、商業模式與產業結構分析、channel check SOP、技術拆解的來源分級與示意圖審查、發布前內容檢查 | **這是預設值，不是教條**——有自己方法論的人應該覆蓋掉 |

分層的理由：排版與交付規則跨方法論通用（不管你用 DCF 還是 EV/EBITDA，數據密集段落都該拆表）；但估值方法論高度個人化，硬套別人的框架預設值只會產生假精確。

---

## 一、最小設定（5 分鐘）

### 1. 署名與免責標語

在每份報告的 front matter：

```yaml
author: 〈你的名字或機構〉
footer_right: 〈頁尾右欄標語〉      # 預設「個人研究筆記 · 非投資建議」
framework: 〈你的方法論文件名 vX.Y〉
```

**封面免責條款全文**也可以直接在 front matter 覆蓋：

```yaml
disclaimer: 本報告由〈機構〉編製，僅供內部參考，不構成投資建議。
```

想改掉所有報告的預設值（而非逐份覆蓋），編輯 `scripts/md2pdf.py` 的 `DISCLAIMER` 常數。

### 2. 建立自己的 front matter 預設

把常填欄位寫進一個 `my-defaults.yaml` 放在工作目錄，每次從模板複製後覆蓋。或直接改 `templates/` 下的四份模板——它們就是你的預設值。

---

## 二、`methodology_version` 是什麼、使用者政策覆寫寫在哪

自 `expectations-v1` 起，A 型報告的 front matter 多了一組 FR-01 契約欄位（`research_question`／`strategy_type`／`as_of`／`holding_horizon_months`／`forecast_horizon_years`／`decision_policy_source` 等，完整定義見 `references/output-spec.md` 二）。這些欄位是**每份報告自己的研究契約與政策紀錄**，不是方法論本身。

- **`methodology_version`**：標的是這份報告套用的**方法論主版本**，對應所屬方法論的代際：A 型是 `expectations-v1`，單一來源檔為 `equity-valuation-discipline/references/expectations-and-decisions.md`（那一代的公式、口徑與決策門檻）；D 型是 `business-industry-v1`，單一來源檔為 `business-industry-analysis/references/business-industry-method.md`。它**不等於**報告自己的 `version`（結論改版），也**不等於** plugin 的 semver（套件發布版本）；三者分開的完整說明見 `references/output-spec.md` 二之 2.1。方法論本身改版（例如未來出現 `expectations-v2`）時才需要改這個欄位；補資料或結論變動改的是 `version`。
- **使用者政策覆寫寫在哪**：`decision_policy_source`（報酬要求與風險政策的來源）、`holding_horizon_months`（持有期政策）與 `edge_status` 的證據門檻，都是**逐份報告在 front matter 填寫**，不是改 skill 檔案。你要覆寫的是「這次研究要用什麼政策」，不是「方法論公式本身」——公式與口徑一律留在 `expectations-and-decisions.md`，不要在報告或你自己的框架文件裡另抄一份變體，否則兩處對不上時無法判斷哪個才是準的。
- 若你有自己一套決策政策（例如固定的風險預算、Kelly 上限、停損政策），寫成一份文件放進專案知識庫，在 `decision_policy_source` 填該文件名稱與版本；**不要**把政策數字直接寫死進 skill 的模板或 SKILL.md，那樣每份報告都要手動同步。

## 三、接上自己的方法論（建議做法）

### 做法 A：用專案／知識庫文件當 source of truth（推薦）

如果你用的介面支援專案知識庫（Claude Projects、CLAUDE.md、AGENTS.md 之類），把你的方法論寫成一份文件放進去，並在其開頭寫明：

```markdown
> 本文件為研究內容標準的 source of truth。
> 與 research-report-kit 的 equity-valuation-discipline 衝突時，一律以本文件為準。
```

`research-report-output` 的 SKILL.md 已寫明「使用者方法論優先」，Claude 會先讀你的文件。

**一份可用的方法論文件至少要回答四件事**：

1. **估值路徑怎麼選**——什麼樣的標的走 SOTP、什麼樣的走可比法、什麼樣的走現金流折現。
2. **每條路徑的參數紀律**——哪些參數有上限、上限是多少、母體是從哪類公司哪段期間校準的。
3. **保守性放在哪裡**——放在每個參數（容易多重收費）、放在情境機率、還是放在買入折價。**只能放一處。**
4. **發布前必查什麼**——你自己反覆犯的錯，寫成檢查清單。

### 做法 B：直接改 skill 檔案

`equity-valuation-discipline/references/valuation-paths.md` 與 `prepublish-checklist.md` 是純 markdown，直接改寫即可。改完重新打包 plugin（見下）。

適合：你的方法論骨架與預設值接近，只想換掉框架預設值與門檻。

### 做法 C：整個停用內容層

只留 `research-report-output` 與 `price-routing`，把另外四個 skill 目錄刪掉。SKILL.md 中對它們的引用會自然降級為「照使用者的方法論做」。刪掉 business-industry-analysis 後，D 骨架仍可當格式用，但沒有內容層規則。

適合：你有完整的既有流程，只想要排版與產檔這一段。

---

## 四、改 PDF 樣式

`assets/report.css` 的可調處：

| 想改什麼 | 改哪裡 |
|---|---|
| 主色（深藍 `#16324f`） | CSS 開頭的顏色變數 `--navy`、`--navy-soft` |
| 頁面邊界 | `@page` 區塊的 `margin` |
| 紙張大小 | `md2pdf.py` 呼叫 `page.pdf()` 時的 `format="A4"`（CSS 的 `size` 不會生效） |
| 內文與表格字級 | `body` 的 `font-size`、`table` 的 `font-size` |
| 中文字型 | `font-family` 串列（容器內先用 `fc-list \| grep -i cjk` 確認有哪些） |
| 頁尾三欄內容與字型 | `md2pdf.py` 的 `FOOTER_TPL`（頁尾不走 `report.css`） |
| 標籤徽章（l1/l2/l3）配色 | `.tag.l1` / `.tag.l2` / `.tag.l3` |
| 提示框（bull/bear/caveat/note）配色 | 對應的 class 區塊 |

**建議不要逐份報告微調樣式**——跨報告視覺一致本身就是可信度的一部分。要改就改 CSS，一次改全部。

---

## 五、改完之後重新打包

**若你是從 marketplace 安裝的**（repo 形式）：改完 `plugins/research-report-kit/` 底下的檔案 → 進版號，三處同步（`.claude-plugin/marketplace.json` 的 entry、`.claude-plugin/plugin.json`、`.codex-plugin/plugin.json`，見 repo 根目錄 `AGENTS.md`「版本與發布」）→ 寫 CHANGELOG → commit & push。使用者端 `/plugin marketplace update` 就會拿到。

**若你要打成單一檔案傳給別人**：

```bash
cd /path/to/research-report-kit
rm -f ~/research-report-kit.plugin   # 先刪舊檔：zip 對既有封存是更新，已刪除的 skill 會留在裡面
zip -r ~/research-report-kit.plugin . -x "*.DS_Store" -x "*__pycache__*"
```

產出的 `.plugin` 檔可直接在 Cowork／Claude Code 安裝。照上面三處同步改完版號再打包，之後才分得清版本。

---

## 六、資料源 MCP（選配）

`price-routing` 會自動偵測可用的取價工具，**一個都沒有時退回 `yfinance`**，所以什麼都不裝也能運作。想要更好的資料品質時：

| 需求 | 建議連接 |
|---|---|
| 台股股價、月營收、三大法人、融資融券 | `finmind-fetch`（本機工具，檔案存在就優先用）或台股資料源 MCP |
| 美股即時報價、歷史價、選擇權 | 券商 MCP（如 Interactive Brokers） |
| 財報原文（10-K／10-Q／MOPS） | 對應市場的文件庫，或直接用網頁抓取 |
| SEC 全文下載（10-K／20-F 等） | 不需要 MCP；需要環境變數 `SEC_USER_AGENT` |
| 產業報價與供應鏈情報 | 產業研究機構訂閱（付費，見 `product-cycle-rotation` 的工具箱） |

MCP 連上之後不需要改任何設定；SEC 全文下載另需設定環境變數 `SEC_USER_AGENT`。`price-routing` 是在執行時偵測工具是否存在，不是讀設定檔；`finmind-fetch` 的偵測位置與用法見 `price-routing` 的 SKILL.md。

### 設定 `SEC_USER_AGENT`

SEC 要求程式化下載時在請求標頭宣告 User-Agent。指令樣板在 `business-industry-analysis` 的 SKILL.md，樣板只讀這個環境變數，值不寫進任何檔案。

這個值由使用者自己在終端機或設定檔中輸入。AI 代理檢查到 missing 時，走 business-industry-analysis 的退路並回報，不代為設定、也不使用對話中出現的任何 email 或姓名。

1. **格式範例**：照 SEC〈Accessing EDGAR Data〉頁面原文：`Sample Company Name AdminContact@<sample company domain>.com`，換成你自己的名稱與聯絡信箱。
2. **Windows**：在 PowerShell 執行 `[Environment]::SetEnvironmentVariable("SEC_USER_AGENT", "<名稱與聯絡信箱>", "User")`，或在 cmd 執行 `setx SEC_USER_AGENT "<名稱與聯絡信箱>"`。`setx` 的官方說明是只對之後新開的命令視窗生效；`SetEnvironmentVariable` 的生效時機屬推論，視同相同。設完要重開 Claude Code、Codex 與 VS Code（屬推論，官方文件未針對這幾個程式另述）。
3. **WSL**：把 `export SEC_USER_AGENT="<名稱與聯絡信箱>"` 寫進 `~/.bashrc`（bash 官方說明：互動式非登入 shell 讀 `~/.bashrc`；登入 shell 讀 `~/.bash_profile`、`~/.bash_login`、`~/.profile` 中第一個存在者）。`export` 的語法與行為、Windows 與 WSL 之間是否經 `WSLENV` 傳遞，都待查證。
4. **PowerShell 版本**：樣板裡的 `Invoke-WebRequest` 需要 PowerShell 7 的 `-SkipHeaderValidation`；Windows PowerShell 5.1 沒有這個參數，改用 SKILL.md 的 bash 樣板（Git Bash 或 WSL）。
5. **確認方式**：只檢查有沒有設定，不印出值。要在新開的視窗確認；在設定時的同一個視窗確認會顯示 missing。
   - PowerShell：`if ($env:SEC_USER_AGENT) {'set'} else {'missing'}`
   - bash：`[ -n "$SEC_USER_AGENT" ] && echo set || echo missing`
6. **各宿主的設定位置**：
   - Claude Code：寫在使用者層級、不進版控的 settings 檔，路徑是 `~/.claude/settings.json`（Windows 為 `%USERPROFILE%\.claude\settings.json`，依 Claude Code 官方 settings 文件）；不要寫進專案共用的 `.claude/settings.json`。格式：`{"env": {"SEC_USER_AGENT": "<名稱與聯絡信箱>"}}`。
   - Codex：預設是否把 SEC_USER_AGENT 傳給子行程待查證；shell_environment_policy 的子鍵 inherit、set、ignore_default_excludes 依官方設定參考；其餘子鍵待查證。
