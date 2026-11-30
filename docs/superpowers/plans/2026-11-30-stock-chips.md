# 個股籌碼 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.
> 本專案：Developer 不自己跑測試（CLAUDE.md），「跑測試」步驟由 Debugger 在驗證時做；Developer 寫完測試＋實作就 commit。

**Goal:** 族群頁個股卡片加籌碼摘要，`chips.html#stock=代號` 顯示單一個股完整籌碼（大戶每週增減、融資融券、同族群比較、籌碼燈號、三大法人參考）。

**Architecture:** 收盤那輪＋當晚籌碼到齊後的推薦發布那輪，從 DB 算出每檔一個 `docs/stocks/<代號>.json`（加 `_sectors.json` 同族群表、`_meta.json` 資料日期）。
算法是純函式（`processors/stock_chips.py`），讀 DB／寫檔另一支（`export/stock_chips_data.py`）。頁面端兩邊都點開才 `fetch` JSON，
畫圖的 JS 放 `export/stock_chips_view.py` 一份，`chips.html` 跟 `index.html` 共用。

**Tech Stack:** Python 3.11、pandas、DuckDB（read_only）、原生 JS（無新套件）。

規格：`docs/superpowers/specs/2026-11-27-stock-chips.md`；樣稿：`docs/superpowers/mockups/2026-11-30-stock-chips/`。

---

## 檔案

| 檔案 | 責任 |
|---|---|
| 新 `processors/stock_chips.py` | 純函式：連續天數、大戶週資料、法人買超量比、籌碼燈號、單檔 payload、同族群列 |
| 新 `export/stock_chips_data.py` | 讀 DB（read_only）＋還原價 → 呼叫上面 → 寫 `docs/stocks/`；同一組資料日期不重寫 |
| 新 `export/stock_chips_view.py` | 共用 JS（長條、折線、格式）、個股籌碼頁的 CSS／HTML／JS、卡片摘要 JS |
| 改 `export/chips_generator.py` | 插入個股檢視；`switchTab` 遇到 `#stock=` 不改網址 |
| 改 `export/index_generator.py` | 個股卡片：籌碼摘要＋「完整籌碼 →」 |
| 改 `main.py` | `_publish_stock_chips()`：收盤那輪、`publish_recommend` 呼叫；`_push_html` 加 `docs/stocks` |
| 改 `.github/workflows/pages.yml` | 複製 `docs/stocks` 進 `_site` |
| 新 `tests/test_stock_chips.py`、`tests/test_stock_chips_data.py`；改 `tests/test_chips_generator.py`、`tests/test_index_generator.py`、`tests/test_main.py` | |

交 Debugger 兩次：**A＝Task 1～4（資料＋排程）**，**B＝Task 5～7（頁面）**。

---

### Task 1: 純函式算法 `processors/stock_chips.py`

**Files:** Create `processors/stock_chips.py`; Test `tests/test_stock_chips.py`

- [ ] **Step 1: 寫測試**（重點：單位 ÷1000、門檻邊界 0.49／0.5、股價用籌碼資料日、缺資料不 crash）

```python
from datetime import date
import pandas as pd
import processors.stock_chips as sc


def _px(closes, start="2026-11-02", volume=1000):
    d = pd.bdate_range(start, periods=len(closes))
    return pd.DataFrame({"date": d.date, "close": closes, "aclose": closes, "volume": volume, "change_pct": 0.0})


def test_streak():
    assert sc.streak([1, -2, 3, 4]) == 2
    assert sc.streak([5, -1, -2, -3]) == -3
    assert sc.streak([1, 0]) == 0 and sc.streak([]) == 0


def test_inst_ratio_converts_shares_to_lots():
    px = _px([100] * 20, volume=1000)                       # 每天 1000 張
    inst = pd.DataFrame({"date": px["date"], "foreign_net": 50_000, "trust_net": 50_000, "dealer_net": 0})
    # 近 10 日合計 100,000 股 × 10 = 1,000,000 股 = 1000 張 → 1000 ÷ 1000 張均量 = 100%
    assert sc.inst_ratio(inst, px, px["date"].iloc[-1]) == 100.0


def test_price_change_uses_end_date_not_later_rows():
    px = _px([100] * 11 + [200])                            # 最後一天（盤中）大漲
    end = px["date"].iloc[10]
    assert sc.price_change(px, end, 10) == 0.0


def test_holder_signal_threshold_is_half_point():
    on = {s["key"]: s["on"] for s in sc.signals(p10=None, i10=None, p4w=None, w4=0.49, m10=None, margin_rank=None)}
    assert on["holder_accumulate"] is False
    on = {s["key"]: s["on"] for s in sc.signals(p10=None, i10=None, p4w=None, w4=0.5, m10=None, margin_rank=None)}
    assert on["holder_accumulate"] is True


def test_price_up_holder_down_needs_price_up_and_minus_half():
    on = lambda **k: {s["key"]: s["on"] for s in sc.signals(**{**dict(p10=None, i10=None, p4w=None, w4=None, m10=None, margin_rank=None), **k})}
    assert on(p4w=3.0, w4=-0.5)["price_up_holder_down"] is True
    assert on(p4w=3.0, w4=-0.49)["price_up_holder_down"] is False
    assert on(p4w=-1.0, w4=-2.0)["price_up_holder_down"] is False


def test_price_up_inst_sell():
    on = lambda **k: {s["key"]: s["on"] for s in sc.signals(**{**dict(p10=None, i10=None, p4w=None, w4=None, m10=None, margin_rank=None), **k})}
    assert on(p10=17.4, i10=-548)["price_up_inst_sell"] is True       # 智邦 11/30
    assert on(p10=17.4, i10=10)["price_up_inst_sell"] is False
    assert on(p10=-1.0, i10=-548)["price_up_inst_sell"] is False


def test_margin_chase_two_ways():
    on = lambda **k: {s["key"]: s["on"] for s in sc.signals(**{**dict(p10=None, i10=None, p4w=None, w4=None, m10=None, margin_rank=None), **k})}
    assert on(p10=5.0, m10=10.1)["margin_chase"] is True
    assert on(p10=5.0, m10=10.0)["margin_chase"] is False
    assert on(margin_rank=0.8)["margin_chase"] is True
    assert on(p10=17.4, m10=4.8, margin_rank=0.47)["margin_chase"] is False   # 智邦 11/30


def test_holder_weeks_and_change():
    sh = pd.DataFrame({"date": pd.to_datetime(["2026-10-30", "2026-11-06", "2026-11-13", "2026-11-20", "2026-11-27"]).date,
                       "lv12_15_pct": [69.71, 70.28, 70.25, 70.46, 70.83], "lv15_pct": [None, 57.86, 57.86, 58.47, 58.33],
                       "lv12_15_cnt": [210, 208, 208, 208, 212]})
    weeks = sc.holder_weeks(sh)
    assert weeks[-1]["chg"] == 0.37 and weeks[0]["chg"] is None
    assert weeks[1]["chg1000"] is None                      # 前一週沒有千張資料 → 不當 0
    assert sc.holder_change(weeks, 4) == 1.12


def test_build_stock_without_margin_or_holder():
    px = _px([100 + i for i in range(30)])
    inst = pd.DataFrame({"date": px["date"], "foreign_net": 1000, "trust_net": -1000, "dealer_net": 0})
    empty = pd.DataFrame()
    p = sc.build_stock("9999", "測試", "TPEx", "網通設備", px, inst, empty, empty, empty, empty)
    assert p["holder"]["weeks"] == [] and p["margin"]["days"] == []
    assert p["summary"]["w4"] is None and p["margin"]["maintenance_est"] is None


def test_sector_rows_sorted_by_inst_ratio():
    a = {"stock_id": "1", "name": "a", "summary": {"inst_ratio": 5.0}, "signals": []}
    b = {"stock_id": "2", "name": "b", "summary": {"inst_ratio": None}, "signals": []}
    c = {"stock_id": "3", "name": "c", "summary": {"inst_ratio": 9.0}, "signals": [{"key": "x", "on": True}]}
    rows = sc.sector_rows([a, b, c])
    assert [r["stock_id"] for r in rows] == ["3", "1", "2"] and rows[0]["signals"] == ["x"]
```

- [ ] **Step 2: Debugger 跑** `python -m pytest tests/test_stock_chips.py -q`，預期 FAIL（模組不存在）。

- [ ] **Step 3: 實作**（完整程式見 commit；介面固定如下，後面 Task 都用這些名字）

```python
PRICE_DAYS = 10; HOLDER_WEEKS = 4; HOLDER_PP = 0.5; MARGIN_VS_PRICE = 2.0
MARGIN_RANK_DAYS = 60; MARGIN_RANK_PCT = 0.8; AVG_VOLUME_DAYS = 20
INST_DAYS = 60; MARGIN_DAYS = 60; HOLDER_HISTORY = 26; INSIDER_MONTHS = 12
SIGNAL_NAMES = {"price_up_inst_sell": "價漲法人賣", "price_up_holder_down": "價漲大戶減",
                "margin_chase": "融資追高", "holder_accumulate": "大戶吃貨"}

def streak(values) -> int
def price_change(px, end, n) -> float | None          # px.aclose；只看 date <= end
def price_change_between(px, start, end) -> float | None
def inst_ratio(inst, px, end, n=PRICE_DAYS) -> float | None   # (外資+投信 股)/1000 ÷ 20 日均量(張) × 100
def holder_weeks(sh) -> list[dict]                     # date, pct, pct1000, chg, chg1000, cnt, cnt_chg（百分點、2 位小數）
def holder_change(weeks, n) -> float | None
def signals(p10, i10, p4w, w4, m10, margin_rank) -> list[dict]   # key, name, on, detail
def build_stock(sid, name, exchange, sector, px, inst, margin, fh, sh, insider) -> dict
def sector_rows(payloads) -> list[dict]
```

- [ ] **Step 4: Debugger 跑同一支測試**，預期 PASS。
- [ ] **Step 5: Commit** `git add processors/stock_chips.py tests/test_stock_chips.py`；`feat: 個股籌碼算法與籌碼燈號`

### Task 2: 讀 DB、寫檔 `export/stock_chips_data.py`

**Files:** Create `export/stock_chips_data.py`; Test `tests/test_stock_chips_data.py`

- [ ] **Step 1: 寫測試**：tmp DB（建 `daily_prices`、`institutional`、`margin`、`foreign_holdings`、`shareholder`、`insider_holdings` 六張表，塞兩檔同族群股票）＋tmp universe CSV。
  - `publish(...)` 第一次回 True，寫出 `2345.json`、`_sectors.json`、`_meta.json`；JSON 用 `allow_nan=False` 讀寫都過。
  - 同資料再呼叫回 False（`_meta.json` 的 key 一樣）；`institutional` 多一天再呼叫回 True。
  - universe 拿掉一檔後重產，那檔的 json 被刪；`_` 開頭的檔不刪。
- [ ] **Step 2～4:** Debugger 跑 FAIL → 實作 → PASS。介面：

```python
OUT_DIR = Path("docs/stocks")
def data_key(con) -> dict          # {"price","inst","margin","shareholder"} 各表 max(date) 字串
def publish(db_path="data/screener.db", universe_path="data/stock_universe.csv",
            events_path="data/corporate_events.csv", out_dir=OUT_DIR, force=False) -> bool
```
  - 還原價用 `recommend.data.event_factors`／`adj_multiplier`（事件檔不存在 → 原始價）。
  - DB 連線比照 `recommend/data.py::load_panel`：read_only 失敗（同程序已有讀寫連線）改一般連線，只 SELECT。
  - 每檔 JSON `separators=(",", ":")`、`ensure_ascii=False`、內容不含產生時間（沒變就不會有 git diff）。
- [ ] **Step 5: Commit** `feat: 產生 docs/stocks 個股籌碼 JSON`

### Task 3: 排程接上 `main.py`

**Files:** Modify `main.py`（`_push_html`、`run()` 收盤段、`publish_recommend()` finally）；Test `tests/test_main.py`

- [ ] **Step 1: 測試**
  - `_publish_stock_chips(push=False)` 遇到 `publish` 丟例外 → 回 False、不往外拋。
  - `_push_html` 的 `git add` 清單在 `docs/stocks` 存在時包含它（monkeypatch `subprocess.run` 收集參數）。
- [ ] **Step 2～4:** 實作：

```python
def _publish_stock_chips(push: bool, push_failures: list | None = None) -> bool:
    """個股籌碼 JSON（2026-11-30 Cody）：收盤那輪＋推薦發布那幾輪。資料日期沒變就跳過；失敗只記 log。"""
    from export.stock_chips_data import publish
    try:
        written = publish()
    except Exception as exc:
        logger.error("個股籌碼 JSON 產生失敗（下次排程重試）：%s", exc)
        return False
    if written:
        logger.info("個股籌碼 JSON 已更新 → docs/stocks/")
        if push:
            _push_html(date.today(), push_failures)
    return written
```
  - `run()`：`if not realtime:` 在 `_push_html` 之前呼叫 `_publish_stock_chips(push=False)`（讓收盤那次 push 一起帶上）。
  - `publish_recommend()` 的 `finally`：`_publish_weekly_chips` 之後呼叫 `_publish_stock_chips(push, weekly_failures)`。
  - `_push_html`：`if os.path.exists("docs/stocks"): files_to_add.append("docs/stocks")`。
- [ ] **Step 5: Commit** `feat: 收盤與推薦發布排程產生個股籌碼 JSON`

### Task 4: 部署帶上 `docs/stocks`

- [ ] `.github/workflows/pages.yml` Prepare step 加 `if [ -d docs/stocks ]; then cp -r docs/stocks _site/; fi`（`check_pages_site.py` 已允許 `.json`，不用改）。
- [ ] Commit `ci: Pages 部署帶上 docs/stocks`
- [ ] **交 Debugger（A）**：debug-tasks.md append，請它用桌電 DB 跑 `publish(out_dir=<暫存資料夾>)`，智邦 2345 手算核對（規格「驗證」）。

### Task 5: 共用畫圖 JS＋個股籌碼頁 `export/stock_chips_view.py`

**Files:** Create `export/stock_chips_view.py`; Modify `export/chips_generator.py`; Test `tests/test_chips_generator.py`

- [ ] **Step 1: 測試**：`generate(...)` 產出的 HTML 含 `id="stock-view"`、`stocks/_sectors.json`、`switchTab(` 帶第三個參數；`_TAB_JS` 的初始呼叫在 `#stock=` 時不改網址。
- [ ] **Step 2～4: 實作**
  - `CHIPS_RENDER_JS`：`escHtml`（若頁面沒有）、`chipsBars(values, height)`（正紅負綠、`null` 灰色留白）、`chipsLine(values, w, h)`、`chipsSigned(v, d)`。
  - `STOCK_VIEW_CSS`、`STOCK_VIEW_HTML`（`<section id="stock-view" hidden>`）、`STOCK_VIEW_JS`：讀 `location.hash`，`#stock=代號` → 隱藏 `.section-nav` 與 `main` 原內容、顯示 stock-view、`fetch('stocks/'+id+'.json')`＋`_sectors.json`，依樣稿順序畫：燈號列 → 大戶（週增減長條為主＋比例折線＋前 8 週明細可展開 26 週）→ 融資融券 → 同族群比較（欄位可點排序、本股標亮、表頭名次、點列切 `#stock=`）→ 參考（三大法人長條＋明細、外資持股、董監）。代號輸入框 → 改 hash。查無代號 → 顯示「找不到 X 的籌碼資料」。監聽 `hashchange`。
  - `chips_generator._TAB_JS`：`switchTab(id, focusTab=false, keepHash=false)`，`keepHash` 時不 `replaceState`；不是 keepHash 時呼叫 `hideStockView()`（點分頁就離開個股檢視）。初始：`switchTab(..., false, _h.startsWith('stock='))`。
- [ ] **Step 5: Commit** `feat: chips.html#stock= 個股籌碼頁`

### Task 6: 族群頁卡片摘要 `export/index_generator.py`

- [ ] **Step 1: 測試**（`tests/test_index_generator.py`）：產出含 `loadStockChipsMini(`、`chips.html#stock=`、`CHIPS_RENDER_JS` 的函式名。
- [ ] **Step 2～4: 實作**：`openStockCard` 的 `${chipsHtml}` 換成 `<div id="scChipsMini" class="sc-chips-mini">籌碼載入中…</div>`＋`<a class="sc-chips-link" href="chips.html#stock=${sid}">完整籌碼 →</a>`；
  modal 加進 DOM 後呼叫 `loadStockChipsMini(sid, chipsHtml)`：fetch 成功畫四列（大戶 8 週 → 外資 20 日 → 投信 20 日 → 融資 20 日）＋亮著的燈號；失敗退回舊的 `chipsHtml` 一行。
- [ ] **Step 5: Commit** `feat: 族群頁個股卡片籌碼摘要`

### Task 7: 文件＋交 Debugger（B）

- [ ] `log.md` 記一則；`CLAUDE-developer.md`「每週籌碼報告」下加一行個股籌碼頁的位置與重產時機。
- [ ] debug-tasks.md append「個股籌碼頁面」，請 Debugger 照規格「驗證」第 3 段開頁面檢查（族群頁點個股 → 卡片 → 完整籌碼 → 族群連回；手機寬度；不存在代號）。
- [ ] 全部 ✅ → 發佈到 master；告訴 Cody 第一次會在哪一輪產生（收盤 15:00 或當晚 20:00）。
