# 第一批小修 實作計畫（2026-12-16）

規格：`docs/superpowers/specs/2026-12-16-batch1-small-fixes.md`（Cody 12-16 全部確認）。
執行：筆電 Codex Developer；驗證：筆電 Codex Debugger。每個 Task 一個 commit，全部做完一起交接（標題「筆電：第一批小修」）。

先讀：CLAUDE.md 鐵律 5、7、8；`tests/test_ui_theme.py`（表格可排序規則）；`tests/conftest.py`（測試不准連網、不准改 docs/）。

---

## Task 1：形態頁研究總覽 390px（spec §2.1）

- 檔案：`export/patterns_generator.py`（`.pattern-overview` 那段，約第 405～420 行，以及產生 `table.pt` 的地方和 CSS）。
- 做法：把 `table.pt` 包進捲動容器（可以參考 `hx-wrap`／`skv-table-wrap` 現成的寫法），第一欄加 sticky，底色用面板色，捲動時不透字。
- 測試：產生器輸出的 overview 裡，每個 `<table` 外面都有捲動容器。
- 實際產出：headless 390／375／1440 量 scrollWidth，四個 details 全部展開。

## Task 2：燈號改成只留數字（spec §2.2）

- `processors/stock_chips.py`：`signals()` 不輸出 `on`；同族群比較資料不輸出 `signals`；刪掉沒人用的門檻常數（先 grep 確認）。
- `export/stock_chips_view.py`：
  - `_skvSignals`：標題改「價量籌碼對照」，拿掉 dot、亮／未亮、`.on` 樣式。
  - `renderStockChipsMini`：拿掉 `sigs`（含「觀察用」小字）。
  - `_skvPeers`：拿掉「燈號」欄和 `_SKV_SIG_NAMES` 用法。
- 測試：改既有測試的期望值（**註解不要插在 assert 中間**，見 `test_no_vacuous_asserts.py`）；新增「view 原始碼沒有 `'亮'`／`未亮`、不讀 `.on`」。
- 舊 json 相容：view 完全不讀 `on`，舊檔也就不會顯示亮燈。

## Task 3：熱度回測數字改讀結果檔（spec §2.3）

- `research/chips_backtests/grade_heat.py`：最後寫 `research/results/heat_v2_grade.json`（UTF-8、`ensure_ascii=False`），
  欄位：`start`、`end`、`days`、`top_mean`、`all_mean`、`excess_mean`、`grade`、`t`、`first_half`、`second_half`、`generated`（日期）。
  這個 Task 只改腳本，不在筆電跑（筆電 data 是舊的）。
- `export/heat_section.py`（約第 185 行）：讀 json 組字；檔案不存在或欄位缺 → 整個 `<li>` 不輸出。路徑用 repo 根目錄算，不寫死使用者路徑。
- 測試：
  - 用 tmp json 測組字。
  - 沒檔案時不輸出那句。
  - `heat_section.py` 原始碼不含 `3.8%`／`1.4%` 這類寫死的回測數字。
- `research/results/` 要確認沒被 gitignore；Pages 不需要它（頁面是產生時讀，不是瀏覽器讀）。
- 交接單寫明：**桌電收進時要先跑一次腳本產 json**（指令寫在 `research/chips_backtests/README.md`）。

## Task 4：本機開檔 K 線提示（spec §2.4）

- `export/index_generator.py`：個股 K 線讀 `stocks/<代號>.json` 的 catch 分支（`stockChartHistoryStatus`）；`export/stock_chips_view.py` 第 106、257 行的 fetch 失敗分支。
- `location.protocol === 'file:'` 時顯示 spec 的那句；其他情況維持現在的訊息。
- 測試：產出 HTML 裡有這段判斷和文字。

## Task 5：分點區標回測等級（spec §2.5）

- `processors/branch_exit.py`：加常數 `BACKTEST`（日期 `2026-12-13`、報表 `research/2026-12-13-branch-exit-backtest.md`、四列：名稱、差、t、等級）；
  `build_payload` 帶進 payload（例如 `branch.backtest`）。
- `export/stock_chips_view.py::_skvBranch`：「觀察用 · 未回測」改成 spec 的文字，從 `b.backtest` 組；舊 json 沒有 `backtest` 時顯示「回測結果見研究報表」，**不准**退回「未回測」。
- 測試：
  - payload 有 backtest 且數字跟常數一致。
  - view 不再出現「未回測」（分點區）。
  - 「可信」那三列的文字裡沒有「賣」「出場」字樣。

## 交接

- 全套 `python -m pytest -q` 通過才交。
- `debug-tasks.md` append「## [2026-12-16] 筆電：第一批小修」，附：
  - 實際產出（筆電 data 舊，用筆電 DB 產沒關係，但要註明資料日）
  - headless 量測結果
  - 「桌電收進時要跑 grade_heat.py」
- 驗證交給筆電 Codex Debugger（照 CLAUDE.md 筆電流程第 6 步）。
