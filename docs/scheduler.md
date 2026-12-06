# 排程通知系統實作規格

> **2026-08-26 更新**：這份規格最早寫成時，籌碼頁的訊號還沒做過回測驗證。同一個 session
> 稍早完成「籌碼頁證據分級」（`docs/superpowers/specs/2026-08-25-chips-page-signal-audit-design.md`）
> 之後才發現：原本規格 §6/§7 的範例直接把 `joint_buy`（法人同步觀察，回測驗證 43-44% 勝率、
> 沒有 edge）跟「score」（進貨分，回測驗證勝率同樣沒過半、最高分組空頭市場零驗證樣本，見
> `bug-reports.md` 2026-07-15 條目 + 2026-08-26 補跑的 `--backtest-accumulation`）當成「重要結果」
> 推播。如果照原範例實作，等於把整個籌碼頁重構一直在修正的「未經證實訊號被當成建議」問題，
> 原封不動搬到一個沒有證據卡/警語防護的新管道（手機推播的打斷成本比網頁徽章更高）。
> 跟 Cody 用 `grilling` 重新過一輪後，§2.1/§6/§7 依證據等級調整如下，其餘章節（排程時間、
> 執行鎖、通知去重、檔案結構、`.env`、測試需求）維持原規格不變。

## 1. 目標

在指定時間自動執行台股程式，並將重要結果傳送到手機。

第一版採用：

- Windows 工作排程器
- Telegram Bot
- 桌電作為唯一正式排程主機
- 盤中每 15 分鐘監控
- 收盤後執行完整 `main.py`
- 防止重複執行、重複通知與 Git 衝突
- **推播內容依證據等級分流**（2026-08-26 新增原則）：已驗證的訊號當「警示」、僅觀察用的
  內容不評分不排名、尚未驗證有效的訊號（進貨分）第一版不放進推播

LINE 暫不納入第一版。LINE Notify 已於 2025 年 3 月 31 日停止服務，目前需改用設定成本較高的 LINE Messaging API。

參考資料：

- [Telegram Bot 官方教學](https://core.telegram.org/bots/tutorial)
- [Telegram Bot API](https://core.telegram.org/bots/api)
- [LINE Notify 終止服務公告](https://developers.line.biz/en/news/2025/04/01/line-notify/)
- [Windows schtasks 官方文件](https://learn.microsoft.com/en-us/windows-server/administration/windows-commands/schtasks-create)

## 2. 執行模式

### 2.1 盤中監控 `intraday`

執行時間：

```text
週一至週五
09:00～15:00（TWSE 正式收盤 13:30，13:30~15:00 是延伸監控緩衝，見 §10.1 說明）
每 15 分鐘
```

排程執行：

```powershell
python scripts/run_scheduled.py intraday
```

內部呼叫：

```powershell
python main.py --realtime --no-push --summary-json logs/latest_summary.json
```

行為：

- 抓取即時行情
- 計算市場狀態與籌碼訊號
- 不建立 Git commit
- 不推送 GitHub
- **只在資料異常時通知**（資料源失敗等 `warnings`，見 §7.1），不帶任何行情或觀察用內容
  ——2026-08-26 跟 Cody 確認觀察用內容不在盤中跳通知；2026-12-06 Cody 再把融資背離警示拿掉
  （D+5 避險命中只有 54%，清單多是融資基數很小的冷門股）
- 沒有新的異常時不傳送訊息

### 2.2 收盤更新 `close`

執行時間：

```text
週一至週五 17:00
```

（2026-12-06 從 15:00 改：15:00 當天三大法人還沒公布，收盤摘要的「今日籌碼動向」一直是空的。
排程要 Cody 自己改，見 §10.2。）

排程執行：

```powershell
python scripts/run_scheduled.py close
```

內部呼叫：

```powershell
python main.py --summary-json logs/latest_summary.json
```

行為：

- 執行完整每日更新
- 更新 HTML
- 建立 commit、同步遠端並推送 GitHub
- 無論訊號是否改變，皆傳送每日摘要（內容見 §7.3，含融資警示 + 純觀察的「今日籌碼動向」，
  不含任何評分/排名邏輯的訊號）
- 資料不完整時在通知中明確標示

### 2.2b 推薦發布 `preopen`（2026-10-26 加；10-27 改成「資料到齊才發布」）

執行時間：**每天 20:00、22:00、23:30、23:45（含週末）＋週一至週五 08:00**（2026-10-29 加 22:00／23:30：證交所外資持股常在 20:00 後才公布）（工作名稱 `TW-Sector-Preopen`，`install_scheduler.ps1` 會建立；模式名稱沿用 preopen，不用重裝）。

內部呼叫：

```powershell
python main.py --publish-recommend --summary-json logs/latest_summary.json
```

每次跑都先存台指期到 `data/futures_daily.csv`。2026-12-06 起每週籌碼併進每日報告：訊號日 D 是集保資料日時，
行情與融資都到齊就做「本週籌碼」放進 D 的報告，Telegram 那則每日報告最後加 2 行重點（一則就好）；沒到齊就不算發布完成，
下次排程重跑補上，補上後 Telegram 只發一則短的本週籌碼重點。同一資料日只通知一次（`data/weekly_notified.txt`）。
`docs/weekly.html` 轉到最新週報所在的報告；舊版 `docs/weekly/*.html` 不動，對應那天的報告自動補「當週籌碼（舊版）→」。

為什麼（2026-10-27 Cody：「時間一定要對齊」）：回測用訊號日 D 當天的三大法人／外資持股與含 D 的最近一份集保；
收盤 15:00 這些都還沒公布（10/27 T86、MI_QFIIS 都回「沒有資料」），15:00 出推薦等於用前一天的籌碼（回測少 16% 訊號）。
所以**收盤流程不再跑推薦**，改由這支排程：

- 補籌碼（`_update_chips_db`：backfill_chips＋TPEx）、補集保（`_backfill_shareholder(weeks=2)`）
- D＝DB 最新行情日；`recommend.publish.missing_inputs(D)` 檢查：上市／上櫃三大法人、外資持股都有 D；
  D 是當週最後一個交易日（集保資料日）時，集保也要到 D
- 還缺 → 不發布，等下次排程（週五的推薦通常週末集保公布後才出，最晚週一 08:00）
- 第一次發布 D → 跑推薦、寫成績單、產 `docs/recommend.html`、推送，Telegram 發完整推薦表格＋近 21 天最強族群前 5（沒有新訊號也發，寫「今天沒有新訊號」；2026-10-27 Cody 要族群摘要）
- D 已發布過但輸入變了（舊版沒有 `inputs_complete`、或集保更新）→ 同一訊號日重跑，Telegram 只發新增與**撤回**（附理由：哪條籌碼路線、
  現在數字、門檻），成績單標「撤回」不計成績（2026-10-26 Cody：「需要有撤回理由」）
- D 已用完整資料發布過、沒有新資料 → 什麼都不做
- 不看交易日；逾時上限 50 分鐘

### 2.2c 開盤前訊息 `morning`（2026-12-06 加）

執行時間：**週一至週五 08:00，08:15、08:30 是送失敗的重試**（工作名稱 `TW-Sector-Morning`）；非交易日、已過 09:00（睡過頭補跑）、今天已發過（`logs/morning_sent`）就不做事。
不跑 main.py、不寫 DB、不搶執行鎖。

內容（`notifications/morning_brief.py`）：

- 台指期夜盤：期交所網站「盤後交易時段行情表」（`scrapers.taifex.fetch_night_session`）近月 TX 的收盤、
  比前一個日盤結算價的漲跌點數與 %、最高最低、成交量。夜盤歸在下一個交易日：週一 08:00 查週一，拿到週五 15:00～週六 05:00。
  期交所 OpenAPI 要到隔天傍晚才有夜盤，所以用網站。前一天沒有夜盤（連假後）就只發美股；網站抓不到寫「期交所資料未取得」。
- 美股：費半、那斯達克、S&P 500、台積電 ADR 的收盤與漲跌幅，Yahoo 行情網址（`scrapers/us_market.py`，用 requests，不用 yfinance）。
  只准抓美股／ADR／匯率，`tests/test_data_source_boundary.py` 會擋 Yahoo 出現在別的檔案、或 us_market 出現 .TW／.TWO。
  全部抓不到寫「美股資料未取得」，單一檔抓不到寫「XX：未取得」。
- ADR 折溢價：TSM × 美元兌台幣（Yahoo 最新報價）÷ 5 對 DB 裡 2330 最新收盤。DB 被推薦發布寫入中就每 20 秒重試，3 次都不行寫「未取得」。

範例：

```text
台股開盤前｜12/7（一）

台指期夜盤（12/4 15:00～隔天 05:00，近月 202612）
收盤 40,698，比日盤結算 +16 點，+0.04%
最高 41,176／最低 40,368，成交量 49,789 口

美股（美東 12/4 收盤）
費半 9,362.48（-6.40%）
那斯達克 24,186.78（-2.37%）
S&P 500 7,297.07（-1.47%）
台積電 ADR 358.41 美元（-4.69%）
ADR 換算每股 2,368 元，比台股 2330 收盤 2,260 元（12/4）溢價 4.8%（匯率 33.04）
```

### 2.3 通知測試 `test-notify`

```powershell
python scripts/run_scheduled.py test-notify
```

用途：

- 驗證 Bot Token
- 驗證 Chat ID
- 驗證手機能收到通知
- 不執行爬蟲與 Git 操作

## 3. 系統架構

```text
Windows Task Scheduler
          │
          ▼
scripts/run_scheduled.py
  ├─ 檢查交易日與時間
  ├─ 取得執行鎖
  ├─ 執行 main.py
  ├─ 讀取 latest_summary.json
  ├─ 比對 notification_state.json
  ├─ 決定是否需要通知
  └─ 寫入 scheduler.log
          │
          ▼
notifications/telegram.py
          │
          ▼
Telegram Bot → 手機
```

## 4. 預計檔案結構

```text
notifications/
├─ __init__.py
└─ telegram.py

scripts/
├─ run_scheduled.py
└─ install_scheduler.ps1

tests/
├─ test_scheduled_runner.py
└─ test_telegram_notifier.py

logs/
├─ scheduler.log
├─ latest_summary.json
└─ scheduler.lock

data/
└─ notification_state.json

.env.example
scheduler_setup.bat
main.py
.gitignore
```

### 4.1 `notifications/telegram.py`

責任：

- 呼叫 Telegram `sendMessage`
- 處理 timeout 與 HTTP 錯誤
- 分割超長訊息
- 不將 Bot Token 輸出到 log

### 4.2 `scripts/run_scheduled.py`

責任：

- 作為排程總控制器
- 防止重複執行
- 執行 `main.py`
- 整理成功或失敗通知
- 過濾非交易日及非盤中時間

### 4.3 `scripts/install_scheduler.ps1`

責任：

- 建立 Windows 排程
- 使用目前 Python 的絕對路徑
- 使用專案的絕對路徑
- 設定已有執行個體時不啟動新的執行個體
- 設定錯過收盤排程時，在電腦恢復後補執行

## 5. `main.py` 修改

新增參數：

```python
parser.add_argument(
    "--no-push",
    action="store_true",
    help="產生結果但不執行 Git commit/push",
)

parser.add_argument(
    "--summary-json",
    type=str,
    default=None,
    help="將本次執行摘要輸出為 JSON",
)
```

調整呼叫方式：

```python
run(
    realtime=args.realtime,
    push=not args.no_push,
    summary_path=args.summary_json,
)
```

原本：

```python
_push_html(trade_date)
```

調整為：

```python
if push:
    _push_html(trade_date)
```

盤中模式因此不會每 15 分鐘建立 Git commit。

## 6. 執行摘要格式

輸出位置：

```text
logs/latest_summary.json
```

成功範例（`intraday`，只帶融資警示，不含任何評分/排名訊號——見 §7.1）：

```json
{
  "status": "success",
  "mode": "intraday",
  "started_at": "2026-08-26T10:30:00+08:00",
  "finished_at": "2026-08-26T10:31:25+08:00",
  "trade_date": "2026-08-26",
  "market_regime": "bull",
  "market_regime_label": "多頭",
  "margin_alerts": [
    {
      "stock_id": "2330",
      "stock_name": "台積電",
      "margin_pct": 5.2,
      "price_pct": -3.1,
      "days": 10
    }
  ],
  "warnings": [],
  "html_updated": false,
  "git_pushed": false,
  "duration_seconds": 85
}
```

成功範例（`close`，額外帶 `flow_watch`——純觀察的「今日籌碼動向」，見 §7.3/§7.6，
**沒有 `score`/`signal_type` 這類暗示評分排名的欄位**）：

```json
{
  "status": "success",
  "mode": "close",
  "trade_date": "2026-08-26",
  "market_regime": "bull",
  "market_regime_label": "多頭",
  "margin_alerts": [],
  "flow_watch": [
    {
      "stock_id": "2317",
      "stock_name": "鴻海",
      "net_buy_lots": 3200,
      "vs_avg20_ratio": 3.2,
      "turnover": 890000000
    }
  ],
  "warnings": [],
  "html_updated": true,
  "git_pushed": true,
  "duration_seconds": 92
}
```

失敗範例：

```json
{
  "status": "failed",
  "mode": "close",
  "error": "TPEx API timeout",
  "duration_seconds": 130
}
```

## 7. 通知規則

> **證據等級對應說明**（2026-08-26 新增）：`margin_alerts`（融資背離警示，
> `processors/performance.py::get_margin_divergence()` 的 `bearish` 清單）是這個排程系統裡
> **唯一**回測驗證過的內容（`screener/backtest.py` 的 `margin_bearish` 規則，D+5 避險命中 54%，
> 見 `docs/superpowers/specs/2026-08-25-chips-page-signal-audit-design.md` 總表），文案上一律
> 稱它「警示」不稱「訊號」或「推薦」。`flow_watch`（今日籌碼動向）是**純觀察**，只陳述已發生
> 的事實（買超金額/相對均量異常倍數/成交值），不做任何評分或排名邏輯，跟網頁 🟡 觀察用分頁
> 的定位一致。進貨分（`accumulation_score`）**第一版不進入這個系統**——回測顯示它勝率沒有
> 任何分數區間過半、最高分組在空頭市場完全沒有驗證樣本（2026-08-26 補跑
> `python main.py --backtest-accumulation` 的結果），等之後有更完整驗證再評估要不要收錄。

> 2026-12-06 Cody：`margin_alerts` 拿掉，不再進任何 Telegram 通知（54% 跟猜差不多，也沒說要做什麼）。
> 網頁籌碼頁的融資擴張表不受影響。

### 7.1 盤中發送條件

- **只在資料異常（`warnings`）出現、而且跟上次通知的不一樣時發**：資料來源失敗、行情／籌碼落後等
- 程式執行失敗走失敗通知（§7.5），網站推送失敗／恢復另外發一次（`notify_push_state`）

### 7.2 盤中不發送條件

- 沒有資料異常（市場狀態改變也不發）
- 資料異常跟上次通知的完全相同（異常解除後記錄會清掉，同一個異常再出現會再發）

### 7.3 收盤固定發送內容

- 市場狀態
- 今日籌碼動向（`flow_watch`）：買超金額排序 Top10，每檔附「是近20日法人平均買賣超（絕對值）的幾倍」
  跟「今日成交值」兩個脈絡數字（見 §7.6 格式）
- 哪個市場的三大法人還沒到（`flow_watch_missing`，有才寫：「三大法人：上櫃資料未到，晚上報告會補」）
- 資料完整性
- GitHub push 是否成功
- 網站連結

### 7.4 盤中通知範例（只有資料異常）

```text
台股盤中資料異常｜10:30

即時行情抓取失敗
```

### 7.5 失敗通知範例

```text
台股排程執行失敗｜15:02

模式：收盤更新
錯誤：TPEx API timeout
執行時間：2 分 10 秒

已保留 logs/scheduler.log
網站未推送
```

### 7.6 收盤摘要範例（含「今日籌碼動向」純觀察區塊）

```text
台股收盤摘要｜2026-08-26

市場狀態：多頭

── 今日籌碼動向（純觀察，非推薦）──
2317 鴻海
買超 3,200張｜近20日法人平均買賣超的3.2倍｜成交值8.9億

2454 聯發科
買超 2,100張｜近20日法人平均買賣超的1.4倍｜成交值15.2億

（僅陳述今日買超事實，不代表預測後續漲跌）

資料完整性：正常
網站已更新：https://coody0111.github.io/tw-sector-tracker/chips.html
```

## 8. 防重複機制

必須同時實作執行鎖與通知去重。

### 8.1 執行鎖

鎖定檔案：

```text
logs/scheduler.lock
```

規則：

- 有其他程序執行時，本次直接結束
- 避免上一輪超過 15 分鐘，下一輪又啟動
- 程序異常結束後，鎖必須能自動釋放
- 鎖定狀態要寫入 `scheduler.log`

### 8.2 通知去重

狀態檔案：

```text
data/notification_state.json
```

格式：

```json
{
  "last_signal_hash": "abc123",
  "last_market_regime": "bull",
  "last_notified_at": "2026-07-16T10:30:00+08:00"
}
```

只有影響通知內容的資料 hash 改變時，才發送盤中通知。

## 9. 環境變數

`.env.example` 預計新增：

```dotenv
FINMIND_TOKEN=your-finmind-api-token-here
TELEGRAM_BOT_TOKEN=your-telegram-bot-token
TELEGRAM_CHAT_ID=your-telegram-chat-id
SITE_URL=https://coody0111.github.io/tw-sector-tracker/
```

安全規則：

- `.env` 不得加入 Git
- Token 不得寫入 log
- Telegram 錯誤訊息不得包含完整 Token
- Token 外洩時必須透過 BotFather 撤銷並重建

## 10. Windows 排程

建立三個工作：

```text
TW-Sector-Intraday
TW-Sector-DailyClose
TW-Sector-Preopen（2026-10-26 加，見 §2.2b）
```

### 10.1 盤中工作

```text
觸發：週一至週五 09:00
重複：每 15 分鐘
持續：6 小時（09:00~15:00）
```

2026-09-07 前持續時間是 4 小時 45 分（09:00~13:45），13:45~15:00 收盤摘要之間是空窗期；
拉長到 6 小時後這段也會繼續輪詢——`run_scheduled.py::is_market_hours()` 同步拉長到 15:00，
但 TWSE 正式收盤仍是 13:30（`_MARKET_CLOSE` 常數保留原值僅供語意參考），13:30 後的輪詢是
監控緩衝、不代表市場還在交易；intraday 模式本身冪等，訊號沒變不會重複發 Telegram 通知。

### 10.2 收盤工作

```text
觸發：週一至週五 17:00（2026-12-06 從 15:00 改，等三大法人公布）
錯過排程：電腦恢復後立即執行
已經裝好的排程改時間（系統管理員 PowerShell）：
Set-ScheduledTask -TaskName "TW-Sector-DailyClose" -Trigger (New-ScheduledTaskTrigger -Weekly -DaysOfWeek Monday,Tuesday,Wednesday,Thursday,Friday -At "17:00")
```

⚠️ `close` 模式沒有「今天已經跑過」的防重複機制，只要成功執行就會無條件送一次收盤通知——
目前不能單純多加幾個 15:00 之後的 close 觸發當保險，會變成重複收到收盤摘要。

### 10.2b 開盤前訊息工作（2026-12-06 加）

```text
觸發：週一至週五 08:00
已經裝好排程的電腦新增這個工作（系統管理員 PowerShell）：
$P = 'C:\Users\Cody\Desktop\tw-sector-tracker'
Register-ScheduledTask -TaskName "TW-Sector-Morning" -Action (New-ScheduledTaskAction -Execute (Join-Path (Split-Path (Get-Command python).Source) pythonw.exe) -Argument "`"$P\scripts\run_scheduled.py`" morning" -WorkingDirectory $P) -Trigger @("08:00","08:15","08:30" | ForEach-Object { New-ScheduledTaskTrigger -Weekly -DaysOfWeek Monday,Tuesday,Wednesday,Thursday,Friday -At $_ }) -Settings (New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -StartWhenAvailable -WakeToRun -ExecutionTimeLimit (New-TimeSpan -Minutes 10)) -Description "台股開盤前訊息（夜盤＋美股＋台積電 ADR），週一至週五 08:00（08:15、08:30 失敗重試）" -Force
```

### 10.3 執行限制

- 桌電關機時無法盤中執行
- 桌電睡眠時排程設定了 `-WakeToRun`（2026-09-07 起，見 `scripts/install_scheduler.ps1`），
  時間到會自動喚醒電腦執行；喚醒後若又進入睡眠、任務執行到一半仍可能被中止（2026-09-07
  實測發生過：13:17 盤中正常跑完，之後電腦睡眠超過 3 小時，16:38 補跑收盤時執行到一半
  被中止，沒有產生 HTML、沒有 push、沒有通知）
- 桌電與筆電不可同時啟用正式排程，否則可能同時 push Git
- 正式排程應使用穩定的正式工作目錄，不應指向暫時性 worktree

## 11. 測試要求

### 11.1 單元測試

- Telegram 成功發送
- Telegram timeout
- Token 缺少時安全失敗
- 非交易日不執行
- 非盤中時間不執行
- 執行鎖生效
- 訊號相同時不重複通知
- 訊號改變時才通知
- `--no-push` 不執行 Git
- `main.py` 失敗時傳送錯誤通知
- 通知狀態檔損壞時能安全重建

### 11.2 人工驗收

1. 執行 `test-notify`，手機收到測試訊息。
2. 執行一次 `intraday`，不產生 Git commit。
3. 立刻再執行相同資料，不重複通知。
4. 模擬新訊號，手機收到通知。
5. 執行 `close`，HTML 更新並成功 push。
6. 工作排程器可以正常啟動且工作目錄正確。
7. 同時啟動兩次 runner，第二次應安全結束。
8. 中斷網路後，手機收到或在恢復後補送失敗資訊。

## 12. 實作順序

1. 建立 Telegram Bot 並設定 `.env`。
2. 實作 `notifications/telegram.py`。
3. 替 `main.py` 加入 `--no-push`。
4. 實作 `latest_summary.json`。
5. 實作 `scripts/run_scheduled.py`。
6. 加入執行鎖與通知去重。
7. 補齊單元測試。
8. 實作 `scripts/install_scheduler.ps1`。
9. 進行手機實機測試。
10. 啟用正式排程。

## 13. 第一版完成條件

以下條件全部成立才算第一版完成：

- Telegram 測試通知可送達手機
- 盤中每 15 分鐘排程可正常執行
- 非交易時間不執行爬蟲
- 盤中模式不 commit、不 push
- 相同訊號不重複通知
- 收盤模式可更新頁面並推送 GitHub
- 執行失敗時可收到錯誤通知
- 排程重疊時不會同時執行兩個 `main.py`
- Token 未出現在 Git、log 或錯誤輸出中

第一版完成後，再評估 LINE Messaging API、圖片通知、Telegram 指令查詢及雲端常駐執行。

## 14. Telegram 查股（2026-11-02）

- 常駐程式 `scripts/telegram_bot.py`，排程 `TW-Sector-TelegramBot` 登入時啟動、當掉每 1 分鐘重啟、不設執行時間上限。安裝：系統管理員 PowerShell 執行 `.\scripts\install_telegram_bot.ps1`。
- 用 getUpdates 長輪詢；只回 `TELEGRAM_CHAT_ID` 聊天室，其他訊息略過。處理到哪一則記在 `data/telegram_offset.txt`。
- 打股號或名稱 → 精簡 8 行（`notifications/stock_lookup.py`）；指令 /推薦 /一字鎖 /熱度 /報告 讀 `data/recommend_payload.json`。
- 只讀 DB；排程正在寫 DB 時回「資料庫正在更新，請 1～2 分鐘後再試」。電腦睡眠時不回，醒來後補回。
- log 在 `logs/telegram_bot.log`，不寫 Token 和訊息內文。

## 15. 盤中每 10 分鐘推上網站（2026-11-04）

Cody 要求盤中網站也要更新。本節取代前面「盤中每 15 分鐘」「盤中 `--no-push`、不建 Git commit」的描述：

- `TW-Sector-Intraday`：09:00～15:00 每 10 分鐘一輪（約 36 輪），`main.py --realtime`（不帶 `--no-push`），每輪有變動就 commit＋push。
- 盤中逾時 540 秒，避免一輪卡住擋到下一輪（排程 IgnoreNew）。
- git pull／push 有 120 秒逾時，逾時連整棵程序樹結束（`subproc.run_tree`）；要帳密直接失敗。
- 推送真的失敗（不含「沒有變動」）→ Telegram 發一次「網站推送失敗」，恢復時再發「已恢復」；連續失敗不重複發（旗標 `logs/push_failing`）。
- 執行鎖被同一個活著的 PID 持有超過最長逾時＋10 分鐘 → Telegram 發一次（`logs/scheduler.lock.notified`）。
- 改間隔後要重跑 `scripts/install_scheduler.ps1`（或直接改 `TW-Sector-Intraday` 觸發條件的 Repetition）。
