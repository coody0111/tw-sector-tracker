# 筆電回測自動交接

Cody 要求 Claude Dev 回測完成後自動交 Claude Debugger 與 Codex Verifier，再交 Codex Dev。PM 追蹤退件和三方結果。此任務只接驗證流程，沒有授權 N3 正式回測、資料抓取或發布。

- 入口、操作與限制見 docs/design/backtest-review.md。沿用現有五個 Orca 對話與工作區，不另開代理。先執行 check，再由 Claude Dev 以 run 包住原核准指令。直接跑舊指令無法觸發，沒有監看整台電腦。
- 本機唯讀 check 找到 pm、dev、debug、verify、review。未發真實回測通知。模擬拒絕重名、跨區、空證據、舊輸出、回測失敗、指紋變更及通知逾時，另測受阻後續驗及退件。
- 隔離真 Git 三工作區，使用模擬 Orca。兩個程序同時回報，復送後仍為 5 則，依序 PM、Claude Debugger、Codex Verifier、Codex Dev、PM。證據在 /private/tmp/bt-review.cegbEemk/ 的 smoke.py、sent 和 demo/.git/backtest-review。測試用合成輸出，不含回測績效。
- 角色由工作區和對話標題比對，不能證明填報人身分或結果真實性。PM 須核對。桌電無此路由，正式資料只在桌電時回報 blocked。下一步由獨立驗證者檢查流程，不派真實回測。

## N3 第 4 版 §9.3 與入口退件 be29efd47

- PM 已轉達 Claude Dev 的需求。只改交接工具，未執行 N3、未核准試跑。筆電用 `run --scope n3-trial`，原完整核對明列 `--scope full`，舊無範圍批次可查不可續送。工作紀錄檔名含獨立 N3 標記時拒用 full。子程序可讀 BACKTEST_REVIEW_SCOPE，須自行確保不計算或寫出禁項。
- 限縮批次各關只收固定核對項、筆數、差異與反例結果。Verifier 必須自寫算法逐筆核對訊號、買賣日期、價格、沒買原因。缺項、零筆、非零差異、沒抓到反例或附加文字不得通過。角色自行核對證據真實性。續送讀已存範圍並重新檢查已存報告。
- R1、R2：拒絕已存在的檔案路徑及純空白產出，四個回歸案例修前失敗，修後通過。
- 定向 20 項通過。/private/tmp/n3-scope.NdnSKPld/smoke.py 在三個臨時 Git 工作區以合成檔、模擬 Orca 完成兩種批次。每批 5 則通知加 1 則模擬中斷補送，範圍 12/12 正確，兩批 Verifier 補送均與原文一致。限縮故意送入四份不合格證據，四份都拒絕且狀態逐位元未變。證據見同目錄 result、sent。後續待獨立合驗。
