"""docs/stocks/：個股籌碼 JSON（規格 docs/superpowers/specs/2026-11-27-stock-chips.md）。

每檔一個 `<代號>.json`，加上 `_sectors.json`（主族群比較表）與 `_meta.json`（這批用的資料日期）。
只讀 DB。同一組資料日期（行情、三大法人、融資、集保）已經產過就不重寫：排程收盤那輪、推薦發布那幾輪都會呼叫，
不能每輪都改一千多個檔。`_meta.json` 最後才寫，中途失敗下次會重來。
"""
import json
import re
from collections import defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path

import duckdb
import pandas as pd

from processors.branch_exit import build_payload, find_swing
from processors.stock_chips import HOLDER_HISTORY, build_stock, sector_rows
from recommend.data import DB_PATH, EVENTS_PATH, UNIVERSE_PATH, adj_multiplier, event_factors

OUT_DIR = Path("docs/stocks")
META_NAME = "_meta.json"
SECTORS_NAME = "_sectors.json"
SCHEMA_VERSION = 2
PRICE_LOOKBACK_DAYS = 260                        # 強勢股波段 120 交易日＋底部 20 日（原 60 日籌碼也夠），日曆天抓寬
SHAREHOLDER_LOOKBACK_DAYS = 7 * (HOLDER_HISTORY + 2)
_SAFE_ID = re.compile(r"^[0-9A-Za-z]{1,10}$")    # 股號直接當檔名，先擋怪字元
_KEY_TABLES = (("price", "daily_prices"), ("inst", "institutional"), ("margin", "margin"),
               ("foreign", "foreign_holdings"), ("shareholder", "shareholder"))


def _connect(db_path):
    try:
        return duckdb.connect(str(db_path), read_only=True)
    except duckdb.ConnectionException:
        # 同一個程序已有讀寫連線時不能再開唯讀（同 recommend/data.py::load_panel），這裡只做 SELECT
        return duckdb.connect(str(db_path))


def data_key(con) -> dict:
    """各來源「最新資料日:那天的筆數」；任何一個變了才重產。
    只看日期不夠：上市、上櫃同一天分開到（2026-11-30 融資先到上櫃），後到的市場日期不變，要靠筆數才知道要重產
    （Debugger 🔴）。"""
    out = {}
    for key, table in _KEY_TABLES:
        d, n = con.execute(f"SELECT max(date), count(*) FILTER (WHERE date = (SELECT max(date) FROM {table})) "
                           f"FROM {table}").fetchone()
        out[key] = f"{str(d)[:10]}:{n}" if d is not None else None
    try:                                          # 強勢股分點：每天新抓「拉回＋反彈」那段，抓到就要重產
        t, n = con.execute("SELECT max(fetched_at), count(*) FROM branch_ranges").fetchone()
        out["branch"] = f"{str(t)[:19]}:{n}" if t is not None else None
    except duckdb.CatalogException:               # 舊 DB 還沒有這張表
        out["branch"] = None
    return out


def _to_date(df: pd.DataFrame, col: str = "date") -> pd.DataFrame:
    if not df.empty:
        df[col] = pd.to_datetime(df[col]).dt.date
    return df


def _prices(con, since: date, events_path) -> pd.DataFrame:
    px = con.execute("SELECT stock_id, date, high, low, close, volume, change_pct FROM daily_prices WHERE date >= ?",
                     [since]).df()
    px["date"] = pd.to_datetime(px["date"])
    px = px.sort_values(["stock_id", "date"]).reset_index(drop=True)
    try:
        events = pd.read_csv(events_path, dtype={"stock_id": str})
        px["aclose"] = px["close"] * adj_multiplier(px, event_factors(events, px))
    except FileNotFoundError:
        px["aclose"] = px["close"]                # 沒有事件表：還原價＝原始價
    return _to_date(px)


def _load(con, newest: date | None, events_path) -> dict:
    since = (newest or date.today()) - timedelta(days=PRICE_LOOKBACK_DAYS)
    sh_since = (newest or date.today()) - timedelta(days=SHAREHOLDER_LOOKBACK_DAYS)
    q = lambda sql, *a: con.execute(sql, list(a)).df()  # noqa: E731
    return {
        "px": _prices(con, since, events_path),
        "inst": _to_date(q("SELECT stock_id, date, foreign_net, trust_net, dealer_net FROM institutional "
                           "WHERE date >= ?", since)),
        "margin": _to_date(q("SELECT stock_id, date, margin_balance, margin_change, short_balance FROM margin "
                             "WHERE date >= ?", since)),
        "fh": _to_date(q("SELECT stock_id, date, foreign_pct FROM foreign_holdings WHERE date >= ?", since)),
        "sh": _to_date(q("SELECT stock_id, date, lv12_15_pct, lv15_pct, lv12_15_cnt, total_shares FROM shareholder "
                         "WHERE date >= ?", sh_since)),
        "insider": _to_date(q("SELECT stock_id, report_date, company_shares, company_pledge_pct, major_holder_shares, "
                              "major_holder_pledge_pct FROM insider_holdings"), "report_date"),
        "branch": _branch_rows(con),
    }


def _branch_rows(con) -> pd.DataFrame:
    try:
        df = con.execute("SELECT stock_id, start_date, end_date, side, rank, broker, buy, sell, net "
                         "FROM branch_ranges").df()
    except duckdb.CatalogException:               # 舊 DB 還沒有這張表
        return pd.DataFrame()
    for c in ("start_date", "end_date"):
        df[c] = pd.to_datetime(df[c]).dt.date
    return df


def branch_for(px: pd.DataFrame, ranges: pd.DataFrame) -> dict | None:
    """強勢股分點區塊（規格 2026-12-07-branch-exit.md）：符合強勢股篩選才有。三段各找 branch_ranges 完全相同的
    (起, 迄)；有任何一段沒抓到 → error 版（頁面寫「分點資料暫時抓不到」）。"""
    if px is None or px.empty or "high" not in px:
        return None
    swing = find_swing(px)
    if swing is None:
        return None
    got = {}
    for period, (start, end) in swing["periods"].items():
        rows = (ranges[(ranges["start_date"] == start) & (ranges["end_date"] == end)]
                if ranges is not None and not ranges.empty else pd.DataFrame())
        got[period] = None if rows.empty else [r for r in rows.to_dict("records") if r["side"] != "none"]
    return build_payload(swing, got)


def _by_stock(df: pd.DataFrame) -> dict:
    return {sid: g.drop(columns="stock_id") for sid, g in df.groupby("stock_id")} if not df.empty else {}


def _ohlcv_by_stock(con, price_day: str | None) -> dict:
    """原始日 K，依交易日遞增。每列為 [日期, 開, 高, 低, 收, 量]。"""
    if not price_day:
        return {}
    rows = con.execute(
        """SELECT stock_id, date, open, high, low, close, volume
           FROM daily_prices
           WHERE date >= CAST(? AS DATE) - INTERVAL '1 year'
             AND isfinite(open) AND isfinite(high) AND isfinite(low) AND isfinite(close)
           ORDER BY stock_id, date""",
        [price_day],
    ).fetchall()
    by_stock = defaultdict(list)
    for sid, day, *values in rows:
        by_stock[sid].append([day.isoformat(), *values])
    return by_stock


def _write(path: Path, obj) -> None:
    path.write_text(json.dumps(obj, ensure_ascii=False, separators=(",", ":"), allow_nan=False), encoding="utf-8")


def _old_key(meta_path: Path):
    try:
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        return meta.get("key") if meta.get("v") == SCHEMA_VERSION else None
    except (OSError, ValueError, AttributeError):
        return None


def publish(db_path=None, universe_path=None, events_path=None, out_dir=None, force: bool = False) -> bool:
    """產生 docs/stocks/。回傳這次有沒有寫檔（資料日期沒變就 False）。
    沒給的路徑在呼叫當下才取模組常數，測試（tests/conftest.py）才能整個導到 tmp，不碰真的 DB 與 docs/。"""
    db_path = db_path or DB_PATH
    universe_path = universe_path or UNIVERSE_PATH
    events_path = events_path or EVENTS_PATH
    out_dir = Path(out_dir or OUT_DIR)
    con = _connect(db_path)
    try:
        key = data_key(con)
        if not force and _old_key(out_dir / META_NAME) == key:
            return False
        dates = [date.fromisoformat(key[k].split(":")[0]) for k, _ in _KEY_TABLES if key.get(k)]
        tables = {name: _by_stock(df) for name, df in _load(con, max(dates) if dates else None, events_path).items()}
        ohlcv = _ohlcv_by_stock(con, key["price"][:10] if key["price"] else None)
    finally:
        con.close()

    uni = pd.read_csv(universe_path, dtype=str, encoding="utf-8-sig")
    empty = pd.DataFrame()
    out_dir.mkdir(parents=True, exist_ok=True)
    written, by_sector = set(), {}
    for r in uni.itertuples(index=False):
        sid = str(r.stock_id)
        if not _SAFE_ID.match(sid):
            continue
        sector = r.meta_sector if isinstance(r.meta_sector, str) else ""
        payload = build_stock(sid, r.stock_name, r.exchange, sector,
                              *(tables[t].get(sid, empty) for t in ("px", "inst", "margin", "fh", "sh", "insider")))
        payload["v"] = SCHEMA_VERSION
        payload["ohlcv"] = ohlcv.get(sid, [])
        branch = branch_for(tables["px"].get(sid, empty), tables["branch"].get(sid, empty))
        if branch:
            payload["branch"] = branch
        _write(out_dir / f"{sid}.json", payload)
        written.add(f"{sid}.json")
        if sector:
            by_sector.setdefault(sector, []).append(payload)
    _write(out_dir / SECTORS_NAME, {s: sector_rows(ps) for s, ps in sorted(by_sector.items())})
    for f in out_dir.glob("*.json"):                # 已經不在股票池的股票
        if not f.name.startswith("_") and f.name not in written:
            f.unlink()
    _write(out_dir / META_NAME, {"v": SCHEMA_VERSION, "key": key, "count": len(written),
                                 "generated_at": datetime.now().isoformat(timespec="seconds")})
    return True
