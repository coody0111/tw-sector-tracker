# 開發事故與自動檢查

**失敗 → 強制對照表**（新的一律 append）

| 日期 | 失敗 | 現在誰擋 |
|---|---|---|
| 11-25 | Pages 設定一直是 legacy，內部文件上網；歷史切換 404 | `scripts/check_pages_site.py`（Pages 部署前） |
| 11-26 | 交接檔被 prepend、master 被直接改程式、dev 被 push | `scripts/git_guard.py`（git hook） |
| 11-26 | FinMind／yfinance 混進每日流程 | `tests/test_data_source_boundary.py` |
| 12-01 | 改了字串，舊測試寫死舊字串，被 Debugger 退件兩次 | 交接前全套 pytest（「完成任務後」第 0 步） |
| 12-03 | 族群漲幅表跟熱度表重複（同一指標兩種算法） | `tests/test_index_generator.py::test_index_has_no_duplicate_metric_columns` |
| 12-03 | 有欄位的表不能排序 | `tests/test_ui_theme.py`（`NOSORT_ALLOWED`） |
| 12-05 | 頁首修好了，但不會重產的頁（每週籌碼、歷史存檔）一直是舊的 | 頁首版本 `<header data-ui>`＋每次推網頁前 `page_shell.refresh_pages()` 換新＋`healthcheck.py`「頁首版本」 |
| 12-06 | 收盤摘要單元測試全過，真資料一跑：ETF 沒名字、成交值少乘 1000、倍數用詞錯 | 鐵律 5＋`scripts/git_guard.py` 擋沒寫「實際產出」的交接 |
| 12-06 | 新外部來源（Yahoo 美股）可能被拿去抓台股，跟官方來源混用 | `tests/test_data_source_boundary.py`：Yahoo 只准 `scrapers/us_market.py`，該檔不准有 .TW／.TWO |
| 12-06 | 每週籌碼併進週五報告：已經產好的舊週五報告不會重產，連不到舊週報 | `weekly_chips_generator.sync_weekly_links()` 每次推薦發布冪等補連結＋測試 |
| 12-06 | 集保資料日的報告先發、融資晚到，本週籌碼永遠沒進報告 | `main._weekly_done()`：沒有本週籌碼就不算發布完成，下次排程重跑＋Telegram 補發重點 |
| 12-05 | Mac 上 githooks 沒有執行權限，守門程式默默沒跑；加權限後內建 Python 3.9 又讀不懂型別註記 | `tests/test_git_guard.py`（hook 權限 100755、3.9 可解析） |
| 12-06 | 改測試期望值時把註解插在 assert 中間，`in handle(...)` 被吃掉，只剩 assert 非空字串、永遠通過 | `tests/test_no_vacuous_asserts.py`（assert 常數就擋） |
| 12-08 | 電腦被排程叫醒後幾分鐘又睡回去：分點回測卡 8 小時；盤中排程整天沒跑 | `keep_awake.py`：排程（`run_scheduled.py`）跟分點回測執行中擋睡眠＋`tests/test_keep_awake.py`。**執行之間的睡眠擋不了**：交易日別讓電腦睡眠 |
| 12-09 | 盤中排程漏跑一整天沒人發現（12/08） | `run_scheduled.intraday_shortfall_message`：收盤那輪數盤中輪數，< 25 輪發 Telegram |
| 12-09 | 實盤連虧 7 週（56 筆 −1.43R）沒人發現，Cody 叫檢討才看到 | `recommend.scorecard.drift_note`：最近 20 筆平均 R < 0 → 推薦頁＋Telegram 警告 |
| 12-09 | 測試真的連 TWSE／Yahoo；測試寫了真的 docs/report.html（在 master 跑會蓋掉正式網站） | `tests/conftest.py`：連外部網路直接失敗；pytest 跑完 docs/ 有變動整輪失敗 |
| 12-13 | 回測沒自查程式、沒做顯著性就說「有用／最穩／買點」，Cody 追問才發現兩個程式錯、結論只剩一個站得住 | research/verdict.py 等級欄（回測報表必附）＋鐵律 8 |
| 12-15 | 研究腳本搬進 repo，b1b2 從原始資料夾讀 DB，桌電剛好有複本跑得過、筆電一定壞 | `tests/test_research_chips_paths.py`（不准寫死路徑、DB 只從 DATA 讀） |
| 12-16 | CSS 的 `CF` 被 Python 當八進位跳脫寫成看不見的 0x15，頁面圓點變「CF」（截圖才發現） | `tests/test_source_hygiene.py`（.py 不准有控制字元） |
| 12-16 | 頁首加讀 `settlement.json`，pages.yml 沒 cp 進 _site，部署前檢查擋下整次部署才發現（本機測試、Debugger 都沒涵蓋 pages.yml） | `tests/test_check_pages_site.py::test_pages_workflow_copies_every_file_the_topbar_reads` |
| 12-16 | 頁首搜尋打異體字「淩華」或全名「凌華科技」找不到凌華（測試只用一字不差的股名） | `tests/test_ui_theme.py::test_header_search_folds_variants_and_full_company_name` |
| 12-17 | 搜尋又被 Cody 抓到找不到：全形數字「２３３０」、貼上結果文字「6166 凌華」；首頁載入清單那幾秒打字沒反應（測試只用半形、單純輸入） | `tests/test_ui_theme.py::test_header_search_fullwidth_and_code_plus_name`、`::test_header_search_says_loading_before_index_arrives`；搜尋改動要用線上頁跑一輪各種輸入法輸入 |
| 12-17 | Cody 一直說首頁搜尋找不到、頁首大小不同，我用網站重現不出來：他是直接開電腦裡的 `file:///…/docs/index.html`，Chrome 不讓本機檔 fetch 資料檔（搜尋、結算條、個股籌碼都讀不到） | `test_header_search_explains_local_file_and_links_to_site`：本機開檔時搜尋框直接說明並連到網站同一頁；**Cody 回報重現不出來時，先問網址列整串網址** |
| 12-18 | 週／月 K 的 MACD 只拿 1 年資料暖機，950 檔裡 59 檔 MACD 線正負號反了（6166 網頁 +0.60、正確 −1.48）。測試只比「網頁＝同一份 json 重算」，沒比「用長期資料算」 | `tests/test_stock_chips_data.py::test_week_month_carry_warmup_closes_for_macd`（json 帶 6 年暖機收盤）＋首頁測試「暖機＋週收盤」；**指標類數字要跟用完整歷史算的對答案** |
| 12-18 | 興櫃測試 patch 了 `UNIVERSE_PATH`，但函式預設參數在定義時就綁死真路徑，測試寫進真的 `data/emerging_universe.csv`（在 master 跑會蓋掉興櫃清單）；上市櫃個股 json 清舊檔會把同資料夾的興櫃 json 刪光 | `tests/conftest.py` data/ 防護（測試改到 repo 的 data/ 整輪失敗，排程執行中只提醒）＋預設路徑改成呼叫時才讀；`test_publish_keeps_emerging_json_in_same_folder` |
| 12-19 | 圖牆回測把持平 MA5 判成下彎，3R 等號漏記，盤中進場同棒觸雙線誤記未達 | `tests/test_wall_backtests.py`（均線換入移出價、開盤與最高價等號、同棒與隔夜持倉、CSV 未知值） |
| 12-20 | 合筆電：筆電新測試 `read_text()` 沒給 encoding，Mac 過、桌電 cp950 讀中文 8 個失敗（12-18 合筆電也踩過同類） | `tests/test_source_hygiene.py::test_read_text_always_names_encoding`（全 repo `read_text()` 一律寫 encoding） |
| 12-24 | 合筆電：`write_text()` 沒給 encoding，桌電用 cp950 寫、UTF-8 讀就炸 | `tests/test_source_hygiene.py::test_write_text_always_names_encoding` |
| 12-26 | 合筆電 L1／L2：測試用 subprocess 跑 node、`text=True` 沒給 encoding，桌電送 cp950，中文或「−」直接 UnicodeEncodeError | `tests/test_source_hygiene.py::test_node_subprocess_text_names_encoding` |
| 12-28 | 官方來源明明有日期卻被丟掉，改拿 2330 收盤價猜「市場更新了沒」；2330 平盤，整輪收盤退回前一交易日，首頁、形態、動能、Kell 都停在舊的一天，健檢還全 ✅ | 猜測邏輯已刪，只比 `quote_date`：`tests/test_main.py::test_run_decides_market_day_only_from_quote_date`、`tests/test_quote_date.py`；`healthcheck.py`「頁面日期」 |
| 12-28 | 形態訊號「連續 2 次不利」照掃描次數累加，盤中 20 分鐘就判失敗，128 筆在訊號當天被判掉 | 改從每日收盤重算、盤中不判：`tests/test_patterns.py::test_same_day_rescans_never_count_as_two_days`。**會跨日累計的數字一律從每日資料重算，不准每跑一次加 1** |
| 12-29 | 收盤排程已知今天是交易日，來源卻還給前一天的行情時，`main.py` 當成休市：不重試、結束碼 0、發前一天的摘要（Debugger 找到，還沒真的發生過） | 收盤排程帶 `--require-today`，不是今天的報價一律不算數、回 75 重試：`tests/test_quote_date.py::test_scheduled_close_waits_*` |
| 12-29 | 晚上只更新首頁主表的熱度，Top 10 方塊停在前一天：38 個族群有 36 個跟主表不同，排名也錯 | 整頁產生與 `patch_index` 共用 `heat_section.apply_tile_heat`；`tests/test_heat_page.py::test_patch_updates_top10_same_as_full_regeneration` 比對兩條路的整頁內容必須一模一樣。**同一個數字在頁面出現兩處，更新時要一起換** |
| 12-29 | 10/27 起 42 天的收盤檔存的是即時報價，沒有最後成交價的股票存成買價（12/29 有 78 檔跟官方不同）。8/31 只夾回高低價之間，錯價變得更難發現；12/28 Debugger 抓到上市部分只列建議，沒有往上報 | 收盤那輪只寫官方收盤，沒公布就重試；盤中不能蓋掉官方收盤：`tests/test_quote_date.py::test_close_run_*`、`test_realtime_run_never_overwrites_official_close`；`healthcheck.py`「收盤來源」。**看到官方數字對不上，一律當數據問題處理，不列建議** |
| 12-30 | 收盤那輪沒跑成時，晚上推薦照用 14:59 的盤中報價（11/30、12/01 發生過） | 發布前 `main._ensure_official_close`：不是官方收盤就補抓，補不到連期限過了也不發；`tests/test_main.py::test_publish_never_uses_intraday_prices_even_after_deadline` |
| 12-30 | 備援 API 除權息日把漲跌補成 0，被當成有參考價；補正指令拿前一筆收盤猜除權息基準（6230 +1.18% 變 +2.38%） | 只認即時來源自帶的參考價 `official_prices.live_refs`，沒有就不寫並警告；`test_close_run_does_not_trust_fallback_change_on_ex_dividend_day`、`test_backfill_uses_live_reference_already_in_the_file`。**改正式資料前，先在複本完整試跑並比對** |
| 12-30 | 上櫃減資、變更面額不在事件表，騰雲 1 拆 4 被當成大跌 75%、融資暴增 244%；近 N 日漲跌用原始收盤 | 事件表補兩張官方表；多日漲跌一律用 `recommend.data.adjusted_close`；`tests/test_close_check.py`。參考價跳動超過 5% 又沒有事件，收盤 Telegram 會提醒 |
| 12-30 | 錯的收盤存了兩個月，沒有任何通知 | 收盤那輪重抓前一天官方收盤逐欄核對（`scrapers/close_check.py`），不一致就進 Telegram；修正用 `python main.py --refetch-close 日期` |
| 12-30 | 用「沒報錯、測試全過」當成驗證通過 | `scripts/git_guard.py`：報告「### 實證」五格沒填滿、或標題認不出來就擋；`tests/test_git_guard.py::test_report_without_real_evidence_is_blocked` |
| 12-31 | 實證寫比 1 筆差 2 筆，或故意放錯沒抓到卻勾通過 | `scripts/git_guard.py` 核對筆數與反向測試結果；`tests/test_git_guard.py::test_evidence_outcome_and_counts_in_hook` |
| 12-31 | R1 比對筆數同時填 1,000 與 0，舊檢查忽略零值 | `scripts/git_guard.py` 先按欄名攔重複，再驗值。回歸測試 `test_duplicate_count_rejected_before_validation` 涵蓋兩種順序和三種結論。 |
| 12-31 | 長表先列前 20 檔，排序後還是原本那 20 檔（推薦頁早就處理過，逆轟頁沒照抄） | `tests/test_momentum_generator.py::test_long_tables_refold_after_sort`（用 node 跑真的程式）。**表格有收合又能排序，排序後要重挑** |
| 12-31 | 12/30 新增上櫃減資、變更面額兩個來源，個股資料的標記對照表沒跟著加：19 檔圖上沒標「減／面」，持股檢查也漏掉停損換算 | 每個會寫進事件表的來源都要有標記：`tests/test_stock_chips_data.py::test_every_event_source_has_a_chart_mark` |
| 12-31 | 形態掃描只抓 90 個日曆天，連假多時湊不滿 62 根，三角形、楔型 10/27 起全市場都偵測不到；VCP、多頭拐點要 70／80 根，從來沒出現過，頁面卻寫「目前沒有符合的標的」 | `tests/test_patterns.py::test_scan_window_is_full_even_when_holidays_leave_61_days_in_90`、`test_every_running_detector_gets_enough_bars`。**某一類長期 0 筆，先查是不是根本算不出來** |
| 12-31 | 富邦換主機，分點 12/30 起全部抓不到，只寫在 log；沒收到離場提醒，看起來像沒有離場 | 收盤 Telegram 的「資料完整性」會寫出來：`tests/test_main_branch.py::test_close_run_reports_branch_outage_and_partial_failure` |
