# 工作紀錄：任務 P 形態頁改以 Kell 為主

- 規格：`docs/design/specs/2026-12-30-pattern-page-kell.md`（Cody 2026-12-30 選 A）。實作：筆電 Claude Code；驗證：筆電 Debugger。
- 沿用：`kell_plan.pivot`／`checks`、`kell_scan.add_stock` 的快照、`pattern_wall.card` 與 `WALL_JS` 的圖、`kell_panel`、研究總覽整段。沒有新增第二套畫圖。
- 已知的坑：
  - 桌電 12-30 也把個股資料版本升到 7（連買天數），跟任務 K 撞號，合併時改 8；不改的話 Kell 新規則不會重產。
  - 任務 K（`c0b9c60d0`）桌電還沒收，這次會一起收。
  - `docs/*.html`、`docs/stocks/` 不在筆電改，桌電重產。

## 進度
- 12-30｜合併桌電、全套 2,170 過｜乾淨起點｜實作
- 12-30｜實作＋測試｜全套 2,181 過、1 略過；13 種弄壞規則的改法全部抓到；整理區關鍵價用另一份算法核對 33 檔 0 差異；1440／390 圖上文字 0 重疊、0 超出｜交 Debugger
- 規格外的小決定：Kell 兩頁圖預設 3 個月（6 個月時關鍵價線擠成一點看不到），其他形態維持 6 個月；桌機一排 3 張（原本 4 張，字太小）；Kell 兩頁不顯示「形態線／Kell」切換。
- `CLAUDE-*.md`、`2026-12-23-workflow-v2.md` 有另一個對話的未提交修改，本任務沒有動、沒有提交。
- 12-30｜Debugger 退件（報告 `984de2b2d`）：碰停損的股票會變回已突破，停損變低｜已修：突破那天內縮 K 棒還有效就一路以它為準（過期也不換，同類一起修）；兩個 🟡 也改｜複驗 P-R2

## 目前狀態（12-30，給 PM 跟進）
- 已定需求：Cody 選 A（整理後站回補上整理區關鍵價）；兩個名稱一起改；頁面以 Kell 為主。細節看規格。
- 目前步驟：退件已修，等複驗（P-R2）。還沒推 `laptop`，還沒上線。
- 已交給：筆電 Claude Debugger（對話 `tw-sector-tracker-debug-worktree-ae`）。沒有交給 Codex Debugger 或 Codex Dev。
- 分工（Cody 12-30，PM 轉達）：Cody 直接向 Claude Dev 提需求；Codex PM 跟進與轉達；Codex Dev 討論邏輯完整性；Claude Debugger 驗功能；Codex Debugger 獨立驗證與回測。已交辦的不重派，不啟動正式回測。
- 待轉達：①桌電還沒收任務 K（`c0b9c60d0`），P 通過並推送後一起收；②桌電 12-30 的個股資料版本也是 7，收件後必須是 8，否則 Kell 新規則不會重產；③發佈前要 Cody 同意。
- 阻礙：無。
- 待確認：`CLAUDE-*.md`、`2026-12-23-workflow-v2.md` 的未提交修改由誰提交。
