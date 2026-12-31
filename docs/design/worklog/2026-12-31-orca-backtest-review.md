# 筆電回測自動交接

Cody 要求 Claude Dev 回測完成後自動交 Claude Debugger 與 Codex Verifier，再交 Codex Dev。PM 追蹤退件和三方結果。此任務只接驗證流程，沒有授權 N3 正式回測、資料抓取或發布。

- 入口、操作與限制見 docs/design/backtest-review.md。沿用現有五個 Orca 對話與工作區，不另開代理。先執行 check，再由 Claude Dev 以 run 包住原核准指令。直接跑舊指令無法觸發，沒有監看整台電腦。
- 本機唯讀 check 找到 pm、dev、debug、verify、review。未發真實回測通知。模擬拒絕重名、跨區、空證據、舊輸出、回測失敗、指紋變更及通知逾時，另測受阻後續驗及退件。
- 隔離真 Git 三工作區，使用模擬 Orca。兩個程序同時回報，復送後仍為 5 則，依序 PM、Claude Debugger、Codex Verifier、Codex Dev、PM。證據在 /private/tmp/bt-review.cegbEemk/ 的 smoke.py、sent 和 demo/.git/backtest-review。測試用合成輸出，不含回測績效。
- 角色由工作區和對話標題比對，不能證明填報人身分或結果真實性。PM 須核對。桌電無此路由，正式資料只在桌電時回報 blocked。下一步由獨立驗證者檢查流程，不派真實回測。
