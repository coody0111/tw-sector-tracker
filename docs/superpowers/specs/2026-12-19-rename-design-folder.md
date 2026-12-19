# 規劃文件資料夾改名：docs/superpowers → docs/design（需求規格＋實作計畫）

狀態：Cody 12-19 同意改名並交 Claude Code 整理（「給你整理」）：名稱 `docs/design/`（Q44 a），由 Codex 在 F 第四批修完、C2 開始前執行（Q45 a）。
原因：資料夾名稱沿用 superpowers 插件的預設，但這些規格／計畫並非由該插件產生，名稱會誤導。

## 做法

1. `git mv docs/superpowers docs/design`（保留 `specs/`、`plans/`、`mockups/` 結構與歷史）。
2. 改所有**可改**的引用：程式註解、測試、`CLAUDE-developer.md`、`CLAUDE-debugger.md`、`.github/workflows/pages.yml` 註解、`scripts/check_pages_site.py` 說明與 `tests/test_check_pages_site.py` 的範例路徑、`research/` 文件、`待開發.md`、README 類文件、規格之間的相對連結。
3. **不改** append-only 的 `debug-tasks.md`、`bug-reports.md` 舊內容（git hook 會擋）。在 `CLAUDE-developer.md`、`CLAUDE-debugger.md` 各加一行：「2026-12-19 前的紀錄寫 `docs/superpowers/`，即現在的 `docs/design/`」。
4. 部署：確認 `docs/design/` 不會被發布（pages.yml 白名單＋`check_pages_site.py`），補一個測試案例 `design/specs/a.md` 被擋。
5. 驗證：全套 pytest；`/usr/bin/grep -rn "docs/superpowers"` 除了上述 append-only 檔與對照說明外為 0；照筆電流程交 Debugger（只驗路徑、部署白名單、測試）。
6. 交接寫明：桌電收進時若桌電在 `docs/superpowers/` 新增了檔案，合併後要搬到 `docs/design/`。
