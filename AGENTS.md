# AGENTS.md

給在這個 repo 上工作的 coding agent（Codex、Claude Code 等）。

## 這個 repo 是什麼

`research-report-kit` —— 一個同時封裝成 Claude Code plugin 與 Codex plugin 的投資研究工具組。
內容是**方法論文件與報告模板**（繁體中文），加上一支支撐它們的數值核心。

方法論有三份**單一來源**：

- 估值：`plugins/research-report-kit/skills/equity-valuation-discipline/references/expectations-and-decisions.md`
- Layer 1 企業與產業分析：`plugins/research-report-kit/skills/business-industry-analysis/references/business-industry-method.md`
- 技術拆解：`plugins/research-report-kit/skills/product-technology-walkthrough/references/product-technology-method.md`

三份各自的公式、符號、口徑與規則，以各自的檔案為準；其他檔案只引用，不另抄變體。
文件與程式若不一致，以文件的定義為準、修程式。

## 在唯讀沙箱裡怎麼跑驗證（重要）

**`uv run` 在唯讀沙箱下一定失敗**——uv 需要寫快取與解析 venv，加 `--offline`／`--no-sync`／
`--no-cache` 都繞不過去。這不是環境壞掉，是 uv 的運作前提與唯讀沙箱互斥。

專案的虛擬環境已經建好，**直接用 venv 裡的執行檔即可，全程零寫入**：

```bash
# 測試（停用 bytecode 與 pytest 快取）
.venv/Scripts/python.exe -B -m pytest tests/ -q -p no:cacheprovider

# lint（停用 ruff 快取）
.venv/Scripts/ruff.exe check . --no-cache
.venv/Scripts/ty.exe check .
```

Linux／macOS 把 `.venv/Scripts/` 換成 `.venv/bin/`，去掉 `.exe`。

有寫入權限時才用一般寫法：`uv run --with pytest pytest tests/ -q`、`uv run ruff check .`、
`uv run ty check .`。

## 品質門檻

宣稱完成前，下列全部要 0 error，且**輸出要實際貼出來**：

- `ruff check` 與 `ty check`（改了 `.py` 時）
- `pytest tests/`（全數通過；數字以當場輸出為準）。瀏覽器測試要實際執行時加 `REQUIRE_BROWSER=1`，缺瀏覽器或 `pandoc` 就失敗而不是 skip，skipped 須為 0
- `npx --yes markdownlint-cli2 "plugins/research-report-kit/**/*.md" "README.md"`（改了 `.md` 時）
- `claude plugin validate .`（改了 manifest 時）
- **表格欄數上限 7 欄**——這不是 lint 規則，lint 抓不到，PDF 版面會擠壓。
  `tests/test_report_schema.py` 有守這條。

## 這個 repo 特別容易踩的兩件事

1. **文字編碼**：報告內容到處是 `−`（U+2212）`≤` `≥` `→` `✓`。任何 text-mode IO
   沒明寫 `encoding="utf-8"` 就會吃系統 locale——Linux 是 UTF-8 所以測不出來，
   中文 Windows（cp950）與西文 Windows（cp1252）直接 `UnicodeEncodeError`。
   跑一次性腳本時前面加 `PYTHONIOENCODING=utf-8`。
2. **數值反解的成功判定**：`valuation_math.solve_scalar_parameter()` 是「價格隱含預期」
   的實作核心，它的每個回傳狀態都是一句對外斷言。成功路徑必須同時通過
   **自變數收斂**與**殘差達標**兩關，且要能分辨「沒偵測到」「未收斂」「區域未被有效評估」。
   ⛔ 不得因為殘差小就宣稱參數被識別出來——估值模型在最適值附近常常平坦，那是假精確的來源。

## 方法論規則的增修

新增或修改方法論規則時，依方法論分流，都要附上證據：案例或來源、回溯影響、半年檢驗條件。

- 估值：依 `calibration-and-governance.md` 4.1。單一案例的發現先記進 4.5「觀察區」，達到升級條件再修法。
- Layer 1 企業與產業分析：依 `business-industry-method.md` 第六章「治理」。
- 技術拆解：依 `product-technology-method.md` 第八章「治理」。

盲測是取得證據的方法：讓不知情的 agent 拿新舊兩版 skill 回答同一個問題，再依事先寫好的
評分表計分。做法、已知的坑與各次結果的彙總放在 repo 根目錄的 `evals/blind-tests/`，
原始資料放在維護者本機的 `docs/blind-tests/`。plugin 的打包範圍是
`plugins/research-report-kit/`，markdownlint 的範圍見上方「品質門檻」。

## 盲測資料的讀取範圍

`docs/blind-tests/` 存放樣本外名單、評分表與受測輸出，只有盲測保管員讀。
實作、審查與 Codex review 的讀取範圍是 `plugins/`、`tests/`、`evals/`、`openspec/` 與根目錄文件。

## 版本與發布

`plugins/research-report-kit/CHANGELOG.md` 是變更紀錄。版本號有三處必須同步
（`tests/test_plugin_compatibility.py` 會擋不一致）：

- `.claude-plugin/marketplace.json` 的 entry
- `plugins/research-report-kit/.claude-plugin/plugin.json`
- `plugins/research-report-kit/.codex-plugin/plugin.json`

commit 與 push 的分工：

- 功能分支（`fix/<slug>`、`feat/<slug>` 等）上的 commit 由執行步驟（SDD 迴圈或 `openspec-apply-change`）自行做。
- main 上的 commit 與任何 push，等使用者明確要求才做。

## OpenSpec 分流參數

計畫層由 OpenSpec 承擔（`openspec/`），流程見 `~/.claude/guides/openspec-workflow.md`。執行路徑分流用下面兩份清單：

- **模組**：`plugins/research-report-kit/skills/<skill>/scripts/` 底下每一支 `.py` 算一個模組；
  `tests/` 不算模組。
- **高風險路徑**：
  - `plugins/research-report-kit/skills/equity-valuation-discipline/scripts/valuation_math.py`（數值計算核心）
  - `.claude-plugin/marketplace.json`、`plugins/research-report-kit/.claude-plugin/plugin.json`、
    `plugins/research-report-kit/.codex-plugin/plugin.json`（發布設定）
