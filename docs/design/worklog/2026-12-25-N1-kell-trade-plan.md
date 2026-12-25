# N1 Kell 交易計畫（個股頁）· 工作紀錄

新對話先讀這份就能開工。規則以 `docs/design/specs/2026-12-24-kell-trade-plan.md` 為準，**先讀 §12，再讀 §11、§10、§5～§8**；衝突時 §12 優先。畫面照 `docs/design/mockups/2026-12-25-kell-trade-plan.html`。

## 開工摘要
- 狀態：Cody 2026-12-25 核准開始第一批，改由 Claude Code 擔任 Developer（Codex 額度快用完）。只做 N1，不做持股檢查（N2）與回測（N3）。
- 要做：個股頁大圖下方加「條件核對」「風險試算」，大圖畫關鍵價（黃）與停損（紅）兩條線，文字直接寫在線旁。
- 每筆風險預設總資金 0.25%，可改；推薦頁的 1% 不動。
- N1 還沒有持股明細：現金、現有持股市值、現有持股的停損合計由使用者填，沒填就不給股數，可明確填 0；同檔已有持股也要能填。
- 不寫買進、可買、建議買，也沒有「條件都符合」總結。標「還沒回測」。

## 先沿用這些，不另寫一份
| 要什麼 | 在哪裡 |
|---|---|
| 階段、內縮 K 棒、週線 | `processors/kell_stages.py`：`build`、`candles`、`weekly`（內縮棒要在裁成 8 個之前取） |
| 真實波幅平均 | `processors/kell_scan.py`：`range_contracting`，抽出共用算法 |
| 跳動單位 | `recommend/ticks.py`：補「往下一檔」，處理跨級（50 → 49.95） |
| 個股 json、還原價、事件 | `export/stock_chips_data.py`（改欄位要升 `SCHEMA_VERSION`） |
| 個股頁、大圖與標記 | `export/stock_chips_view.py`（約 611 行起）、`export/stock_chart_js.py` |
| 總資金儲存 | `export/recommend_generator.py`：`CAPITAL_KEY`，讀同一個瀏覽器鍵 |
| 加權歷史 | `main.py`：`_taiex_history`（現抓 5 個月，週線要至少一年） |

## 規矩
- `bug-reports.md`、`debug-tasks.md` 各約 1 MB，**只讀最下面一則**。先用 `rg -n` 找位置再讀需要的行。
- 開發中只跑相關測試，做完跑一次全套：`.venv/bin/python -m pytest -q`。
- 只在 `laptop` 分支；不動 master、`.env`、DB、排程、`docs/*.html`；不跑會推送的 `main.py`。
- 不把使用者的持股或金額寫進程式、測試、文件（repo 公開）。
- 做完產生預覽（沿用 12/23 快照 `3a7f9fad5`），390／1440 寬檢查後**停下**：不 commit、不 push、不交驗證，等 Cody 看版。

## 必測
- 沒有內縮棒、逾 5 個交易日、已突破、已離關鍵價 5% 以上、停損距離 5%／8% 邊界、碰到停損。
- 股數五個限制各自成為最小值；現金 0、持股超過 30% 紅燈上限、沒填、價差 ≤ 0。
- 除權息後關鍵價與停損換算；興櫃、缺加權、缺還原資料顯示「—」。
- 截斷到第 n 日與全歷史算到第 n 日相同。

## 進度（往下加，每完成一步寫一行：日期｜做了什麼｜結果｜下一步）
