# 興櫃股：搜尋＋自選＋均價圖（2026-12-18）

Cody 12-18：「高明鐵?」→ 搜尋找不到，因為網站只收上市／上櫃。Cody 選「加興櫃：搜尋＋自選＋K 棒」，Q1～Q5 全照建議。

## 1. 目標與非目標

**做**：全部興櫃股（目前 379 檔）可以：
- 頁首搜尋找到 → 個股頁 `chips.html#stock=代號`
- 加自選股（網頁、Telegram `+代號`）
- 看圖：均價線＋高低區間＋成交量＋MACD（日／週／月）
- Telegram 打代號查股

**不做**：族群排行、熱度、推薦、形態掃描、收盤摘要、出場提醒（興櫃量小、價格口徑不同，混進去會扭曲數字）。

## 2. 資料（全部官方來源：櫃買中心）

| 用途 | 來源 | 欄位 |
|---|---|---|
| 每日 | `https://www.tpex.org.tw/openapi/v1/tpex_esb_latest_statistics`（全體一次，約 16:30 更新） | Date（民國）、SecuritiesCompanyCode、CompanyName、PreviousAveragePrice、Highest、Lowest、Average、LatestPrice、TransactionVolume（股） |
| 歷史回補 | `https://www.tpex.org.tw/www/zh-tw/emerging/historical?code=代號&date=YYYY/MM/01&response=json`（每檔每月一次） | 日期（民國）、成交股數、成交金額、最高、最低、均價、筆數 |

- **興櫃沒有開盤價、收盤價**（歷史只有高、低、均價）。一律用**成交均價**當價格，日 K 也不用 LatestPrice（歷史沒有，接不起來）。
- 興櫃官方漲跌就是跟前一日均價比，所以漲跌＝均價 ÷ 前一日均價 − 1。
- 新表 `emerging_prices(stock_id, date, high, low, avg, volume, amount)`，**不寫進 `daily_prices`**：上市櫃的所有計算只讀 `daily_prices`＋`stock_universe.csv`，興櫃自然不會混進去。測試擋（§6）。
- 名單 `data/emerging_universe.csv`（stock_id, stock_name）：每次每日抓取用當天全體名單覆寫。已轉上市櫃的股票會從名單消失，舊資料留在表裡、不再發布。
- 沒有除權息還原：`corporate_events.csv` 只有上市櫃。日／週／月都是原始均價，圖下標「原始價（興櫃沒有還原資料）」。
- **每日更新**：收盤那輪（17:00）抓一次。資料日期不是預期交易日 → 這輪不寫、等下一輪（鐵律 7）。
- **回補**：`python main.py --backfill-emerging 24`（月數，預設建議 24＝2 年）。每檔每月一次、間隔 0.3～0.8 秒隨機，約 9,000 次。只寫 `emerging_prices`。回補會連外部網站，**Cody 同意後才跑**。

## 3. 發布（`docs/stocks/`）

- `docs/stocks/<代號>.json` 跟上市櫃同一個資料夾，`market: "emerging"`：
  - `avg`：1 年日線 `[日期, 高, 低, 均價, 量(股)]`
  - `wk`／`mo`：1 年週／月線 `[期間第一個交易日, 高, 低, 均價, 量]`；週／月均價＝成交金額合計 ÷ 成交股數合計（量加權）
  - `wk_warm`／`mo_warm`：顯示區間前的週／月均價（只給 MACD 暖機，暖機起點跟上市櫃同一個 `_warmup_start` 規則，但回補只有 2 年就只有 2 年）
  - `shareholder`：集保大戶（有的話，見 §5）
  - 沒有法人、融資、董監、分點欄位
- `docs/stocks/_emerging.json`：`[{stock_id, name}]`，給頁首搜尋用。**不放進 `_sectors.json`**（那是主族群比較表，興櫃沒有主族群）。
- 跟上市櫃一樣，資料日期沒變就不重寫。

## 4. 畫面

- **頁首搜尋**：同時讀 `_sectors.json`、`_emerging.json`，興櫃結果後面標「興櫃」。`_emerging.json` 讀不到不影響上市櫃搜尋。
- **個股頁**（`chips.html#stock=代號`）：
  - 上排 `日｜週｜月`，日線區間 3／6／9／12 個月照舊
  - 價格：均價線＋每天一條高低細線（Lightweight Charts BarSeries，開＝收＝均價，所以只看得到高低區間跟均價刻度）
  - 成交量、MACD（用均價算；日線用全部 1 年＋暖機）
  - 圖下說明「興櫃沒有開盤、收盤價，用成交均價」
  - 籌碼區：集保大戶有就顯示；三大法人、融資融券、董監、分點寫「興櫃沒有這項資料」
- **自選股**：網頁目錄加入興櫃（族群欄顯示「興櫃」），卡片價格顯示均價跟漲跌。圖用同一份均價圖。
- **Telegram**：`+4573` 可以加入；打 `4573` 或 `高明鐵` 回均價、漲跌、高低、量，標「興櫃」。

## 5. 集保大戶

TDCC 查得到興櫃（12-18 測過 4573：400 張以上 44.93%）。每週集保抓取的名單加入興櫃，大約多 36% 請求、跑得比較久。只顯示在興櫃個股頁，**不進每週籌碼報告的排行**（報告只看上市櫃）。

**實作定案（12-18）**：興櫃集保存在另一張表 `emerging_shareholder`，不寫進上市櫃的 `shareholder`——`shareholder` 有很多讀取端
（週報排行、`get_shareholder_top`、族群大戶增減）沒有篩股票池，混進去就會被排進去。收盤那輪只抓 TDCC 最新一週、已經有了就不抓，
不另外回補舊週（要舊週再說）。表名只准 `storage/emerging.py` 出現（`test_data_source_boundary` 擋）。

另外：個股頁標題列加「＋自選」（上市櫃、興櫃都有；跟首頁同一份清單），因為興櫃不在首頁，網頁上只能從個股頁加入自選。

## 6. 驗收

- 測試：
  - `test_data_source_boundary`：新抓取程式只准出現在 `scrapers/tpex_emerging.py`
  - 上市櫃的計算不讀 `emerging_prices`：靜態掃描，只准興櫃發布、Telegram 查股、回補、每日抓取這幾處讀這張表
  - 均價週／月彙總：量加權、跨週、跨月
  - 頁首搜尋：只讀到 `_sectors.json` 也正常、兩份都讀到會合併
  - 個股頁：興櫃 json 畫均價圖、沒有的籌碼項寫說明
  - Telegram：`+4573` 加入、打代號查得到
- 實際產出：抓今天的每日資料＋回補 4573 一檔 3 個月（寫到 scratchpad 的 DB 複本，不寫 master），產 json，用無頭 Chrome 看個股頁、搜尋、自選股。
