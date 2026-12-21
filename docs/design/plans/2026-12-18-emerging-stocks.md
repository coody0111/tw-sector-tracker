# 計畫：興櫃股（spec `docs/superpowers/specs/2026-12-18-emerging-stocks.md`）

Cody 12-18 照建議定案（Q1～Q5）。每個 Task 先寫測試（RED）再實作（GREEN）。

1. **抓取** `scrapers/tpex_emerging.py`
   - `fetch_latest()` 解析每日全體（民國日期、千分位、空值）
   - `fetch_month(stock_id, year, month)` 解析歷史
   - 登記進 `test_data_source_boundary`
2. **儲存**
   - `screener/database.py` 建 `emerging_prices`
   - `storage/emerging.py`：`upsert(rows)`、`write_universe(rows)`
   - 每日：`update_daily(expected_day)`，日期不對就不寫
3. **回補** `main.py --backfill-emerging MONTHS`（只從命令列）
4. **收盤那輪** `main.py` 收盤模式呼叫每日更新（失敗只記 log、不擋其他流程）
5. **彙總**：`processors/emerging_periods.py`，量加權的週／月均價
6. **發布**：`export/emerging_data.py` 寫 `<代號>.json`（market: emerging）、`_emerging.json`；接進 `_publish_stock_chips`
7. **圖**：`stock_chart_js.py` 讀到 `market === 'emerging'` 就畫均價線＋高低 BarSeries，MACD 用均價
8. **個股頁**：`stock_chips_view.py` 興櫃版籌碼區（集保有就畫，其他寫「興櫃沒有這項資料」）
9. **頁首搜尋**：`ui_theme.py` 合併 `_emerging.json`、標「興櫃」→ 全站頁首換新（`refresh_pages`）
10. **自選股**：目錄、卡片價格
11. **Telegram**：查股、`+代號`
12. **集保**：每週名單加入興櫃
13. **防混用測試**：靜態掃描 `emerging_prices` 只准出現在白名單檔案
14. 全套 pytest → 實際產出（scratchpad DB 複本）→ 交 Debugger
