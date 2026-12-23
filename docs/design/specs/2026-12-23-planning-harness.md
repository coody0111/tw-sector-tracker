# 筆電規劃的 harness：規格必附「現有實作盤點」「Codex 可行性」＋UI 禁用詞測試

狀態：**Cody 2026-12-23 確認「好 交給 codex 做」**。交筆電 Codex 實作。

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

### 3.2 Codex 不實作「待審」的規格（`CLAUDE-developer.md` 筆電工具分工）

- 第 3 點「Codex 依核准規格實作」加一句：規格的「Codex 可行性」還是「待審」時，先寫可行性審查回 Claude Code，不寫程式。
- 第 1 點「Claude Code 定義需求與規劃」加：寫規格前先搜既有實作（含同義詞、舊名，例：逆風／逆轟），結果寫進「現有實作盤點」。

### 3.3 UI 禁用詞測試

- 掃 `export/*.py`、`notifications/*.py`、`recommend/*.py` 的字串常數（會出現在網頁或 Telegram 的文字）。
- 禁用表放在測試或一個小設定檔，每筆：禁用詞、該用的詞、出處。第一版：`圖牆` → `形態掃描`（Q27 a）。並把第四批的「已驗證／表現最好／長期正期望」併進同一張表（若既有測試結構允許；不允許就在交接說明為何並列）。
- 測試另檢查：每筆「該用的詞」在 `docs/CONTEXT.md` 找得到（用語表是唯一來源）。
- 需要例外（例如程式註解、測試本身）用白名單，白名單要寫理由。

### 3.4 登記失敗對照表

`CLAUDE-developer.md`「失敗 → 強制對照表」append 兩列（12-23）：
- 規格沒盤點既有實作、沒先問 Codex 可行性 → `scripts/git_guard.py`（新規格缺兩段就擋）＋筆電工具分工第 1、3 點。
- UI 用到用語表的禁用詞 → 新禁用詞測試。

## 4. 驗收

- `tests/test_git_guard.py`：新增規格缺任一段 → 擋；段落空 → 擋；「待審」→ 過；含 codex 審查路徑 → 過；修改舊規格 → 不檢查；檔名含 codex → 豁免；中文檔名（-z）正常。
- 禁用詞測試：故意放一個「圖牆」字串 → 失敗；該用的詞不在 CONTEXT.md → 失敗。
- 全套 pytest 過；Mac 的 hook 權限、Python 3.9 可解析（`tests/test_git_guard.py` 既有檢查）照過。
- 交接「實際產出」：實際 `git commit` 一份缺段的假規格被擋下的終端輸出。
