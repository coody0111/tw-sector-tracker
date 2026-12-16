# 第三批：提醒與標示 實作計畫（2026-12-16）

規格：`docs/superpowers/specs/2026-12-16-batch3-alerts.md`。
前提：第二批交給 Debugger 之後才開工。各 Task 一個 commit。Task 數量多，分兩次交接：
- 3a：Task 1～3（自選清單、出場提醒、自選頁標記）
- 3b：Task 4～6（平台突破、崩跌週名單、到期提醒）

---

## Task 1：Telegram 自選清單（spec A）

- 新模組 `storage/tg_watchlist.py`：
  - `load(path)`、`add(path, ids, today)`、`remove(path, ids)`
  - 原子寫入
  - 路徑常數 `data/watchlist.csv`
- `notifications/stock_lookup.handle`：辨識 `+`／`-`／`自選`，其他訊息照舊查股；用股票池驗代號。
- `scripts/telegram_bot.py` docstring 照實改寫。
- 測試：
  - 解析多代號
  - 不在股票池
  - 重複加入
  - 移除不存在的
  - 檔案不存在時 `自選` 回空清單
  - 寫入中斷時舊檔還在

## Task 2：分點離場出場提醒（spec B）

- 純函式 `processors/branch_exit.exit_triggers(payload_branch) -> list`：回傳觸發種類與分點名，只有 ①③④。
- `main.py` 收盤流程：分點更新成功後，對「持有中 ∪ Telegram 自選」算觸發，跟 `data/exit_alerts_sent.csv` 比對去重，組訊息附在收盤 Telegram。
  - 持有中部位從推薦結果表讀（參考 `recommend/scorecard.py` 的查法）。
  - 分點這輪沒更新或失敗就不算。
- 先寫訊息、再記 sent：Telegram 送出失敗就不記，下一輪重試。
- 測試：
  - 觸發判斷
  - 去重 key＝(股號, 低點日, 高點日, 種類)
  - 分點沒更新就不發
  - 送出失敗不記
  - 訊息數字跟 `BACKTEST` 常數一致

## Task 3：網頁自選頁標記（spec C）

- `export/watchlist_generator.py` 的頁面 JS：每列 lazy fetch `stocks/<代號>.json`，有觸發才顯示徽章；共用 Task 2 的判斷邏輯（JS 版要有測試對照同一份 fixture）。
- 表格仍要可排序（`tests/test_ui_theme.py`）。

## Task 4：平台突破標籤（spec D）

- 純函式 `screener/platform_breakout.py`：條件逐字照 `research/chips_backtests/bt_platform_vs_high.py` 等級可信那一組，用還原價。
- 測試：同一份 fixture，腳本的篩選邏輯和函式挑出的列完全一樣（把腳本的條件抽成可以 import 的函式，或在測試裡重現）。
- 標在 `export/patterns_generator.py` 和推薦卡（`recommend/cards.py` 加欄位、`export/recommend_generator.py` 顯示）；不改排序。

## Task 5：崩跌週大戶名單（spec E）

- `recommend/weekly_chips.py`（或同層）加純函式：崩跌週判斷和名單。
- `export/weekly_chips_generator.weekly_section` 在崩跌週才輸出這段；表格可排序；預設 20 檔，其餘用 `<details>` 收合。
- 等級常數附回測日期；桌電重跑後再更新。

## Task 6：研究到期提醒（spec F）

- `research/due.csv`：照 spec 的第一批登記，`done` 留空。
- `notifications/` 加純函式 `due_lines(today, rows)`；`run_morning` 接上。
- 測試：
  - 到期前 4 天不列、前 3 天列、當天列
  - 過期標天數
  - `done` 有值就不列
  - 讀不到檔就略過

## 交接

- 每次交接前跑全套 pytest。
- `debug-tasks.md` 標題分別為「筆電：提醒 3a」「筆電：提醒 3b」，附 spec 驗收裡的實際產出。
- 寫明「Telegram 指令與實際發送需桌電驗」。桌電收進時，因為改到 `main.py` 資料流程，要交給桌電 Debugger 再驗一次。
