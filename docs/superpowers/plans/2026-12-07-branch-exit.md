# 強勢股分點離場 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 符合強勢股篩選的個股，在個股籌碼頁顯示「底部收籌碼分點／上漲段推升分點」在拉回＋反彈期間是否離場（規格 `docs/superpowers/specs/2026-12-07-branch-exit.md`）。

**Architecture:** `scrapers/fubon_branch.py` 是唯一連富邦的檔，只負責抓一個區間的前 15 買超／賣超並解析；抓到的原始結果存進 DuckDB 新表 `branch_ranges`（同區間不重抓）。`processors/branch_exit.py` 是純函式：從官方行情找波段、切三段期間、把三段分點結果分成兩組並分級。收盤那輪 `main._update_branch_ranges()` 在產個股籌碼 JSON 之前補抓缺的區間；`export/stock_chips_data.publish()` 讀 `branch_ranges` 組成 `branch` 欄位；`export/stock_chips_view.py` 畫區塊。回測腳本 `scripts/bt_branch_exit.py` 共用同一套函式與快取表，由 Cody 在 master 資料夾跑。

**Tech Stack:** Python 3.11、requests、pandas、DuckDB、pytest；前端是 `stock_chips_view.py` 內嵌的原生 JS。

---

## File Structure

| 檔案 | 動作 | 責任 |
|---|---|---|
| `scrapers/fubon_branch.py` | 新 | 富邦網址、節流、Big5 解碼、HTML 解析成列 |
| `storage/branch_ranges.py` | 新 | `branch_ranges` 讀寫（已抓區間、存、讀） |
| `screener/database.py` | 改 | `init_db()` 建 `branch_ranges` |
| `processors/branch_exit.py` | 新 | 波段篩選、期間切分、兩組分點與離場分級、payload |
| `main.py` | 改 | `_update_branch_ranges()`，收盤那輪在 `_publish_stock_chips` 前呼叫 |
| `export/stock_chips_data.py` | 改 | 行情多讀 high/low、回看天數加長、`data_key`／`_load` 加分點、payload 加 `branch` |
| `export/stock_chips_view.py` | 改 | `_skvBranch(p)` 區塊 |
| `scripts/bt_branch_exit.py` | 新 | 回測（Cody 跑） |
| `tests/test_fubon_branch.py`、`tests/test_branch_exit.py`、`tests/test_branch_ranges_store.py` | 新 | 單元測試 |
| `tests/test_data_source_boundary.py` | 改 | 富邦網址只准在 `scrapers/fubon_branch.py`，那支檔不准有行情欄位字串 |
| `tests/test_stock_chips_data.py`、`tests/test_stock_chips_view.py`（或既有對應檔） | 改 | `branch` 欄位與區塊 |
| `tests/fixtures/fubon_zco_7717_rally.html`、`fubon_zco_empty.html` | 新（已存） | 真實頁面（7717 11/07～12/02、8183 查無） |

---

### Task 1: 富邦解析器

**Files:** Create `scrapers/fubon_branch.py`; Test `tests/test_fubon_branch.py`

- [ ] **Step 1: 寫失敗測試**

```python
"""富邦分點頁解析（fixture 是 2026-12-07 抓的真頁面，Big5）。"""
from datetime import date
from pathlib import Path

import pytest

from scrapers import fubon_branch as fb

FIX = Path(__file__).resolve().parent / "fixtures"


def _html(name):
    return (FIX / name).read_bytes().decode("big5", errors="replace")


def test_parse_7717_rally_top15_both_sides():
    rows = fb.parse_page(_html("fubon_zco_7717_rally.html"))
    buy = [r for r in rows if r["side"] == "buy"]
    sell = [r for r in rows if r["side"] == "sell"]
    assert len(buy) == 15 and len(sell) == 15
    assert buy[0] == {"side": "buy", "rank": 1, "broker": "美商高盛", "buy": 1151, "sell": 481, "net": 670}
    assert sell[0]["broker"] == "凱基-中港" and sell[0]["net"] == -149
    assert all(r["buy"] - r["sell"] == r["net"] for r in rows)
    assert [r["rank"] for r in buy] == list(range(1, 16))


def test_parse_empty_page_returns_no_rows():
    assert fb.parse_page(_html("fubon_zco_empty.html")) == []


def test_parse_layout_change_raises():
    with pytest.raises(fb.FubonLayoutError):
        fb.parse_page("<html><body>維護中</body></html>")


def test_range_url_uses_unpadded_dates():
    assert fb.range_url("7717", date(2026, 11, 7), date(2026, 12, 2)).endswith("?a=7717&e=2026-11-7&f=2026-12-2")


def test_fetch_range_rejects_non_200(monkeypatch):
    class R:
        status_code = 503
        content = b""
    monkeypatch.setattr(fb, "_throttle", lambda: None)
    sess = type("S", (), {"get": lambda self, url, timeout: R()})()
    with pytest.raises(fb.FubonFetchError):
        fb.fetch_range("7717", date(2026, 12, 3), date(2026, 12, 7), session=sess)
```

- [ ] **Step 2:** `python -m pytest -q tests/test_fubon_branch.py` → FAIL（模組不存在）
- [ ] **Step 3: 實作**

```python
"""富邦證券（MoneyDJ 系統）券商分點前 15 買超／賣超（規格 docs/superpowers/specs/2026-12-07-branch-exit.md §7）。

唯一准連富邦的檔（tests/test_data_source_boundary.py 擋）；只抓分點，不抓股價。非官方來源，
頁面改版就會讀不到——解析不到表頭直接丟 FubonLayoutError，不要猜。
"""
import logging
import re
import time
from datetime import date

import requests

logger = logging.getLogger(__name__)

BASE_URL = "https://fubon-ebrokerdj.fbs.com.tw/z/zc/zco/zco.djhtm"
REQUEST_GAP_SECONDS = 1.0        # 每次請求至少間隔（規格 §7）
TIMEOUT_SECONDS = 20
_HEADER = "買超券商"
_EMPTY = "查無"                  # 當天沒成交／停牌：頁面寫「查無(代號)券商分點-進出明細」
_NUM = re.compile(r"^-?[\d,]+$")
_last_request = 0.0


class FubonFetchError(Exception):
    """連線失敗、非 200。"""


class FubonLayoutError(Exception):
    """頁面版面跟預期不同（富邦改版）。"""


def range_url(stock_id: str, start: date, end: date) -> str:
    d = lambda x: f"{x.year}-{x.month}-{x.day}"  # noqa: E731  富邦網址日期不補 0
    return f"{BASE_URL}?a={stock_id}&e={d(start)}&f={d(end)}"


def _cells(tr: str) -> list[str]:
    return [re.sub(r"<[^>]+>|&nbsp;", "", c).strip() for c in re.findall(r"<td[^>]*>(.*?)</td>", tr, re.S | re.I)]


def parse_page(html: str) -> list[dict]:
    """一頁 → [{side, rank, broker, buy, sell, net}]；張數，賣超那邊 net 為負。一列 10 格：左 5 買超、右 5 賣超。"""
    if _HEADER not in html:
        raise FubonLayoutError("找不到「買超券商」表頭")
    rows, rank = [], {"buy": 0, "sell": 0}
    for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", html, re.S | re.I):
        cells = _cells(tr)
        for side, k in (("buy", 0), ("sell", 5)):
            seg = cells[k:k + 5]
            if len(seg) == 5 and seg[0] and all(_NUM.match(x) for x in seg[1:4]):
                buy, sell, amount = (int(x.replace(",", "")) for x in seg[1:4])
                rank[side] += 1
                rows.append({"side": side, "rank": rank[side], "broker": seg[0], "buy": buy, "sell": sell,
                             "net": amount if side == "buy" else -amount})
    if not rows and _EMPTY not in html:
        raise FubonLayoutError("有表頭但讀不到分點列")
    return rows


def _throttle() -> None:
    global _last_request
    wait = REQUEST_GAP_SECONDS - (time.monotonic() - _last_request)
    if wait > 0:
        time.sleep(wait)
    _last_request = time.monotonic()


def fetch_range(stock_id: str, start: date, end: date, session=None) -> list[dict]:
    """抓一個區間（含頭尾）的前 15 買超＋前 15 賣超。失敗丟 FubonFetchError／FubonLayoutError，呼叫端決定要不要略過。"""
    _throttle()
    sess = session or requests
    try:
        r = sess.get(range_url(stock_id, start, end), timeout=TIMEOUT_SECONDS)
    except requests.RequestException as exc:
        raise FubonFetchError(f"{stock_id} {start}～{end} 連線失敗：{exc}") from exc
    if r.status_code != 200:
        raise FubonFetchError(f"{stock_id} {start}～{end} HTTP {r.status_code}")
    return parse_page(r.content.decode("big5", errors="replace"))
```

- [ ] **Step 4:** `python -m pytest -q tests/test_fubon_branch.py` → PASS
- [ ] **Step 5:** commit `feat: 富邦分點頁解析（scrapers/fubon_branch.py）`

### Task 2: 資料來源邊界

**Files:** Modify `tests/test_data_source_boundary.py`

- [ ] **Step 1: 加常數與檢查**（在 Yahoo 常數下面）

```python
# 富邦分點（2026-12-07 Cody 同意的例外，規格 2026-12-07-branch-exit.md §7）：只准 scrapers/fubon_branch.py，
# 只抓分點；那支檔不准出現行情欄位（不准拿來抓股價）。
FUBON_STRINGS = ("fbs.com.tw",)   # 只放一個：同一個網址同時含兩個字串會被記兩次違規
FUBON_ALLOWED_FILES = {"scrapers/fubon_branch.py"}
```

`_names()` 的字串掃描改成 `for s in SOURCE_STRINGS + YAHOO_STRINGS + FUBON_STRINGS:`；`_violations()` 在 Yahoo 分支後加：

```python
            elif name in FUBON_STRINGS:
                if rel not in FUBON_ALLOWED_FILES:
                    bad.append(f"{rel}:{line} 用到富邦分點來源（只准 scrapers/fubon_branch.py）")
```

新測試：

```python
def test_boundary_detects_fubon_outside_branch_scraper(tmp_path, monkeypatch):
    (tmp_path / "scrapers").mkdir()
    (tmp_path / "scrapers" / "twse.py").write_text("U = 'https://fubon-ebrokerdj.fbs.com.tw/z/zc/zco/zco.djhtm'\n", encoding="utf-8")
    (tmp_path / "scrapers" / "fubon_branch.py").write_text("U = 'https://fubon-ebrokerdj.fbs.com.tw/z'\n", encoding="utf-8")
    monkeypatch.setattr(sys.modules[__name__], "ROOT", tmp_path)
    assert _violations() == ["scrapers/twse.py:1 用到富邦分點來源（只准 scrapers/fubon_branch.py）"]


def test_fubon_scraper_fetches_no_prices():
    """fubon_branch 只抓分點：檔案裡不能有行情欄位名稱（close／open／high／low／volume）。"""
    tree = ast.parse((ROOT / "scrapers" / "fubon_branch.py").read_text(encoding="utf-8"))
    names = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)} | {
        n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str)}
    assert not names & {"close", "open", "high", "low", "volume", "daily_prices"}
```

- [ ] **Step 2:** `python -m pytest -q tests/test_data_source_boundary.py` → PASS（先把 fubon_branch 的 URL 放到 twse.py 試，確認會擋）
- [ ] **Step 3:** commit `test: 富邦分點來源只准 scrapers/fubon_branch.py`

### Task 3: `branch_ranges` 表與存取

**Files:** Modify `screener/database.py`（`init_db`）；Create `storage/branch_ranges.py`；Test `tests/test_branch_ranges_store.py`

- [ ] **Step 1: 測試**

```python
from datetime import date, datetime

import duckdb

from storage import branch_ranges as br


def _con():
    con = duckdb.connect(":memory:")
    br.ensure_table(con)
    return con


def test_save_and_load_roundtrip():
    con = _con()
    rows = [{"side": "buy", "rank": 1, "broker": "美商高盛", "buy": 1151, "sell": 481, "net": 670}]
    br.save_range(con, "7717", date(2026, 11, 7), date(2026, 12, 2), rows, datetime(2026, 12, 7, 17))
    assert br.has_range(con, "7717", date(2026, 11, 7), date(2026, 12, 2))
    df = br.load(con, ["7717"])
    assert df.iloc[0]["broker"] == "美商高盛" and df.iloc[0]["net"] == 670


def test_empty_result_is_remembered_not_refetched():
    con = _con()
    br.save_range(con, "8183", date(2026, 12, 4), date(2026, 12, 4), [], datetime(2026, 12, 7, 17))
    assert br.has_range(con, "8183", date(2026, 12, 4), date(2026, 12, 4))
    assert br.load(con, ["8183"]).query("side != 'none'").empty


def test_save_same_range_replaces():
    con = _con()
    a = [{"side": "buy", "rank": 1, "broker": "A", "buy": 2, "sell": 1, "net": 1}]
    br.save_range(con, "1", date(2026, 1, 1), date(2026, 1, 2), a, datetime(2026, 1, 2))
    br.save_range(con, "1", date(2026, 1, 1), date(2026, 1, 2), a, datetime(2026, 1, 3))
    assert len(br.load(con, ["1"])) == 1
```

- [ ] **Step 2: 實作 `storage/branch_ranges.py`**

```python
"""branch_ranges：富邦分點區間查詢結果（規格 2026-12-07-branch-exit.md §10）。同一區間抓過就不再抓；
查無（當天沒成交）存一列 side='none'，避免每天重抓。"""
from datetime import date, datetime

import pandas as pd

DDL = """CREATE TABLE IF NOT EXISTS branch_ranges (
    stock_id VARCHAR, start_date DATE, end_date DATE, side VARCHAR, rank INTEGER,
    broker VARCHAR, buy INTEGER, sell INTEGER, net INTEGER, fetched_at TIMESTAMP,
    PRIMARY KEY (stock_id, start_date, end_date, side, rank))"""


def ensure_table(con) -> None:
    con.execute(DDL)


def has_range(con, stock_id: str, start: date, end: date) -> bool:
    return con.execute("SELECT 1 FROM branch_ranges WHERE stock_id=? AND start_date=? AND end_date=? LIMIT 1",
                       [stock_id, start, end]).fetchone() is not None


def save_range(con, stock_id: str, start: date, end: date, rows: list[dict], fetched_at: datetime) -> None:
    con.execute("DELETE FROM branch_ranges WHERE stock_id=? AND start_date=? AND end_date=?", [stock_id, start, end])
    data = rows or [{"side": "none", "rank": 0, "broker": "", "buy": 0, "sell": 0, "net": 0}]
    con.executemany("INSERT INTO branch_ranges VALUES (?,?,?,?,?,?,?,?,?,?)",
                    [[stock_id, start, end, r["side"], r["rank"], r["broker"], r["buy"], r["sell"], r["net"], fetched_at]
                     for r in data])


def load(con, stock_ids=None) -> pd.DataFrame:
    sql = "SELECT * FROM branch_ranges"
    if stock_ids is not None:
        ids = list(stock_ids) or [""]
        sql += f" WHERE stock_id IN ({','.join('?' * len(ids))})"
        return con.execute(sql, ids).df()
    return con.execute(sql).df()
```

`screener/database.py::init_db()` 最後、`con.close()` 之前加（`con` 是 `get_conn()` 開的）：

```python
    from storage.branch_ranges import ensure_table as _ensure_branch_ranges
    _ensure_branch_ranges(con)
```

- [ ] **Step 3:** 測試 PASS → commit `feat: branch_ranges 表與存取`

### Task 4: 波段與分級（純函式）

**Files:** Create `processors/branch_exit.py`; Test `tests/test_branch_exit.py`

- [ ] **Step 1: 測試**（合成行情＋7717 三段真實數字）

```python
from datetime import date, timedelta

import pandas as pd

from processors import branch_exit as be


def _px(closes, vol=5000):
    d0 = date(2026, 5, 1)
    return pd.DataFrame({"date": [d0 + timedelta(days=i) for i in range(len(closes))],
                         "close": closes, "high": [c * 1.01 for c in closes], "low": [c * 0.99 for c in closes],
                         "volume": vol})


def _strong():
    # 100 天橫盤 100 → 低點 80 → 15 天漲到 161 → 拉回到 130；共 121 天（find_swing 至少要 120 天）
    return [100] * 100 + [90, 85, 80] + [80 + 5.4 * i for i in range(1, 16)] + [150, 140, 130]


def test_find_swing_strong_stock():
    s = be.find_swing(_px(_strong()))
    assert s is not None
    px = _px(_strong())
    assert s["low_date"] == px["date"][102] and s["high_date"] == px["date"][117]
    assert s["periods"]["base"] == (px["date"][83], px["date"][102])     # 低點前 20 個交易日（含低點）
    assert s["periods"]["rally"] == (px["date"][103], px["date"][117])
    assert s["periods"]["after"] == (px["date"][118], px["date"][120])
    assert s["up_days"] == 15 and round(s["gain"], 4) == round(161 * 1.01 / (80 * 0.99) - 1, 4)


def test_find_swing_rejects_weak_or_illiquid():
    assert be.find_swing(_px([100] * 130)) is None                       # 沒漲
    assert be.find_swing(_px(_strong()[-119:])) is None                  # 不到 120 天
    assert be.find_swing(_px(_strong(), vol=1)) is None                  # 成交值不到 3,000 萬
    still_high = _strong()[:-3] + [160, 161, 161]
    assert be.find_swing(_px(still_high)) is None                        # 沒拉回 10%


R = lambda side, rank, broker, b, s: {"side": side, "rank": rank, "broker": broker, "buy": b, "sell": s,  # noqa: E731
                                      "net": b - s}

BASE_7717 = [R("buy", 1, "第一金", 82, 2), R("buy", 4, "凱基-台北", 441, 413), R("buy", 8, "台灣摩根士丹利", 181, 166),
             R("sell", 1, "統一-敦南", 6, 105)]
RALLY_7717 = [R("buy", 1, "美商高盛", 1151, 481), R("buy", 2, "新加坡商瑞銀", 699, 307),
              R("buy", 3, "台灣摩根士丹利", 740, 361), R("buy", 12, "凱基-台北", 1169, 1121),
              R("sell", 1, "凱基-中港", 14, 163)]
AFTER_7717 = [R("buy", 1, "凱基-永和", 105, 2), R("sell", 1, "新加坡商瑞銀", 104, 280),
              R("sell", 3, "台灣摩根士丹利", 101, 203), R("sell", 5, "凱基-台北", 206, 281)]


def test_classify_7717():
    out = be.classify(BASE_7717, RALLY_7717, AFTER_7717)
    bottom = {r["broker"]: r for r in out["bottom"]}
    assert set(bottom) == {"台灣摩根士丹利", "凱基-台北"}               # 第一金只有底部買，不算
    assert bottom["凱基-台北"]["status"] == "離場"                       # 先前 28+48=76，賣 75
    assert bottom["台灣摩根士丹利"]["status"] == "減碼"                  # 15+379=394，賣 102
    pushers = {r["broker"]: r for r in out["pushers"]}
    assert pushers["新加坡商瑞銀"]["status"] == "減碼"                   # 392，賣 176
    assert pushers["美商高盛"]["status"] == "進出不大"                   # 拉回前 15 沒有它
    assert pushers["台灣摩根士丹利"]["also_bottom"] is True
    assert out["summary"] == {"bottom": {"離場": 1, "減碼": 1, "續抱": 0, "進出不大": 0},
                              "pushers": {"離場": 1, "減碼": 2, "續抱": 0, "進出不大": 1}}


def test_classify_holding_when_still_buying():
    out = be.classify([R("buy", 1, "A", 10, 0)], [R("buy", 1, "A", 20, 0)], [R("buy", 1, "A", 5, 0)])
    assert out["bottom"][0]["status"] == "續抱" and out["bottom"][0]["after"] == 5
```

- [ ] **Step 2: 實作 `processors/branch_exit.py`**

```python
"""強勢股分點離場（規格 docs/superpowers/specs/2026-12-07-branch-exit.md）。純函式，不連網、不碰 DB。

波段用官方行情（daily_prices）的 high／low／close；分點只用富邦前 15 買超／賣超（scrapers/fubon_branch.py）。
門檻都沒回測，頁面標「觀察用、未回測」。
"""
from datetime import date

import pandas as pd

LOOKBACK_DAYS = 120          # 找波段低點的範圍（交易日）
BASE_DAYS = 20               # 底部＝低點前 20 個交易日（含低點）
MIN_GAIN = 0.30              # 低點 → 高點漲幅
MIN_TURNOVER = 3e7           # 近 20 日平均成交值（同熱度門檻）
MAX_FROM_HIGH = -0.10        # 最新收盤離高點至少跌 10%
HIGH_WITHIN = 20             # 高點在近 20 個交易日內
MIN_UP_DAYS = 10             # 上漲段至少 10 個交易日
EXIT_RATIO = 0.5             # 賣超 ≥ 先前累計買超的一半 → 離場
STATUSES = ("離場", "減碼", "續抱", "進出不大")
PERIODS = ("base", "rally", "after")


def find_swing(px: pd.DataFrame) -> dict | None:
    """單檔行情（date, high, low, close, volume[張]，可未排序）→ 波段；不符合強勢股篩選回 None。"""
    p = px.dropna(subset=["high", "low", "close"]).sort_values("date").reset_index(drop=True)
    if len(p) < LOOKBACK_DAYS or (p["low"].tail(LOOKBACK_DAYS) <= 0).any():
        return None
    start = len(p) - LOOKBACK_DAYS
    i = start + int(p["low"].iloc[start:].to_numpy().argmin())
    j = i + int(p["high"].iloc[i:].to_numpy().argmax())
    last = len(p) - 1
    gain = p.at[j, "high"] / p.at[i, "low"] - 1
    from_high = p.at[last, "close"] / p.at[j, "high"] - 1
    turnover = (p["close"] * p["volume"] * 1000).tail(20).mean()
    if (gain < MIN_GAIN or turnover < MIN_TURNOVER or from_high > MAX_FROM_HIGH
            or last - j > HIGH_WITHIN - 1 or j - i < MIN_UP_DAYS or j == last):
        return None
    after = p.iloc[j + 1:]
    d = lambda k: p.at[k, "date"]  # noqa: E731
    return {
        "low_date": d(i), "low": float(p.at[i, "low"]), "high_date": d(j), "high": float(p.at[j, "high"]),
        "gain": float(gain), "from_high": float(from_high), "up_days": j - i, "close": float(p.at[last, "close"]),
        "pullback_low_date": after.loc[after["close"].idxmin(), "date"],
        "periods": {"base": (d(max(0, i - BASE_DAYS + 1)), d(i)), "rally": (d(i + 1), d(j)),
                    "after": (d(j + 1), d(last))},
    }


def _side(rows, side) -> dict:
    """{分點: 張數}；買超那邊是買超張數、賣超那邊是賣超張數（正數）。依名次排。"""
    return {r["broker"]: abs(r["net"]) for r in sorted(rows, key=lambda r: r["rank"]) if r["side"] == side}


def _status(prior: int, broker: str, after_buy: dict, after_sell: dict) -> tuple[str, int | None]:
    if broker in after_sell:
        sold = after_sell[broker]
        return ("離場" if sold >= EXIT_RATIO * prior else "減碼"), -sold
    if broker in after_buy:
        return "續抱", after_buy[broker]
    return "進出不大", None


def _count(rows) -> dict:
    return {s: sum(r["status"] == s for r in rows) for s in STATUSES}


def classify(base: list[dict], rally: list[dict], after: list[dict]) -> dict:
    """三段的前 15 買超／賣超 → 兩組分點與狀態（規格 §5、§6）。"""
    bb, rb = _side(base, "buy"), _side(rally, "buy")
    ab, asell = _side(after, "buy"), _side(after, "sell")
    bottom, pushers = [], []
    for broker, rally_net in rb.items():
        if broker in bb:
            status, after_net = _status(bb[broker] + rally_net, broker, ab, asell)
            bottom.append({"broker": broker, "base": bb[broker], "rally": rally_net, "after": after_net, "status": status})
        status, after_net = _status(rally_net, broker, ab, asell)
        pushers.append({"broker": broker, "rally": rally_net, "after": after_net, "status": status,
                        "also_bottom": broker in bb})
    return {"bottom": bottom, "pushers": pushers, "summary": {"bottom": _count(bottom), "pushers": _count(pushers)}}


def _iso(d) -> str:
    return str(d)[:10]


def build_payload(swing: dict, ranges: dict, asof: date | None = None) -> dict:
    """ranges：{"base"|"rally"|"after": [列] 或 None（沒抓到）}。任何一段沒抓到 → error 版。"""
    head = {
        "v": 1, "source": "富邦證券（非官方）",
        "low": {"date": _iso(swing["low_date"]), "price": swing["low"]},
        "high": {"date": _iso(swing["high_date"]), "price": swing["high"]},
        "gain": round(swing["gain"] * 100, 1), "from_high": round(swing["from_high"] * 100, 1),
        "up_days": swing["up_days"], "pullback_low_date": _iso(swing["pullback_low_date"]),
        "periods": {k: [_iso(a), _iso(b)] for k, (a, b) in swing["periods"].items()},
        "asof": _iso(asof or swing["periods"]["after"][1]),
    }
    if any(ranges.get(k) is None for k in PERIODS):
        return {**head, "error": "分點資料暫時抓不到"}
    return {**head, **classify(ranges["base"], ranges["rally"], ranges["after"])}
```

- [ ] **Step 3:** `python -m pytest -q tests/test_branch_exit.py` → PASS → commit `feat: 強勢股波段與分點離場分級`

### Task 5: 收盤那輪補抓（main）

**Files:** Modify `main.py`; Test `tests/test_main_branch.py`

- [ ] **Step 1: 實作**（放在 `_publish_stock_chips` 定義之前）

```python
BRANCH_MAX_REQUESTS = 400        # 一輪最多打富邦幾次（55 檔 × 3 段 ≈ 165；第一天全新也夠）
BRANCH_MAX_CONSECUTIVE_FAILS = 5 # 連續失敗幾檔就整輪停（富邦掛了，不要每檔等 20 秒逾時）


def _update_branch_ranges(realtime: bool, db_path: str = "data/screener.db",
                          max_requests: int = BRANCH_MAX_REQUESTS) -> dict:
    """強勢股分點（規格 2026-12-07-branch-exit.md §7）：收盤那輪補抓缺的富邦區間，存 branch_ranges。
    失敗只記 log，不影響頁面與推薦。回傳 {"stocks", "fetched", "failed"}。"""
    out = {"stocks": 0, "fetched": 0, "failed": 0}
    streak = 0
    if realtime:
        return out
    from processors.branch_exit import PERIODS, find_swing
    from scrapers.fubon_branch import FubonFetchError, FubonLayoutError, fetch_range
    from storage import branch_ranges as br
    try:
        con = connect_rw(db_path)
    except Exception as exc:
        logger.error("分點：開不了 DB，這次跳過：%s", exc)
        return out
    try:
        br.ensure_table(con)
        px = con.execute("SELECT stock_id, date, high, low, close, volume FROM daily_prices "
                         "WHERE date >= (SELECT max(date) FROM daily_prices) - INTERVAL 260 DAY").df()
        px["date"] = pd.to_datetime(px["date"]).dt.date
        for sid, g in px.groupby("stock_id"):
            swing = find_swing(g)
            if swing is None:
                continue
            out["stocks"] += 1
            for period in PERIODS:
                start, end = swing["periods"][period]
                if br.has_range(con, sid, start, end):
                    continue
                if out["fetched"] + out["failed"] >= max_requests:
                    logger.warning("分點：這輪已打 %d 次富邦，剩下的下次收盤再抓", max_requests)
                    return out
                try:
                    rows = fetch_range(sid, start, end)
                except (FubonFetchError, FubonLayoutError) as exc:
                    out["failed"] += 1
                    streak += 1
                    logger.warning("分點 %s %s 抓不到：%s", sid, period, exc)
                    if streak >= BRANCH_MAX_CONSECUTIVE_FAILS:
                        logger.error("分點：富邦連續 %d 次失敗，這輪停止（下次收盤再試）", streak)
                        return out
                    break                                # 規格 §7：該檔這次失敗，換下一檔，不重試
                streak = 0
                br.save_range(con, sid, start, end, rows, datetime.now())
                out["fetched"] += 1
    except Exception as exc:
        logger.error("分點更新失敗（下次收盤重試）：%s", exc)
    finally:
        con.close()
        logger.info("分點：強勢股 %d 檔，新抓 %d 段、失敗 %d 段", out["stocks"], out["fetched"], out["failed"])
    return out
```

`run()` 收盤那段：

```python
        if not realtime:
            _update_branch_ranges(realtime)          # 先補分點，下一行的個股籌碼 JSON 才帶得到
            _publish_stock_chips(push=False)     # 跟這次 push 一起帶上（盤中不產）
```

（`connect_rw`、`pd`、`datetime` 是 main.py 既有 import；main.py 沒有 `DB_PATH` 常數，路徑照既有寫法用 `"data/screener.db"`。）

- [ ] **Step 2: 測試**（tmp DuckDB、假 fetch）

```python
from datetime import date, timedelta

import duckdb
import pandas as pd

import main


def _db(tmp_path, closes):
    path = tmp_path / "s.db"
    con = duckdb.connect(str(path))
    d0 = date(2026, 5, 1)
    df = pd.DataFrame({"stock_id": "7717", "date": [d0 + timedelta(days=i) for i in range(len(closes))],
                       "close": closes, "high": [c * 1.01 for c in closes], "low": [c * 0.99 for c in closes],
                       "volume": 5000})
    con.execute("CREATE TABLE daily_prices AS SELECT * FROM df")
    con.close()
    return str(path)


STRONG = [100] * 100 + [90, 85, 80] + [80 + 5.4 * i for i in range(1, 16)] + [150, 140, 130]


def test_update_fetches_three_periods_once(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr("scrapers.fubon_branch.fetch_range",
                        lambda sid, s, e, session=None: calls.append((sid, s, e)) or [])
    path = _db(tmp_path, STRONG)
    assert main._update_branch_ranges(False, db_path=path) == {"stocks": 1, "fetched": 3, "failed": 0}
    assert main._update_branch_ranges(False, db_path=path)["fetched"] == 0      # 抓過不重抓
    assert len(calls) == 3


def test_update_failure_is_isolated(tmp_path, monkeypatch):
    from scrapers.fubon_branch import FubonFetchError

    def boom(*a, **k):
        raise FubonFetchError("503")
    monkeypatch.setattr("scrapers.fubon_branch.fetch_range", boom)
    # 第一段失敗就換下一檔（不再抓同檔其他段）
    assert main._update_branch_ranges(False, db_path=_db(tmp_path, STRONG)) == {"stocks": 1, "fetched": 0, "failed": 1}


def test_update_stops_after_consecutive_failures(tmp_path, monkeypatch):
    from scrapers.fubon_branch import FubonFetchError
    calls = []

    def boom(*a, **k):
        calls.append(a)
        raise FubonFetchError("timeout")
    monkeypatch.setattr("scrapers.fubon_branch.fetch_range", boom)
    monkeypatch.setattr(main, "BRANCH_MAX_CONSECUTIVE_FAILS", 1)
    main._update_branch_ranges(False, db_path=_db(tmp_path, STRONG))
    assert len(calls) == 1


def test_update_skipped_intraday(tmp_path):
    assert main._update_branch_ranges(True, db_path=str(tmp_path / "none.db"))["stocks"] == 0
```

- [ ] **Step 3:** PASS → commit `feat: 收盤那輪補抓強勢股分點`

### Task 6: 個股籌碼 JSON 帶 `branch`

**Files:** Modify `export/stock_chips_data.py`; Test 既有 `tests/test_stock_chips_data.py`（加測試）

- [ ] **Step 1: 改動**
  - `PRICE_LOOKBACK_DAYS = 260`（120 交易日＋底部 20 日，日曆天抓寬）。
  - `_prices()` 的 SELECT 多 `high, low`。
  - `data_key()`：在迴圈後加分點鍵（表不存在就 None）：

```python
    try:
        t, n = con.execute("SELECT max(fetched_at), count(*) FROM branch_ranges").fetchone()
        out["branch"] = f"{str(t)[:19]}:{n}" if t is not None else None
    except duckdb.CatalogException:
        out["branch"] = None
```

  - 注意 `publish()` 用 `key.values()` 解析日期：改成只取 `_KEY_TABLES` 的鍵：`dates = [date.fromisoformat(key[k].split(":")[0]) for k, _ in _KEY_TABLES if key.get(k)]`。
  - `_load()` 加 `"branch": _branch_rows(con)`：

```python
def _branch_rows(con) -> pd.DataFrame:
    try:
        df = con.execute("SELECT * FROM branch_ranges").df()
    except duckdb.CatalogException:
        return pd.DataFrame(columns=["stock_id", "start_date", "end_date", "side", "rank", "broker", "buy", "sell", "net"])
    for c in ("start_date", "end_date"):
        df[c] = pd.to_datetime(df[c]).dt.date
    return df
```

  - `publish()` 迴圈裡 `payload = build_stock(...)` 之後：

```python
        branch = branch_for(tables["px"].get(sid, empty), tables["branch"].get(sid, empty))
        if branch:
            payload["branch"] = branch
```

    `tables` 建立時 `_by_stock` 對 branch 一樣適用（有 stock_id 欄）。

  - 新函式：

```python
def branch_for(px: pd.DataFrame, ranges: pd.DataFrame) -> dict | None:
    """符合強勢股篩選才有；三段區間在 branch_ranges 找完全相同的 (start, end)，沒有就是 None（error 版）。"""
    if px is None or px.empty or "high" not in px:
        return None
    swing = find_swing(px)
    if swing is None:
        return None
    got = {}
    for period, (s, e) in swing["periods"].items():
        rows = ranges[(ranges["start_date"] == s) & (ranges["end_date"] == e)] if not ranges.empty else ranges
        got[period] = None if rows.empty else [r for r in rows.to_dict("records") if r["side"] != "none"]
    return build_payload(swing, got)
```

    import：`from processors.branch_exit import build_payload, find_swing`。

- [ ] **Step 2: 測試**（沿用該測試檔既有建 tmp DB 的 helper；加兩個）
  - 有 `branch_ranges` 三段 → `docs/stocks/<id>.json` 有 `branch`，`branch["bottom"]` 正確。
  - 沒有 `branch_ranges` 表的舊 DB → publish 照常、沒有 `branch`。
  - 強勢股但只抓到兩段 → `branch["error"] == "分點資料暫時抓不到"`。

- [ ] **Step 3:** PASS → commit `feat: 個股籌碼 JSON 帶強勢股分點`

### Task 7: 個股籌碼頁「分點」區塊

**Files:** Modify `export/stock_chips_view.py`; Test 既有 view 測試檔（node 不在環境時用字串檢查）

- [ ] **Step 1: JS**（`_skvInsider` 前面加；`renderStockView` 的最後一行改成 `${_skvInst(p)}${_skvBranch(p)}${_skvInsider(p)}`）

```js
const _SKV_BRANCH_COLOR = {'離場': 'var(--ui-down,#37B25C)', '減碼': 'var(--ui-accent,#F0BB55)', '續抱': 'var(--ui-up,#E6432F)', '進出不大': 'var(--ui-ink-3,#636B80)'};

function _skvLotsCell(v) {
  return v === null || v === undefined ? '<td style="color:var(--ui-ink-3,#636B80)">—</td>'
    : `<td style="color:${scColor(v)}">${scSigned(v, 0)}</td>`;
}

function _skvBranchStatus(s) {
  return `<td class="l"><b style="color:${_SKV_BRANCH_COLOR[s] || 'inherit'}">${scEsc(s)}</b></td>`;
}

function _skvBranchSummary(c) {
  return ['離場', '減碼', '續抱', '進出不大'].filter(s => c[s]).map(s => `${s} ${c[s]}`).join('、') || '—';
}

function _skvBranch(p) {
  const b = p.branch;
  if (!b) return '';
  const md = s => scEsc(String(s).slice(5).replace('-', '/'));
  const head = `<div class="skv-h2"><h2 id="skv-branch-h">分點</h2><span class="skv-observe">觀察用 · 未回測</span></div>`;
  const per = b.periods;
  const dates = `<div class="skv-meta"><span>底部 ${md(per.base[0])}～${md(per.base[1])}（低點 ${b.low.price}）</span>`
    + `<span>上漲段 ${md(per.rally[0])}～${md(per.rally[1])}（+${b.gain}%，${b.up_days} 日，高點 ${b.high.price}）</span>`
    + `<span>拉回＋反彈 ${md(per.after[0])}～${md(per.after[1])}（離高點 ${b.from_high}%，拉回低點 ${md(b.pullback_low_date)}）</span></div>`;
  const note = `<p class="skv-note">資料來源：${scEsc(b.source)}，只有各期間前 15 名買超／賣超分點，量小的分點看不到；資料日 ${md(b.asof)}。`
    + `離場＝拉回＋反彈期間賣超 ≥ 先前累計買超一半；減碼＝有賣但不到一半；續抱＝還在買；進出不大＝沒進前 15。</p>`;
  if (b.error) return `<section class="skv-card" aria-labelledby="skv-branch-h">${head}${dates}<div class="skv-empty">${scEsc(b.error)}（${md(b.asof)}）</div>${note}</section>`;
  const bottom = b.bottom.length
    ? `<div class="skv-table-wrap"><table><thead><tr><th class="l">分點</th><th>底部買超</th><th>上漲段買超</th><th>拉回＋反彈</th><th class="l">狀態</th></tr></thead><tbody>`
      + b.bottom.map(r => `<tr><td class="l">${scEsc(r.broker)}</td>${_skvLotsCell(r.base)}${_skvLotsCell(r.rally)}${_skvLotsCell(r.after)}${_skvBranchStatus(r.status)}</tr>`).join('')
      + '</tbody></table></div>'
    : '<div class="skv-empty">底部與上漲段都買超的分點：無</div>';
  const pushers = `<div class="skv-table-wrap"><table><thead><tr><th class="l">分點</th><th>上漲段買超</th><th>拉回＋反彈</th><th class="l">狀態</th></tr></thead><tbody>`
    + b.pushers.map(r => `<tr><td class="l">${scEsc(r.broker)}${r.also_bottom ? ' <small style="color:var(--ui-accent,#F0BB55)">也是底部收籌碼</small>' : ''}</td>${_skvLotsCell(r.rally)}${_skvLotsCell(r.after)}${_skvBranchStatus(r.status)}</tr>`).join('')
    + '</tbody></table></div>';
  const sum = `<p style="margin:0;font-size:.88rem">底部收籌碼 ${b.bottom.length} 家：${_skvBranchSummary(b.summary.bottom)}；上漲段推升 ${b.pushers.length} 家：${_skvBranchSummary(b.summary.pushers)}</p>`;
  return `<section class="skv-card" aria-labelledby="skv-branch-h">${head}${dates}${sum}
    <div class="skv-label">① 底部收籌碼分點（底部與上漲段都買超，張）</div>${bottom}
    <div class="skv-label">② 上漲段推升分點（上漲段買超前 15，張）</div>${pushers}${note}</section>`;
}
```

（`scSigned`、`scColor`、`scEsc` 是既有函式；先 grep 確認 `scSigned(v, 0)` 對整數輸出 `+75`／`−75`。）

- [ ] **Step 2: 測試**：view 產生的 JS 含 `_skvBranch(` 且 `renderStockView` 有呼叫；真頁面用 headless chrome 打 `chips.html#stock=7717`（tmp docs 複本＋假 `branch`）確認區塊出現、2330 沒有。
- [ ] **Step 3:** commit `feat: 個股籌碼頁分點區塊`

### Task 8: 回測腳本

**Files:** Create `scripts/bt_branch_exit.py`

- [ ] 每週最後一個交易日（DB 行情可算出 120＋20 日的第一週起）→ 對每檔 `find_swing(px 截到那天)` → 三段用 `branch_ranges` 快取、沒有才 `fetch_range`（同主流程）→ `classify` → 記錄 (日期, 股號, 底部收籌碼離場家數, 推升離場比例) 與之後 20 個交易日報酬（收盤價）。
- [ ] 分組：底部收籌碼 ≥1 家離場 vs 有底部收籌碼但 0 家離場；推升分點離場比例 ≥ 一半 vs 其他。逐年列 n、平均、中位數。
- [ ] 參數 `--db`（預設 data/screener.db）、`--out notes/YYYY-MM-DD-branch-exit-backtest.md`、`--max-requests`（可續跑）。
- [ ] 只在 `if __name__ == "__main__"` 跑；Cody 在 master 資料夾執行（會寫 DB 快取）。交接寫清楚指令。
- [ ] commit `feat: 分點離場回測腳本`

### Task 9: 真資料產出與交接

- [ ] master 真 DB 唯讀複製到 scratchpad，跑 `_update_branch_ranges` 寫 scratchpad 的 DB（真的打富邦，55 檔 ×3）→ `publish(db_path=tmp, out_dir=tmp)` → 7717.json 的 `branch` 對照規格 §2；2330 沒有 `branch`。
- [ ] headless chrome 截圖 7717 區塊。
- [ ] 全套 pytest；debug-tasks 交接（實際產出貼 7717 結果、55 檔數、抓取秒數）。
