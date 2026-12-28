# N2 持股檢查（我的研究頁）· 工作紀錄

新對話先讀這份就能開工。規則以 `docs/design/specs/2026-12-24-kell-trade-plan.md` **§13** 為準，連帶讀 §5、§12。畫面照 `docs/design/mockups/2026-12-26-kell-holdings.html`。

## 開工摘要
- 狀態：Cody 2026-12-26 核准。2026-12-28 Cody 改由**筆電 Codex** 擔任 Developer（原本寫 Claude Code），另一個 Codex 對話當 Debugger。只做 N2，不做回測（N3）。
- 要做：「我的研究」頁上方加持股檢查；接回個股頁的風險試算；§13.5 三項 N1 修正。
- 樣稿比規格少的部分以規格為準：盤中最低價判斷碰停損與「已處理」、停損設定日、除權息確認、備份還原、手填現價、已賣出紀錄、表格排序。
- 用詞：不寫買進、賣出指令；「已碰停損：照你原本的計畫處理」。標「還沒回測」。

## 先沿用這些，不另寫一份
| 要什麼 | 在哪裡 |
|---|---|
| 我的研究頁 | `export/watchlist_generator.py`、`tests/test_watchlist_generator.py` |
| 自選股瀏覽器儲存寫法 | `export/index_generator.py`：`WATCHLIST_KEY`、`readWatchlist` |
| 數字解析、股數試算、欄位、儲存 | `export/kell_plan_view.py`：`kpNumber`、`kellShares`、`_skvBindPlan` |
| 每檔現價、EMA、上限、延伸、紅燈 | `stocks/<代號>.json`：`close`、`kell.ema`、`kell.plan`（`cap`、`total_cap`、`items`）；興櫃用 `avg` |
| 除權息事件與還原 | 個股 json `events`；`processors/kell_plan.py` 的換算與 `recommend/ticks.py` 取檔位 |
| 缺月檢查 | `processors/kell_plan.py`：`market` |
| 頁首、共用樣式、排序 | `export/ui_theme.py` |

## 已知的坑
- N1 抓過：突破後仍用關鍵價當成交價，股數多算（R1）。金額類算式要拿實際成交價反算一次。
- 缺資料不可當 0：任一檔沒停損、沒現價，帳戶合計就是「—」。
- 測試、樣稿、截圖、紀錄一律用假持股。使用者的持股、金額不可寫進任何檔案（repo 公開），也不要去讀瀏覽器裡的資料。

## 規矩
- 開工先 `python3 scripts/dev_flow.py start`，合進桌電最新的 master 再動手。
- `bug-reports.md`、`debug-tasks.md` 只讀最下面一則；不讀舊對話。
- 開發中只跑相關測試，做完跑一次全套：`.venv/bin/python -m pytest -q`，可分組並行。
- 只在 `laptop` 分支；不動 master、`.env`、DB、排程、`docs/*.html`；不跑會推送的 `main.py`。
- 工作區有兩個不是你的未追蹤檔（`..tw-sector-tracker-debugCLAUDE.md`、`2026-12-25-reviewer-pilot-plan.md`），不要動、不要加入。
- 做完產生預覽（沿用 12/23 快照），開新的埠，390／1440 寬檢查後**停下**：不 commit、不 push、不交驗證，等 Cody 看版。

## 必測
照規格 §13.6，另加：
- 一檔已碰停損時，個股頁不給新股數；處理完恢復。
- 自動帶入 N1 的五個數字與持股檢查頁的合計一致；手動改過後不被蓋掉。
- 沒填任何持股時，N1 的行為與現在完全相同。

## 進度（往下加，每完成一步寫一行：日期｜做了什麼｜結果｜下一步）
- 2026-12-28｜桌電查核：GitHub 上沒有 N2 程式；改交筆電 Codex｜尚未開工｜下一步：筆電 start 後實作
