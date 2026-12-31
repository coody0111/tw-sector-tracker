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

## R3 獨立 N3 編號辨識（退件 d0b5de250）

- 筆電 laptop 原作者維護交接工具。原因是 scope_of 只列了三種分隔符。改為先做 NFKC 正規化及轉大寫，再按連續英數字取完整編號。啟動、回報、續送仍共用同一個判斷。這是檔名防護，不辨識改名後未帶任何 N3 編號的工作。
- 13 項新增回歸測試中，修前 4 項失敗，修後整份 33 項通過。涵蓋八種 N3 寫法及五種其他編號。限縮批次可正常派送，改成 full 後不可續送或回報通過，拒絕後狀態檔內容不變。
- 在 /private/tmp/orca-r3.H5vaYxj1/ 的 before 和 after 分別對 36233da4d 和修正版跑原驗證者的 check.py。兩種舊錯誤檔名由退出 0、建檔且各送 3 則變成退出 1、不建檔且各送 0 則；其餘 2 個 N3 對照都維持阻擋。兩種合法批次仍各送 6 則（含刻意補送）。舊檔及空白 6 組、限縮證據 9 組都擋下。
- replay.py 把修前兩個錯誤批次的待送狀態複製到隔離新版，兩次 resume 都拒絕，狀態不變、零新增通知。五種其他編號的 full 均正常啟動，resume 無重送。證據見 before/probe.log、after/probe.log、replay.log。未跑 N3，未觸發真實回測派工，等獨立合驗。
