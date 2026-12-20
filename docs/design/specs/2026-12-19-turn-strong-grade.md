# ④ 剛轉強標記：用 verdict.grade() 重算（需求規格＋實作計畫）

狀態：Cody 12-16 Q7 定案「先用 `verdict.grade()` 重算，只有『可信』才上線」；施工順序第 ④ 項。Cody 12-19「繼續請 Codex 做其他事情」→ 交實作。
本次**只做研究分級與結果檔**，不上線標記；上不上線看結果，由 Cody 決定（結果是「可信」才會提）。

## 1. 定義（不改，沿用 `2026-12-05-site-redesign.md` §5.3）

三條件同時成立：族群 5 日漲幅名次比 5 個交易日前進步 ≥ N 名；成員 5 日上漲家數比例 ≥ B；成員近 5 日成交值合計比前 20 日平均（不含近 5 日）高 ≥ 30%。
實作照 `recommend/sector_heat_v2.py` 與 `scripts/bt_sector_heat_v2.py` 現有函式，不重寫公式。

## 2. 事前登記

- **主設定**：N = 10、B = 60%、成員流動性門檻 1 億（spec §5.3 原值＋現行門檻）。**等級結論只對主設定下。**
- 其他組合（N 5／10 × B 50%／60% × 流動性 1 億／5,000 萬／3,000 萬，共 12 組，含主設定）全部列出等級，只當敏感度，不另挑。
- 評分指標：觸發後 **10 日超額報酬**（族群等權報酬 − 同日全族群平均；spec §5.4 採用標準就是看 10 日），用 `research.verdict.grade(values, dates)`。5 日、20 日也列等級當輔助。
- **重疊處理**：同一族群觸發後 10 個交易日內再觸發，只算第一次（主設定用這個）；另列不去重版本對照。月群集 t 已處理同月相關，去重是為了避免同一波行情重複計數。
- 另列「排除 2026-11-24 前後 20 日」版本（spec §5.4 原有要求）。
- 報表最前面寫「共試幾組」。

## 3. 實作計畫（Codex）

1. 新增 `research/chips_backtests/grade_turn.py`，寫法比照同資料夾 `grade_heat.py`（`_paths` 的 `DATA`、`load_panel(..., allow_writable_fallback=False)`、只讀）。輸出：
   - `research/results/turn_strong_grade.json`：主設定的 `grade()` 結果＋各組合表＋去重／不去重＋排除 11-24 版本、資料期間、產生日期。
   - Markdown 摘要印到 stdout（桌電跑時貼進 `research/` 報告）。
2. 純函式部分（觸發列、去重）放在可測的位置，`tests/` 補測試：去重 10 日邊界（第 10 日不算、第 11 日算，依你實作的計數方式寫清楚）、缺值不被 `~` 翻成 True、組合數 = 12。
3. 筆電試跑：筆電 DB 只到 2026-10-22、沒有 `corporate_events.csv`，若無法跑就寫明、只跑測試；能跑的話輸出標「筆電試跑，非結論」，**不要 commit 筆電產生的 json**。
4. `research/chips_backtests/README.md` 補桌電執行指令（同 `grade_heat.py` 那段）。
5. 全套 pytest → commit → 交筆電 Debugger（驗定義與 §5.3 一致、事前登記數字被測試鎖住、只讀、手算一個觸發日）。
6. 桌電：產出正式 `turn_strong_grade.json` 後，Claude Code 照等級措辭整理給 Cody。

不改頁面、不改推薦、不寫 DB、不跑 main.py。
