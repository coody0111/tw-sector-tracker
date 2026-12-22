# 桌電研究待辦執行單（2026-12-22，筆電 Claude Code 規劃）

Cody 確認：等這幾項回測結果出來再一起討論（12-21）。本單只跑研究，不改網站程式、不上線任何結論；上線與否等筆電規劃。

## 共同規則
- 全部是唯讀回測：`TW_DATA_DIR` 指向 master 的 `data/`，不寫 DB、不推網頁、不送 Telegram。
- 每個結論附 `research.verdict` 等級，措辭照 CLAUDE.md 鐵律 8（只有「可信」能說有用）。
- 報告前自查：缺值取反（`~cond` 遇 NaN）、去重與分組先後、未來資料、倖存者偏差，並手算一筆對答案。
- 結果 commit 進 `research/`，`research/due.csv` 對應列的 `done` 填完成日期。
- 交桌電 Debugger 抽查程式與結果，✅ 後照一般流程發佈到 master。

## 待辦（對應 research/due.csv）
1. **熱度回測等級檔**：`research/results/heat_v2_grade.json` 已在 master（「沒有證據」，2025-12-12～2026-11-19）。確認無誤後填 done。
2. **剛轉強分級**：跑 `research/chips_backtests/grade_turn.py`，commit `research/results/turn_strong_grade.json`。規格 `docs/design/specs/2026-12-19-turn-strong-grade.md`。
3. **崩跌週大戶重跑**：照 `docs/design/specs/2026-12-16-batch3-alerts.md`，`bt_bigholder.py` 崩跌週組加 3,000 萬成交值門檻，核對股本 ±0.3% 邊界，等級常數照實更新。
4. **9105 漲停核對**：用 `corporate_events.csv` 查 9105 在 2026-05-25 的官方漲停價，判斷是否一字鎖漲停，結果寫進形態掃描回測報告。
5. **形態掃描兩套規則正式回測**：C2 與 C2-R1 已在 master，可以直接跑 `research/wall_backtests/bt_wall.py`（規格 `docs/design/specs/2026-12-18-wall-backtest.md`，含 §6 逆轟對照組）。**只跑一次**：主設定加規格列出的敏感度組，跑完不准改參數重跑；報告寫明總共試了幾組參數。

## 完成後
回報 Cody「研究待辦跑完」，Cody 回筆電由 Claude Code 依等級整理並規劃形態掃描呈現與改版第 2 期。
