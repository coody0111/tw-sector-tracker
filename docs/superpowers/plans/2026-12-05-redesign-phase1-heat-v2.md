# 整站改版第 1 期（導覽＋視覺）與熱度 v2 回測 實作計畫

> **For agentic workers:** 筆電由 Codex Developer 依本計畫逐 Task 實作，每個「交接點」交筆電 Codex Debugger 獨立驗證（流程見 CLAUDE-developer.md「筆電工具分工」「💻 筆電開發流程」第 6 步）。Steps 用 `- [ ]` 追蹤。

**Goal:** 把全站導覽收成「3 個主工作區＋工具選單＋頁首搜尋」，套上新的視覺規則（先首頁、Cody 確認後全站）；同時做熱度 v2（主流分數＋剛轉強標記）的計算與唯讀回測，回測在桌電跑。

**Architecture:** 導覽、搜尋、共用色彩都放在桌電既有的共用頁首 `export/ui_theme.py`（`topbar_html`／`SHARED_CSS`，`UI_VERSION` 雜湊），存檔頁靠 `export/page_shell.refresh_pages()` 換新。熱度 v2 是新模組 `recommend/sector_heat_v2.py`，**不接正式頁面**；回測是唯讀腳本 `scripts/bt_sector_heat_v2.py`，輸出 Markdown。

**Tech Stack:** Python 3、pandas、DuckDB（唯讀）、pytest、原生 JS（頁內 script，無框架）、Node（既有 JS 測試用）。

**Spec:** `docs/superpowers/specs/2026-12-05-site-redesign.md`（必讀，本計畫只寫實作決定）。外觀參考 `docs/superpowers/mockups/2026-12-05-phase1-preview.html`。

## Global Constraints

- 主導覽三項、順序與連結：族群與資金 `index.html`、形態掃描 `patterns.html`、我的研究 `watchlist.html`。
- 工具選單順序：每日報告 `report.html`、每週籌碼 `weekly.html`、個股推薦 `recommend.html`、逆轟策略 `momentum.html`、完整籌碼表 `chips.html`。
- 琥珀 `#f0b429` 只用在：導覽目前位置、主要按鈕、熱度分數。紅 `#ff5a5f`／綠 `#22c55e` 只上在漲跌數字；熱力格淡底色透明度 `min(|v|/cap,1)*0.22+0.03`，`cap` 每欄固定：今日 4、3 日 7、5 日 9、7 日 11、14 日 15、21 日 18（%）。
- 「形態掃描」名稱不改，不用「圖牆」一詞（Q27 a）。
- 底色 `#0b0f14`／`#11161d`／`#161c24`、線 `#222b36`、文字 `#e7ecf2`／`#8a96a3`／`#5d6875`。數字 `font-variant-numeric: tabular-nums`。
- 不顯示英文裝飾小標（`SECTOR HEAT`、`SECTOR RANKING`、`RESEARCH QUEUE`、頁首 kicker）。
- 第 1 期**不改任何計算、排序、策略、熱度公式**；8 個舊網址與 `#stock=`、`#tab-margin`、報告日期選單照舊可用。
- 熱度 v2 不接正式頁面、不寫 DB；回測只讀 `data/screener.db`，輸出不寫進 `docs/`。
- 筆電：不跑會 push 的 `python main.py`、不改 `docs/*.html`、不動排程／`.env`／DB。交接前跑全套 `python -m pytest -q`（CLAUDE-developer.md「完成任務後」第 0 步）。
- 每次失敗先補會自動擋的測試（CLAUDE-developer.md Harness 鐵律）；色彩／小標規則要寫成測試。

## Review Focus

1. **`docs/stocks/_sectors.json` 不存在或讀取失敗**（新環境第一次收盤前、本機用 `file://` 開頁）→ 搜尋框顯示「搜尋資料尚未產生」，不丟 JS 錯誤、頁面其他功能正常。→ Task 2 測試 `test_search_handles_missing_index`。
2. **流動性成員 < 5 檔或族群今天沒熱度** → 熱度欄「—」，名稱只顯示總檔數「24 檔」不顯示「0／24」，提示不出現。→ Task 4 測試 `test_name_cell_without_heat_shows_total_only`。
3. **舊存檔頁（`reports/*.html`、`weekly/*.html`）沒重產** → `refresh_pages()` 換成新導覽，版本一致。→ Task 1 測試 `test_refresh_pages_installs_new_nav_on_archives`。
4. **工具選單打開時按 Esc／點外面／Tab 出去** → 關閉、焦點回到「工具」按鈕；頁首 sticky 高度不被下拉撐高。→ Task 1 測試 `test_tools_menu_keyboard_contract`。
5. **回測偷看未來**：t 日的流動性成員、名次、成交值只能用 ≤ t 的資料；中位數遇偶數成員照 pandas 預設。→ Task 7 測試 `test_v2_uses_only_data_up_to_day`、Task 8 測試 `test_backtest_forward_window_starts_after_day`。

---

## 交接點總覽

| 交接 | 內容 | 之後 |
|---|---|---|
| H1 | Task 1～4：共用頁首＋首頁新外觀 | Debugger ✅ → **產首頁本機預覽給 Cody 看（Q16）**，Cody 確認才做 Task 5 |
| H2 | Task 5：其他頁與存檔套新外觀 | Debugger ✅ → Cody 看全站預覽 → push laptop |
| H3 | Task 6～7：熱度 v2 計算＋回測腳本 | Debugger ✅（fixture）→ push laptop → **Cody／桌電用正式 DB 跑回測**（Task 8） |

H1／H2 與 H3 可以交錯進行；同一時間只交一件給 Debugger。

---

### Task 1：主導覽＋工具選單

**Files:**
- Modify: `export/ui_theme.py`（`NAV_PAGES` 拆成兩組、`topbar_html`、`SHARED_CSS`、`UI_VERSION`）
- Test: `tests/test_ui_theme.py`、`tests/test_page_shell.py`

**Interfaces:**
- Produces: `NAV_MAIN: tuple[tuple[str, str], ...]`、`NAV_TOOLS: tuple[tuple[str, str], ...]`（值見 Global Constraints）；`topbar_html(title_html, active_href, date_html) -> str` 簽名不變；`UI_VERSION` 要把 `NAV_MAIN`、`NAV_TOOLS`、搜尋 JS 都算進雜湊。保留 `NAV_PAGES = NAV_MAIN + NAV_TOOLS` 給既有呼叫端／測試用。
- DOM：`<nav class="ui-nav">` 內三個 `a.ui-nav-link`＋一個 `<div class="ui-tools">`，裡面 `<button class="ui-tools-btn" aria-haspopup="true" aria-expanded="false">工具</button>` 與 `<div class="ui-tools-menu" role="menu" hidden>`（五個 `a[role=menuitem]`）。目前頁是工具頁時，`ui-tools-btn` 加 class `active`，選單裡那項 `aria-current="page"`。

- [x] **Step 1：寫失敗測試**（`tests/test_ui_theme.py`）
  - `test_nav_has_three_main_and_tools_menu`：`topbar_html("t","index.html","")` 的主導覽連結依序是 index／patterns／watchlist，文字為「族群與資金」「形態掃描」「我的研究」；工具選單依序 report／weekly／recommend／momentum／chips，文字為「每日報告」「每週籌碼」「個股推薦」「逆轟策略」「完整籌碼表」。
  - `test_tools_page_marks_tools_button_active`：`active_href="chips.html"` → `ui-tools-btn` 有 `active`、選單內 chips 那項 `aria-current="page"`、主導覽沒有 active。
  - `test_tools_menu_keyboard_contract`：用 Node 跑頁首 JS（沿用 `test_sortable_cell_values_parse_like_the_pages` 的 Node 寫法；Node 不可用時 `pytest.skip` 並由 Debugger 標未驗）：點按鈕→`aria-expanded="true"` 且 menu 不 hidden；Esc→關閉且 `document.activeElement` 是按鈕；點外面→關閉。
  - 改既有 `test_heat_page_merged_into_index_not_in_nav`／`test_watchlist_uses_shared_topbar_with_all_pages` 的期望，改成 8 個網址都出現在 `NAV_MAIN + NAV_TOOLS`。
- [x] **Step 2：**`python -m pytest tests/test_ui_theme.py -q`，新測試失敗。
- [x] **Step 3：實作** `NAV_MAIN`、`NAV_TOOLS`、`topbar_html` 新 DOM、選單 JS（放進頁首 `<script>`，跟 `_STICKY_TOP_JS` 同處）、CSS（選單絕對定位、不改 `.ui-topbar` 高度；項目 `min-height:44px`）。
- [x] **Step 4：寫失敗測試**（`tests/test_page_shell.py`）`test_refresh_pages_installs_new_nav_on_archives`：tmp `docs/` 放一份舊頁首的 `reports/2026-11-02.html` 和 `weekly/2026-11-06.html`，`refresh_pages(tmp)` 後兩頁都含 `ui-tools-menu`、`data-ui` 等於新 `UI_VERSION`，頁面主體不變。
- [x] **Step 5：**`python -m pytest tests/test_ui_theme.py tests/test_page_shell.py -q` 全過。
- [x] **Step 6：Commit**（只加這兩支程式與測試）：`feat: 導覽收成三個主工作區＋工具選單`

### Task 2：頁首搜尋

**Files:**
- Modify: `export/ui_theme.py`（頁首加搜尋框與搜尋 JS）、`export/index_generator.py`（拿掉首頁自己的 `.index-search` 搜尋列，改用頁首）
- Test: `tests/test_ui_theme.py`、`tests/test_index_generator.py`

**Interfaces:**
- Consumes: Task 1 的 `topbar_html`。
- 資料：搜尋框聚焦時 `fetch("stocks/_sectors.json")`（相對路徑；存檔頁在子資料夾要用 `../stocks/_sectors.json`——由 `topbar_html` 依頁面深度決定前綴，新增參數 `root: str = ""`，存檔頁傳 `"../"`；`page_shell` 換存檔頁首時要傳）。從各族群陣列取 `stock_id`、`name`，依代號去重。
- 行為：輸入代號前綴或名稱子字串，最多列 8 筆；Enter／點選 → `location.href = root + "chips.html#stock=" + id`。

- [x] **Step 1：失敗測試**
  - `test_every_page_has_header_search`：`topbar_html` 輸出含 `<input class="ui-search"` 與 `aria-label="搜尋股票代號或名稱"`。
  - `test_search_matches_code_and_name`（Node）：餵 `{"PCB":[{"stock_id":"6108","name":"競國"}],"LED":[{"stock_id":"6108","name":"競國"},{"stock_id":"2466","name":"冠西電"}]}`：輸入 `61` 得 `6108` 一筆（去重）；輸入「冠西」得 `2466`；選定後 href 是 `chips.html#stock=2466`；`root="../"` 時是 `../chips.html#stock=2466`。
  - `test_search_handles_missing_index`（Node）：fetch reject／404 → 下拉顯示「搜尋資料尚未產生」，沒有未捕捉例外；輸入不中 → 「找不到符合的股票」。
  - `tests/test_index_generator.py::test_index_uses_header_search_only`：首頁只有一個 `.ui-search`，沒有舊 `.index-search`。
- [x] **Step 2：** 跑上面測試，失敗。
- [x] **Step 3：實作**（`topbar_html(..., root: str = "")`；`page_shell.refresh_shell` 依檔案位置傳 `root`）。
- [x] **Step 4：**`python -m pytest tests/test_ui_theme.py tests/test_index_generator.py tests/test_page_shell.py -q` 全過。
- [x] **Step 5：Commit**：`feat: 頁首股票搜尋（開個股籌碼頁）`

### Task 3：視覺系統（共用＋首頁）

**Files:**
- Modify: `export/ui_theme.py`（`SHARED_CSS` 色彩 token、按鈕、區塊樣式）、`export/index_generator.py`（首頁 CSS 與英文小標）、`export/heat_section.py`（`_cell_style` 公式、英文小標）
- Test: 新增 `tests/test_visual_rules.py`

**Interfaces:**
- Produces: `SHARED_CSS` 內 CSS 變數 `--ui-bg:#0b0f14; --ui-surface:#11161d; --ui-surface-2:#161c24; --ui-line:#222b36; --ui-text:#e7ecf2; --ui-muted:#8a96a3; --ui-faint:#5d6875; --ui-accent:#f0b429; --ui-up:#ff5a5f; --ui-down:#22c55e;`。各頁 CSS 只引用這些變數，不再寫死色碼（Task 5 也照這個）。
- 允許用 `--ui-accent` 的 selector 白名單（測試用）：`.ui-nav-link.active`、`.ui-tools-btn.active`、`.btn-primary`、`.hx-score`。

- [x] **Step 1：失敗測試**（`tests/test_visual_rules.py`，對 `generate()` 用 fixture 產的首頁 HTML 檢查）
  - `test_no_english_kickers_on_index`：HTML 不含 `SECTOR HEAT`、`SECTOR RANKING`、`RESEARCH QUEUE`、`class="eyebrow"`、`class="ui-kicker"`。
  - `test_accent_only_on_allowed_selectors`：解析頁內 `<style>`，凡宣告值含 `var(--ui-accent)` 或 `#f0b429`（不分大小寫）的規則，selector 都在白名單。
  - `test_up_down_colors_not_used_as_backgrounds`：`background`／`border` 宣告不得出現 `--ui-up`、`--ui-down`、`#ff5a5f`、`#22c55e`；熱力格 inline style 例外（由下一條測）。
  - `test_heat_cell_tint_formula`：新常數 `HEAT_TINT_CAPS = {"pct": 4, "cum3": 7, "cum5": 9, "cum7": 11, "cum14": 15, "cum21": 18}`（key 同 `export/heat_section.py` 的 `RETURN_COLUMNS`）。`_cell_style(2, 4)` alpha `0.14`（= 2/4×0.22+0.03）；`_cell_style(9, 18)` alpha `0.14`；`_cell_style(-25, 18)` alpha `0.25`、綠色；`None` 回空字串。不再用欄位 90 百分位當上限，呼叫端改傳該欄固定上限。
  - `test_numbers_are_tabular`：`SHARED_CSS` 對 `table`／`.num` 設 `font-variant-numeric:tabular-nums`。
- [x] **Step 2：** `python -m pytest tests/test_visual_rules.py -q` 失敗。
- [x] **Step 3：實作**：照 spec §4.1～4.2；首頁三份清單、大表的版面與內容不動，只換顏色、字、邊框、拿小標。族群卡片原本整張紅／綠底改成中性底，漲跌只在數字上色。
- [x] **Step 4：** 新測試＋`tests/test_index_generator.py tests/test_heat_page.py tests/test_ui_theme.py -q` 全過（舊測試寫死舊顏色／小標字串的，改期望並在交接單列出改了哪幾條、為什麼）。
- [x] **Step 5：Commit**：`feat: 新視覺規則（琥珀限三處、紅綠只在數字）套用首頁`

### Task 4：熱度「N／M 檔」與提示

**Files:**
- Modify: `recommend/sector_heat.py`（`_day_table` 每列加 `n_all`）、`export/heat_section.py`（`_name_cell`、熱度格 `title`）
- Test: `tests/test_recommend_sector_heat.py`、`tests/test_heat_page.py`

**Interfaces:**
- Produces: heat 列多一個 `n_all: int`＝當天該族群全部成分股數（`meta_sector` 相同、當天有行情列，**不看流動性**）。`n` 意義不變（流動性成員數）。`score` 等其他欄位數值不變。
- `_name_cell(name, n, clickable, n_all=None)`：有熱度時顯示「`{n}／{n_all} 檔`」；沒熱度時只顯示「`{n_all} 檔`」（`n_all` 也沒有就不顯示）。
- 熱度分數格加 `title` 與 `tabindex="0"`：`只算流動性成分股（{n}／{n_all} 檔），熱度用的 21 日 {ret21:+.2f}%（{MM/DD}）`，`ret21` 與日期取 heat 列本身（`ret21` 為比例時 ×100）。

- [x] **Step 1：失敗測試**
  - `test_day_table_reports_all_members`：fixture 一個族群 8 檔、其中 5 檔流動性 → 該列 `n==5`、`n_all==8`，`score` 與改前相同（同 fixture 前後比對）。
  - `test_name_cell_shows_liquid_over_total`：`_name_cell("LED", 6, True, n_all=24)` 含 `6／24 檔`。
  - `test_name_cell_without_heat_shows_total_only`：沒有熱度列的族群顯示 `24 檔`，不含 `／`；熱度格是「—」且沒有 `title`。
  - `test_heat_score_tooltip`：熱度 98、`ret21=0.0835`、日期 2026-12-03 → `title` 為 `只算流動性成分股（6／24 檔），熱度用的 21 日 +8.35%（12/03）`。
- [x] **Step 2～4：** 失敗 → 實作 → `python -m pytest tests/test_recommend_sector_heat.py tests/test_heat_page.py -q` 全過。
- [x] **Step 5：Commit**：`feat: 熱度欄標示流動性成分股 N／M 檔與 21 日提示`

#### 🔁 交接點 H1

- [x] 全套 `python -m pytest -q` 全過。
- [x] 用 fixture／`--no-push` 產首頁到暫存資料夾，開本機預覽（1440／1024／390），截圖附在交接。
- [x] `debug-tasks.md` append「`## [YYYY-MM-DD] 筆電：改版第 1 期 H1 共用頁首＋首頁外觀`」，請 Debugger 驗：Global Constraints 每條、Review Focus 1～4、舊網址與錨點、全站表格排序沒壞、熱度數字沒變（改前改後同 fixture 比對）。
- [ ] Debugger ✅ 後**停**：把預覽連結交 Cody（Q16）。Cody 確認外觀才做 Task 5；Cody 要改的地方屬於設計變更 → 回報 Claude Code 更新 spec。

2026-12-05 H1 在 `c7519616` 通過獨立驗證。Developer 全套 pytest 1,163 項通過，跳過一項僅限 Windows 的探活測試。Debugger 相關測試 318 項通過，Chromium 68 項通過，詳見筆電 Debugger 的 `bug-reports.md:8679`。Cody 看版是 Task 5 的開始條件。

[盤後首頁](http://127.0.0.1:8772/index.html) · [盤中首頁](http://127.0.0.1:8772/intraday.html)

### Task 5：其他頁與存檔套新外觀（Cody 確認 H1 後才做）

**Files:**
- Modify: `export/chips_generator.py`、`export/patterns_generator.py`、`export/watchlist_generator.py`、`export/report_generator.py`、`export/weekly_chips_generator.py`、`export/recommend_generator.py`、`export/momentum_generator.py`、`export/stock_chips_view.py`（各自 CSS：改用 Task 3 的變數、拿英文小標、拿紅綠／琥珀底色與邊框）
- Test: `tests/test_visual_rules.py`（把 Task 3 的檢查參數化到每個產生器的 fixture 輸出）

- [ ] **Step 1：** 把 `test_no_english_kickers_*`、`test_accent_only_on_allowed_selectors`、`test_up_down_colors_not_used_as_backgrounds` 參數化成 9 個頁面（首頁＋上列 8 個產生器），跑起來應該失敗在還沒改的頁。
- [ ] **Step 2：** 逐頁改到全過。各頁內容、計算、排序、欄位不動。
- [ ] **Step 3：** 全套 `python -m pytest -q` 全過。
- [ ] **Step 4：Commit**：`feat: 全站套用新視覺規則`

#### 🔁 交接點 H2

- [ ] 交接單寫「盤點」：哪些頁會重產、哪些靠 `refresh_pages()`（存檔、每週籌碼），Harness 鐵律第 2 點。
- [ ] Debugger 驗 9 頁＋存檔頁＋`#stock=`／`#tab-margin`／日期選單；可以的話在桌電 master `docs/` 跑 `python scripts/healthcheck.py` 看「頁首版本」，筆電驗不到就寫明。
- [ ] Debugger ✅ → Cody 看全站預覽確認 → `git push origin laptop`，告訴 Cody 在 laptop 分支的 hash（桌電照「回到桌電」流程收）。

> 2026-12-09：H2（`734beb8b`＋`9bdb5d04`）Debugger 已通過。Cody 看預覽後提出三點修正，見 spec §10 → 先做 Task 5b，再走 H2b 交接，之後才 push。

### Task 5b：H2 看版修正（spec §10，Cody 2026-12-09 確認）

**Files:**
- Modify: `export/index_generator.py`（K 棒顏色、`.heat-tile` 底色、K 線區間切換與按需讀取）、`export/heat_section.py`（如底色公式放這裡）、`export/stock_chips_data.py`（JSON 加 12 個月日 K）、`main.py::_publish_stock_chips`（只有在需要時才改：讓新欄位第一次會寫出，例如 JSON `v` 升版即重寫）
- Test: `tests/test_visual_rules.py`、`tests/test_index_generator.py`、`tests/test_stock_chips_data.py`（或現有對應檔）

- [ ] **Step 1：失敗測試**
  - `test_candles_use_up_down_colors`：首頁 K 線設定的 up／wickUp 是 `--ui-up`（紅）、down／wickDown 是 `--ui-down`（綠）；量柱顏色不是紅綠。
  - `test_heat_tiles_have_fixed_cap_background`：fixture 族群今日 +2%、−6%、0% → 方塊底色分別是紅 α=0.14、綠 α=0.25、α=0.03（公式 `min(|v|/4,1)*0.22+0.03`）；切換區間（例如 21 日、cap 18）的底色也照公式。
  - 改寫 `test_up_down_colors_not_used_as_backgrounds`：只放行 `.heat-tile`、熱力格、K 棒；其他選擇器用紅綠當底色仍失敗（放一個違規 fixture 確認抓得到）。
  - `test_stock_json_has_12m_ohlcv`：tmp DB 放 300 個交易日 → JSON 日 K 約 12 個月、日期遞增、最後一天＝DB 最新日；只有 100 天的股票就是 100 天。
  - JS（Node，既有方式）：合併函式「同一天以內嵌為準」、區間切換取最後 N 天、JSON 讀取失敗退回內嵌 60 天且 >3 月按鈕不可用、不拋例外。
- [ ] **Step 2：** 跑上面測試，失敗。
- [ ] **Step 3：實作**。計算、排序、熱度公式不動。首頁內嵌的 60 天資料不加長。
- [ ] **Step 4：** 全套 `python -m pytest -q` 全過；首頁 HTML 大小跟 `9bdb5d04` 同 fixture 比較，增加 < 5%。
- [ ] **Step 5：Commit**：`fix: K 棒恢復紅綠、族群方塊熱力底色、個股 K 線 3～12 月`

#### 🔁 交接點 H2b

- [ ] 交接單寫盤點：`docs/stocks/*.json` 第一次收盤才會帶到新欄位（之前開頁走退回路徑）；還有沒有其他頁用 K 線或族群方塊。
- [ ] 實際產出（鐵律 5）：用真資料產 2330 的 JSON＋首頁到 scratchpad，截 1440／390 圖：K 棒紅綠、量柱灰、方塊有底色、預設約 180 根。
- [ ] Debugger ✅ → Cody 看預覽確認 → 先 `git merge origin/master` 跟上桌電、全套 pytest → `git push origin laptop`。

> 2026-12-11：H2b（`cd015f50`）Debugger 已通過。Cody 看預覽後再提籌碼顏色，見 spec §11 → 先做 Task 5c，H2b＋H2c 一起給 Cody 看後才 push。

### Task 5c：籌碼顏色（spec §11，Cody 2026-12-11 確認）

**Files:**
- Modify: `export/stock_chips_view.py`（方向柱紅綠、燈號琥珀、維持率 < 130% 琥珀）、`export/chips_generator.py`（方向長條／增減欄位）、`export/patterns_generator.py`（外資／投信連買連賣）、`export/ui_theme.py`（如需要共用 class）
- Test: `tests/test_visual_rules.py`、`tests/test_stock_chips.py` 或現有對應檔

- [ ] **Step 1：失敗測試**
  - `test_chip_bars_paint_by_direction`：方向柱 +／−／0 分別是 `--ui-up`／`--ui-down`／灰。
  - `test_lit_signals_use_accent`：亮起的燈號、維持率 129% 用琥珀；沒亮的燈號、維持率 131% 不是琥珀。
  - `test_pattern_inst_streak_colors`：外資+3 日、投信+2 日紅；外資−3 日、投信−2 日綠；不出現金色 `#F0BB55`。
  - 更新 `test_accent_only_on_allowed_selectors` 與紅綠底色檢查的白名單，只加 §11 列的選擇器；各放一個違規 fixture 確認仍抓得到。
- [ ] **Step 2：** 跑上面測試，失敗。
- [ ] **Step 3：實作**。數字、排序、燈號門檻不動。
- [ ] **Step 4：** 全套 `python -m pytest -q` 全過。
- [ ] **Step 5：Commit**：`fix: 籌碼方向紅綠、亮燈琥珀、形態法人連買連賣上色`

#### 🔁 交接點 H2c

- [ ] 交接單盤點：還有哪些頁有籌碼方向圖形或燈號（每日報告的本週籌碼、推薦頁、逆轟），一併套或寫明為何不套；存檔靠 `refresh_pages()` 只換頁首，舊存檔正文顏色不變要寫明。
- [ ] 實際產出（鐵律 5）：真資料產 2330 個股籌碼、chips.html、patterns.html，1440／390 截圖。
- [ ] Debugger ✅ → 產 H2b＋H2c 合併預覽給 Cody → Cody 確認 → `git merge origin/master`、全套 pytest → `git push origin laptop`。

### Task 6：熱度 v2 計算

**Files:**
- Create: `recommend/sector_heat_v2.py`
- Test: 新增 `tests/test_sector_heat_v2.py`

**Interfaces:**
- Consumes: `recommend.sector_heat._prepare(features)`（還原價日報酬 `_dr`、`_net5`、`_mcap`）；`features` 欄位同現行熱度（`REQUIRED` 再加 `volume`、`close`）。
- Produces:
  - `MIN_TURNOVER_CANDIDATES = (1e8, 5e7, 3e7)`；`MIN_MEMBERS = 5`。
  - `liquid_members(f: pd.DataFrame, day: pd.Timestamp, min_turnover: float) -> pd.DataFrame`：當天、前 20 個交易日平均成交值（`volume*1000*close`，不含當天）≥ `min_turnover` 的成員。
  - `mainstream_scores(f: pd.DataFrame, days: list, i: int, min_turnover: float, weights: tuple[float, float, float] = (0.25, 0.25, 0.5)) -> pd.DataFrame`：欄位 `sector, n, n_all, med21, up_ratio21, inst_ratio, score`；`med21`＝成員 21 日還原報酬（單日 ±11% 截斷）的中位數；`up_ratio21`＝成員 21 日報酬 > 0 的比例；`inst_ratio` 同現行；`score`＝三項在全族群百分位（`rank(pct=True)`）依 `weights`（中位數、上漲比例、法人）加權 ×100。預設 25/25/50（Q29 b）。成員 < 5 檔的族群不出現。
  - `ignition_flags(f, days, i, min_turnover, rank_jump=10, up_ratio=0.6, vol_boost=0.3) -> pd.DataFrame`：欄位 `sector, rank5_now, rank5_prev, up_ratio5, vol_ratio, flag: bool`；`rank5` 用成員 5 日報酬中位數在全族群的名次（1＝最高），`prev` 是 5 個交易日前同算法；`vol_ratio`＝近 5 日成員成交值合計 ÷（前 20 日、不含近 5 日的日平均 ×5）− 1；三條件全成立 `flag=True`。

- [x] **Step 1：失敗測試**
  - `test_median_not_pulled_by_one_outlier`：5 檔成員 21 日報酬 +83%、−5%、−6%、−7%、−8% → `med21` 是 −6%（±0.5pp 容差，因單日 11% 截斷）、`up_ratio21==0.2`。
  - `test_liquidity_threshold_changes_membership`：同 fixture 用 1e8 有 5 檔、3e7 有 8 檔。
  - `test_sector_below_min_members_absent`：4 檔流動性 → 不出現在結果。
  - `test_ignition_requires_all_three`：分別只破一條的三個族群都是 `False`，三條都成立的是 `True`；`rank_jump=5` 時邊界族群（進步 7 名）變 `True`。
  - `test_v2_uses_only_data_up_to_day`：在 `days[i]` 之後塞極端行情，結果不變。
- [x] **Step 2～4：** 失敗 → 實作 → `python -m pytest tests/test_sector_heat_v2.py -q` 全過。
- [x] **Step 5：Commit**：`feat: 熱度 v2 主流分數與剛轉強標記（未接頁面）`

### Task 7：唯讀回測腳本

**Files:**
- Create: `scripts/bt_sector_heat_v2.py`
- Test: 新增 `tests/test_bt_sector_heat_v2.py`

**Interfaces:**
- Consumes: Task 6 全部；現行 v1 用 `recommend.sector_heat._day_table`（只讀它的 `score`）；面板載入沿用 `recommend.data.load_panel` 與 `recommend.features.add_price_features`。
- CLI：`python scripts/bt_sector_heat_v2.py --data-dir <路徑> --start 2025-01-02 --out <檔案.md>`；DB 一律 `duckdb.connect(..., read_only=True)`；`--out` 若落在 `docs/` 底下就拒絕並結束（exit 2）。
- Produces: `run_backtest(f: pd.DataFrame, days: list, start: pd.Timestamp, exclude: tuple[pd.Timestamp, int] | None = None) -> dict`。依 spec §5.4 口徑補充，主流分數比較 v1 與九組 v2（三權重 × 三門檻），回傳 `ic`、`top20_fwd20`、`all_fwd20`、`spread` 及分年結果。剛轉強比較十二組（兩個名次門檻 × 兩個上漲比例 × 三個流動性門檻），回傳 `count`、`excess_fwd5/10/20`、各天期 `win_rate` 及分年結果。`render_markdown(result: dict) -> str`。
- 前瞻報酬：t 日收盤後算分，`fwd20`＝t+1～t+20 個交易日族群等權（全部成分股、原始價日報酬平均連乘，同 spec §5.4）；樣本最後 20 天沒有完整前瞻的不計。`exclude=(2026-11-24, 20)` 版本排除該日前後 20 個交易日。
- 結論欄依 spec §5.4 採用標準（Q30 b：IC 容差 0.01、前 20% 報酬容差 0.3 個百分點，全期間與分年）自動寫「建議採用／不建議」，報告開頭註明「最後由 Cody 決定」。另加測試 `test_adoption_tolerance`：v2 IC 比 v1 低 0.009 → 建議採用；低 0.011 → 不建議。

- [x] **Step 1：失敗測試**（小 fixture，人造 3～4 個族群、60 個交易日，存成 tmp DuckDB）
  - `test_backtest_forward_window_starts_after_day`：把 t 日當天的報酬改成極端值，`fwd20` 不變；改 t+1 會變。
  - `test_ic_sign_on_constructed_data`：人造「分數高的族群之後一定漲多」→ `ic > 0.9`；反過來 → `ic < -0.9`。
  - `test_exclude_window_drops_samples`：開 `exclude` 後樣本數減少恰好 41 天×族群數（範圍內）。
  - `test_refuses_output_under_docs`：`--out docs/x.md` exit code 2，且沒有建立檔案。
  - `test_db_opened_read_only`：用 monkeypatch 攔 `duckdb.connect`，確認 `read_only=True`。
- [x] **Step 2～4：** 失敗 → 實作 → `python -m pytest tests/test_bt_sector_heat_v2.py -q` 全過。
- [x] **Step 5：Commit**：`feat: 熱度 v2 唯讀回測腳本`

#### 🔁 交接點 H3

- [x] 全套 pytest 全過；交 Debugger 驗 Task 6～7（fixture 即可；**筆電驗不到真實數字**，報告要寫明）。
- [x] Debugger 通過獨立驗證。
- [ ] Cody 確認首頁看版並完成適用的發佈條件後，`git push origin laptop`。

2026-12-06 Task 6／7 已在 `2cbe6a74`／`7da87f96` 實作，採 spec §5.4 口徑補充。Developer 全套 pytest 1,186 項通過，1 項 Windows 專用探活跳過。Debugger 的 39 項定向回歸與 9 項獨立案例均通過，詳見筆電 Debugger 的 `bug-reports.md:8705`。Task 8 使用桌電正式資料，待筆電版本推送後執行。

### Task 8：桌電跑回測、結果交 Cody（不是程式工作）

- [ ] 告訴 Cody：桌電 `git fetch` 後，在桌電 **dev** 資料夾用 `origin/laptop` 的程式跑（或照「回到桌電」流程收進 dev 後跑），指令：
  `python scripts/bt_sector_heat_v2.py --data-dir C:\Users\Cody\Desktop\tw-sector-tracker\data --start 2025-01-02 --out C:\Users\Cody\Desktop\heat_v2_report.md`
  （唯讀，不需停排程；若 DB 正被排程寫入就等 `logs/scheduler.lock` 消失再跑。）
- [ ] 報告交 Claude Code 與 Cody 一起看，Cody 決定：主流分數用 v1 還是 v2（哪個門檻）、剛轉強上不上。決定寫回 spec §5，再排進第 2 期。
