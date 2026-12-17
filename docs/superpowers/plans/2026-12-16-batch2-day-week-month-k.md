# 第二批：日／週／月 K 實作計畫（2026-12-16）

規格：`docs/superpowers/specs/2026-12-16-batch2-day-week-month-k.md`（Cody 12-16 確認）。
前提：第一批小修已經交給筆電 Debugger；本批在第一批之後開工，基底是 laptop 最新的 commit。
每個 Task 一個 commit，全部做完一起交接（標題「筆電：日週月 K」）。

---

## Task 1：資料，週／月 K 與事件（spec §2.1、§3）

- 新純函式，放在 `processors/`，例如 `processors/kline_periods.py`：
  - 輸入：單檔原始日 K（date, open, high, low, close, volume）和還原乘數。
  - 輸出：`wk`、`mo` 列表。
  - 週以週一為起點（`dt.to_period('W-SUN')`），K 棒時間取期間第一個交易日。
- `export/stock_chips_data.py`：
  - `_ohlcv_by_stock` 旁邊讀事件表，用 `event_factors`／`adj_multiplier` 算乘數。
  - 產出 `wk`、`mo`、`events`。
  - `SCHEMA_VERSION` 改成 3。
  - 沒有事件表時，在 payload 加 `adj_missing: true`。
- 測試（tmp DB／fixture）要涵蓋：
  - 跨月
  - 最後一根沒走完
  - 週中休市
  - 週中除權息（還原後連續）
  - 減資
  - 事件表缺
  - 標記字對照
- 注意：`tests/conftest.py` 會把路徑導到 tmp，不要碰真的 `docs/`。

## Task 2：共用 K 線圖程式（spec §1、§2.2、§2.3）

- 把 `export/index_generator.py` 裡 K 線相關的 JS 抽到共用模組，例如 `export/stock_chart_js.py`：
  - 要抽的：`LIGHTWEIGHT_CHARTS_SRC`、`ensureLightweightCharts`、`STOCK_CHART_SESSIONS`、`stockHistoryPoints`、`mergeStockChartPoints`、建圖、`showRange`。
  - 對外 API：`renderStockKChart(container 群組, {s?, payload})`。
  - 注意 index_generator 用的是 f-string，大括號要跳脫；抽出來後改成一般字串，比較不容易出錯。
- 加週期切換：
  - 上排 日／週／月；下排月份只在日 K 顯示。
  - 週、月直接用 `payload.wk`／`payload.mo`，全部顯示，不切月份。
- 日 K 標記用 lightweight-charts 5.2 的 `createSeriesMarkers`。
  - 標記字在 K 棒上方（`aboveBar`）。
  - 說明用 crosshair 移動事件顯示在圖下方狀態列。手機沒有 hover，所以點 K 棒也要能顯示。
- 最後一根進行中：圖下方顯示「最後一根：本週／本月進行中」。`adj_missing` 時顯示原始價說明。
- 族群頁彈窗改用共用程式，行為除了新增的按鈕都不變：
  - 預設日 K 9 個月
  - file:// 提示
  - 盤中資料（`s.iso_dates`）跟長歷史合併
- 測試：產生的 HTML 有三個週期按鈕；月份列有在週／月時隱藏的邏輯；index 跟 chips 頁都引用同一段共用 JS（不准有兩份）。

## Task 3：籌碼頁最上面放 K 線（spec §1）

- `export/stock_chips_view.py`：在 `skv-head` 之後、其他區塊之前，插入 K 線區塊（同一套按鈕、狀態列、TradingView 出處）。
  - 資料直接用已經 fetch 到的 payload，不要再 fetch 一次。
  - 切換股票（`#stock=` 改變）時要銷毀舊圖（`chart.remove()`、ResizeObserver disconnect），避免記憶體洩漏。
- 頁首／版面：沿用 `ui_theme` 的變數，不要新增顏色。

## 交接

- 全套 `python -m pytest -q` 通過才交。
- `debug-tasks.md` append「## [2026-12-16] 筆電：日週月 K」，附：
  - 實際產出：真 DB 挑兩檔（除權息、減資）的 json 片段，加上一根週 K 的手算對照。筆電 data 停在 12/04 要註明。
  - headless 1440／390 截圖說明和量測。
  - 已經產好的舊 json 會因為 `SCHEMA_VERSION` 改變而重寫（說明第一次重產的時間和檔案大小變化）。
- 交給筆電 Codex Debugger。
