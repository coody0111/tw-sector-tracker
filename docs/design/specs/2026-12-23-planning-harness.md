# 筆電規劃的 harness：規格必附「現有實作盤點」「Codex 可行性」＋UI 禁用詞測試

狀態：**Cody 2026-12-23 確認「好 交給 codex 做」**；同日補「做規劃 到時候要跟桌電 對齊」→ 加 §3.1 桌電分流、§3.5 進行中檔案清單、§3.6 筆電交辦桌電的固定做法。交筆電 Codex 實作。

## 0. 為什麼（鐵律 4：Cody 指出的問題就是 harness 漏洞）

Cody 12-23 問「你的討論有跟 codex 討論嗎？方法可行性」「有重新建立起 lauren tan 的工作流以及 harness 嗎？」。筆電 Claude Code 這段期間的規劃失誤都只寫在文件裡，沒有東西會擋：

| 日期 | 失敗 | 之前誰擋 |
|---|---|---|
| 12-18 | 寫形態掃描規格前只搜「逆風」，漏掉既有的逆轟頁實作（`momentum.html`、`recommend/nigong_track.py`） | 沒有 |
| 12-17、12-18 | 規格把 B2 叫「平台突破」、UI 寫「圖牆」，違反 Q27 a 與用語表 | 只有 `docs/CONTEXT.md` |
| 12-23 | 族群主表規格沒先請 Codex 看可行性就交實作；Q58～Q60 也沒問 | 沒有 |

## 1. 現有實作盤點

搜過：`git_guard`、`pre_commit`、`design/specs`、`已驗證`、`長期正期望`、`圖牆`、`禁用`、`BANNED`。
- `scripts/git_guard.py::pre_commit`：已擋機敏檔、master 非 docs、append-only、交接缺實際產出；**沒有**檢查規格內容。
- `tests/test_git_guard.py`：git_guard 的測試，新規則加在這裡。
- 第四批（12-19 spec §B）已有「已驗證／表現最好／長期正期望」禁用句測試（`tests/test_chips_generator.py`、`tests/test_visual_rules.py` 一帶）。本次新測試要跟它整合或並列，**不要重做一份同功能的**。
- `export/*.py` 目前 0 處「圖牆」。

## 2. Codex 可行性

待審（請 Codex 先在本檔或 `2026-12-23-planning-harness-codex-review.md` 回覆可行性，再開工）。

## 3. 要做的事

### 3.1 git hook：新規格必附兩段（`scripts/git_guard.py`）

- 對象：這次 commit **新增**（`--diff-filter=A`）的 `docs/design/specs/*.md`。已存在的舊規格、`docs/design/mockups/`、`docs/design/plans/` 不檢查。檔名含 `codex`（Codex 寫的審查／分析）豁免。
- 必須有標題 `## 現有實作盤點`，底下至少一行非空內容（寫搜過的關鍵字與找到的檔案；真的沒有就寫「搜過 X、Y，沒有既有實作」）。
- 必須有標題 `## Codex 可行性`，底下內容要嘛含「待審」，要嘛含一個 `docs/design/specs/` 底下、檔名含 `codex` 的路徑。
- 擋下時照現有格式印「❌ …」＋「→ 怎麼修」，不得建議 `--no-verify`。
- 標題可以有編號（例：`## 1. 現有實作盤點`）。
- **桌電分流**（git hook 兩台共用）：桌電沒有 Codex。在 `dev` 分支 commit 的新規格，「Codex 可行性」改收「Debugger 可行性」或「不適用（桌電）」；「現有實作盤點」兩台都要。分支判斷用現有 `symbolic-ref`（`laptop`＝筆電、`dev`＝桌電、其他分支照筆電規則）。
- 「現有實作盤點」要含一行「桌電最近改動：」，寫 `git log origin/master` 查到的相關檔案近期 commit（沒有就寫「無」）。hook 只檢查這行存在。

### 3.2 Codex 不實作「待審」的規格（`CLAUDE-developer.md` 筆電工具分工）

- 第 3 點「Codex 依核准規格實作」加一句：規格的「Codex 可行性」還是「待審」時，先寫可行性審查回 Claude Code，不寫程式。
- 第 1 點「Claude Code 定義需求與規劃」加：寫規格前先搜既有實作（含同義詞、舊名，例：逆風／逆轟），結果寫進「現有實作盤點」。

### 3.3 UI 禁用詞測試

- 掃 `export/*.py`、`notifications/*.py`、`recommend/*.py` 的字串常數（會出現在網頁或 Telegram 的文字）。
- 禁用表放在測試或一個小設定檔，每筆：禁用詞、該用的詞、出處。第一版：`圖牆` → `形態掃描`（Q27 a）。並把第四批的「已驗證／表現最好／長期正期望」併進同一張表（若既有測試結構允許；不允許就在交接說明為何並列）。
- 測試另檢查：每筆「該用的詞」在 `docs/CONTEXT.md` 找得到（用語表是唯一來源）。
- 需要例外（例如程式註解、測試本身）用白名單，白名單要寫理由。

### 3.5 進行中檔案清單：筆電在改的檔，桌電先別動

- 新檔 `docs/design/in-progress.md`：一列一筆，`檔案路徑｜規格路徑｜開始日期`。筆電 Claude Code 交實作時登記，Codex 該任務 Debugger ✅、推上 `origin/laptop` 後刪掉該列（同一個 commit）。
- `git_guard.py::pre_commit`：在 **`dev` 分支**（桌電）commit 時，若 staged 檔案出現在清單 → 擋下，訊息：「筆電正在改 <檔>（<規格>），先問 Cody；Cody 同意桌電先改，就在同一個 commit 把清單那列刪掉，並在 debug-tasks.md 交接寫明，筆電合併時要重做衝突部分」。`laptop` 分支不擋。
- 合 `origin/master` 進 laptop 時，若桌電刪了清單上的列，筆電 Claude Code 要先讀桌電的改動再續規劃。
- 第一版清單（本 commit 起）：任務 H 的 `export/heat_section.py`、`export/index_generator.py`、`screener/database.py`、`processors/performance.py`（`docs/design/specs/2026-12-23-sector-table-volume.md`）；任務 I 的 `scripts/git_guard.py`、`tests/test_git_guard.py`、`CLAUDE-developer.md`。

### 3.6 筆電交辦桌電的固定做法（寫進 CLAUDE-developer.md 筆電流程）

12-22 Cody 沒辦法在桌電貼長訊息，改用「執行單＋due.csv」可行，定成固定做法：
- 筆電要桌電做事（研究、真資料驗證）：寫 `docs/design/plans/YYYY-MM-DD-desktop-*.md` 執行單，並在 `research/due.csv` 登記一列，action 開頭「照 <執行單路徑> 執行」。推上 `origin/laptop`，桌電收進後晨報每天提醒到填 done。
- 桌電 Developer 開工自檢第 5 步（收筆電）之後，加一步：看 `research/due.csv` 未完成、指向 `docs/design/plans/*desktop*` 的列。

### 3.4 登記失敗對照表

`CLAUDE-developer.md`「失敗 → 強制對照表」append 兩列（12-23）：
- 規格沒盤點既有實作、沒先問 Codex 可行性 → `scripts/git_guard.py`（新規格缺兩段就擋）＋筆電工具分工第 1、3 點。
- UI 用到用語表的禁用詞 → 新禁用詞測試。
- 筆電規劃與桌電同時改同一批檔（12-21～23 首頁主表、抽屜）→ `docs/design/in-progress.md`＋`git_guard.py` 在 dev 擋。

## 4. 驗收

- `tests/test_git_guard.py`：新增規格缺任一段 → 擋；段落空 → 擋；「待審」→ 過；含 codex 審查路徑 → 過；修改舊規格 → 不檢查；檔名含 codex → 豁免；中文檔名（-z）正常。
- 禁用詞測試：故意放一個「圖牆」字串 → 失敗；該用的詞不在 CONTEXT.md → 失敗。
- `tests/test_git_guard.py`：dev 分支新規格寫「不適用（桌電）」→ 過；laptop 分支寫同樣字 → 擋；dev commit 清單內檔案 → 擋；同 commit 刪掉該列 → 過；laptop commit 清單內檔案 → 不擋；清單檔不存在 → 不擋。
- 全套 pytest 過；Mac 的 hook 權限、Python 3.9 可解析（`tests/test_git_guard.py` 既有檢查）照過。
- 交接「實際產出」：實際 `git commit` 一份缺段的假規格被擋下的終端輸出。

## 5. Q61 定案（Cody 2026-12-23：c，兩台都可以改程式）

- §3.5 進行中檔案清單**改由任務 J 做**（Q67：兩台互相擋），見 `docs/design/specs/2026-12-23-workflow-v2.md` §3。任務 I 不做 §3.5、不做驗收中「清單內檔案」那幾條、不登記失敗對照表第三列；其餘照做。
- Codex 可行性：順序改為 H → J1～J3 → I → Q59（Q68），J3 通過後才做 I；先回 `2026-12-23-planning-harness-codex-review.md`，沒有阻礙就直接實作。
- Q62（兩台固定開 Remote Control）、Q63（交接後腳本盯送達與進度）Cody 已同意；做法另寫工作流規格，不併入本任務。
