"""docs/stocks/：個股籌碼 JSON（規格 docs/design/specs/2026-11-27-stock-chips.md）。

每檔一個 `<代號>.json`，加上 `_sectors.json`（主族群比較表）與 `_meta.json`（這批用的資料日期）。
只讀 DB。同一組資料日期（行情、三大法人、融資、集保）已經產過就不重寫：排程收盤那輪、推薦發布那幾輪都會呼叫，
不能每輪都改一千多個檔。`_meta.json` 最後才寫，中途失敗下次會重來。
"""
import hashlib
import json
import re
from collections import defaultdict
from datetime import date, datetime, timedelta
from io import BytesIO
from itertools import groupby
from pathlib import Path

import duckdb
import pandas as pd

from export.sector_secondary import load_secondary
from processors.branch_exit import build_payload, find_swing
from processors.kline_periods import period_bars
from processors import kell_plan
from processors.kell_scan import add_stock, market_change
from processors.kell_stages import build as kell_stages
from processors.stock_chips import HOLDER_HISTORY, build_stock, sector_rows
from recommend.data import DB_PATH, EVENTS_PATH, UNIVERSE_PATH, adj_multiplier, event_factors
from streak_utils import inst_days

OUT_DIR = Path("docs/stocks")
META_NAME = "_meta.json"
SECTORS_NAME = "_sectors.json"
SCHEMA_VERSION = 9  # 8＝連買天數：不到 1 張、沒有法人買賣都算中斷；9＝Kell 階段規則改版（加 1 讓全部個股重產）
SCAN_VERSION = 3    # _kell.json；3＝多了進場階段名單與大盤列
EVENT_MARKS = {"除權息": "除", "上櫃除權息": "除", "減資": "減", "上櫃減資": "減", "變更面額": "面", "上櫃變更面額": "面"}
WARMUP_YEARS = 6      # 週／月 MACD 暖機：12/26/9 要約 34 根才起算、再幾十根才收斂（12-18 Debugger 🔴）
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


def _prices(con, since: date, events) -> pd.DataFrame:
    px = con.execute("SELECT stock_id, date, high, low, close, volume, change_pct FROM daily_prices WHERE date >= ?",
                     [since]).df()
    px["date"] = pd.to_datetime(px["date"])
    px = px.sort_values(["stock_id", "date"]).reset_index(drop=True)
    px["aclose"] = px["close"] if events is None else px["close"] * adj_multiplier(px, event_factors(events, px))
    return _to_date(px)


def _load(con, newest: date | None, events) -> dict:
    since = (newest or date.today()) - timedelta(days=PRICE_LOOKBACK_DAYS)
    sh_since = (newest or date.today()) - timedelta(days=SHAREHOLDER_LOOKBACK_DAYS)
    q = lambda sql, *a: con.execute(sql, list(a)).df()  # noqa: E731
    return {
        "px": _prices(con, since, events),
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


def _read_events(raw: bytes, price_day: str | None):
    """只用截至行情日已生效的事件，避免尚未發生的事件改動還原價。"""
    if not raw or not price_day:
        return None
    events = pd.read_csv(BytesIO(raw), dtype={"stock_id": str})
    if events.empty:
        return None
    events["date"] = pd.to_datetime(events["date"])
    return events.loc[events["date"] <= price_day].reset_index(drop=True)


def _event_prices(row):
    """跳空參考價與漲跌基準。舊表沒有 base 時依官方事件讀法回退 ref。"""
    base = getattr(row, "base", None)
    return row.ref, row.ref if pd.isna(base) else base


def _markers_by_stock(events, price_day: str | None) -> dict:
    markers = defaultdict(list)
    if events is None or "src" not in events:
        return markers
    start = pd.Timestamp(price_day) - pd.DateOffset(years=1)
    recent = events.loc[events["date"] >= start].drop_duplicates(["stock_id", "date"], keep="last")
    for row in recent.sort_values("date").itertuples(index=False):
        mark = EVENT_MARKS.get(row.src)
        if mark:
            markers[row.stock_id].append([row.date.date().isoformat(), mark, row.src,
                                          None if pd.isna(row.pre_close) else row.pre_close,
                                          *_event_prices(row)])
    return markers


def _warmup_start(day: date) -> tuple[date, date]:
    """暖機從 WARMUP_YEARS 年前那個月的 1 號起算；查詢從那天所在的週一開始，週 K 每根都是整週。"""
    month1 = date(day.year - WARMUP_YEARS, day.month, 1)
    return month1 - timedelta(days=month1.weekday()), month1


def _split_periods(bars: list, cutoff: date, period_start, value_index: int = 4) -> tuple[list, list]:
    """期間開始日（週一／1 號）在 cutoff 之後的顯示；之前的只留收盤給 MACD 暖機。
    第一根顯示的因此是完整的一週／一月（12-18 Debugger 🟡2）；上市不到 1 年的第一根照樣顯示。"""
    shown = [bar for bar in bars if period_start(date.fromisoformat(bar[0])) >= cutoff]
    # value_index：暖機取哪一欄（上市櫃 [日,開,高,低,收,量] 取收盤 4；興櫃 [日,高,低,均價,量] 取均價 3）
    warm = [round(bar[value_index], 4) for bar in bars[:len(bars) - len(shown)]]
    if not shown and bars:          # 整段都在 cutoff 前（停牌很久）：至少顯示最後一根
        shown, warm = bars[-1:], warm[:-1]
    return shown, warm


def _ohlcv_by_stock(con, price_day: str | None, events, stock_ids=None, scan_context=None, calendar=None) -> dict:
    """同一批有效日 K。日線保留原始行情（1 年），週月線先按日還原再彙總；週月另帶前幾年收盤給 MACD 暖機。"""
    if not price_day:
        return {}
    last = date.fromisoformat(price_day)
    cutoff = date(last.year - 1, last.month, last.day) if (last.month, last.day) != (2, 29) else date(last.year - 1, 2, 28)
    query_from, month1 = _warmup_start(last)
    # 只輸出股票池。分批讀完整歷史，避免同時持有全市場的多年行情。
    if stock_ids is not None and len(stock_ids) > 100:
        out = {}
        for i in range(0, len(stock_ids), 100):
            out.update(_ohlcv_by_stock(con, price_day, events, stock_ids[i:i+100], scan_context, calendar))
        return out
    pool_filter = " AND stock_id IN (SELECT unnest(?))" if stock_ids is not None else ""
    rows = con.execute(
        """SELECT stock_id, date, open, high, low, close, volume
           FROM daily_prices
           WHERE date <= CAST(? AS DATE)
             AND isfinite(open) AND isfinite(high) AND isfinite(low) AND isfinite(close)
           """ + pool_filter + " ORDER BY stock_id, date",
        [last, stock_ids] if stock_ids is not None else [last],
    ).fetchall()
    if not rows:
        return {}
    if events is None:
        factors = [1.0] * len(rows)
    else:
        px = pd.DataFrame.from_records(rows, columns=["stock_id", "date", "open", "high", "low", "close", "volume"])
        px["date"] = pd.to_datetime(px["date"])
        factors = adj_multiplier(px, event_factors(events, px)).tolist()
    by_stock = {}
    start = 0
    for sid, group in groupby(rows, key=lambda row: row[0]):
        days = [row[1:] for row in group]
        end = start + len(days)
        adj = factors[start:end]
        # 原有週月暖機長度保持不變，日線 Kell 讀更早的日資料。
        first = next((i for i, row in enumerate(days) if row[0] >= query_from), len(days))
        wk, mo = period_bars(days[first:], adj[first:])
        mo = [bar for bar in mo if bar[0] >= month1.isoformat()]          # 查詢起點前半個月不完整
        wk, wk_warm = _split_periods(wk, cutoff, lambda d: d - timedelta(days=d.weekday()))
        mo, mo_warm = _split_periods(mo, cutoff, lambda d: d.replace(day=1))
        by_stock[sid] = {"ohlcv": [[day.isoformat(), *values] for day, *values in days if day >= cutoff],
                         "wk": wk, "mo": mo, "wk_warm": wk_warm, "mo_warm": mo_warm}
        if events is not None and days[-1][0] == last:
            args = None
            if scan_context:
                days_open, refs, market = scan_context
                args = days_open, refs.get(sid, {}), market
            by_stock[sid]["kell"] = kell_stages(
                days, adj, len(days)-len(by_stock[sid]["ohlcv"]), wk_warm, wk, scan_args=args, calendar=calendar)
        start = end
    return by_stock


def _latest_revenue(con, price_day: str | None) -> dict:
    """最近公布的月營收年增：{代號: (月份, 年增 %)}。次月 10 日前公布，該有的月份還沒進來就不放，不拿更舊的頂替。"""
    if not price_day:
        return {}
    day = date.fromisoformat(price_day)
    due = pd.Period(day, "M") - (1 if day.day > 10 else 2)
    try:
        rows = con.execute(
            "SELECT stock_id, revenue_month, reported_yoy_pct FROM monthly_revenue "
            "WHERE revenue_month >= ? AND revenue_month < ? AND (report_date IS NULL OR report_date <= ?) "
            "AND isfinite(reported_yoy_pct) ORDER BY revenue_month",
            [due.start_time.date(), day.replace(day=1), day]).fetchall()
    except duckdb.CatalogException:               # 舊 DB 還沒有這張表
        return {}
    return {sid: (str(month)[:7], yoy) for sid, month, yoy in rows}


def add_plan_context(kells: dict, sectors: dict, market: dict | None, revenue: dict, calendar: list) -> None:
    """補上要跨檔比較的大盤、領導股。kells＝{代號: kell}，sectors＝{代號: 主族群}。"""
    returns = defaultdict(dict)
    for sid, kell in kells.items():
        if sectors.get(sid):
            returns[sectors[sid]][sid] = kell["plan"]["ret20"]
    market_ret = kell_plan.market_return(market, calendar)
    for sid, kell in kells.items():
        plan = kell["plan"]
        peers = returns.get(sectors.get(sid)) or {sid: plan["ret20"]}
        plan["items"] = [kell_plan.market_item(market),
                         kell_plan.leader_item(peers, sid, market_ret, revenue.get(sid)), *plan["items"]]
        plan["total_cap"] = market["cap"] if market else None
        plan["market_ma30"] = market["ma30"] if market else None


def _write(path: Path, obj) -> None:
    path.write_text(json.dumps(obj, ensure_ascii=False, separators=(",", ":"), allow_nan=False), encoding="utf-8")


def _old_key(meta_path: Path):
    try:
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        return meta.get("key") if meta.get("v") == SCHEMA_VERSION else None
    except (OSError, ValueError, AttributeError):
        return None


def _is_emerging_json(path: Path) -> bool:
    try:
        return json.loads(path.read_text(encoding="utf-8")).get("market") == "emerging"
    except (OSError, ValueError, AttributeError):
        return False


def publish(db_path=None, universe_path=None, events_path=None, out_dir=None, force: bool = False, *, scan_day=None, index=None,
            market_history=None) -> bool:
    """產生 docs/stocks/。回傳這次有沒有寫檔（資料日期沒變就 False）。
    market_history(day)：回傳到 day 為止至少一年的加權收盤，真的要寫檔時才呼叫；抓不到就讓下一輪再試（鐵律 7）。
    沒給的路徑在呼叫當下才取模組常數，測試（tests/conftest.py）才能整個導到 tmp，不碰真的 DB 與 docs/。"""
    db_path = db_path or DB_PATH
    universe_path = universe_path or UNIVERSE_PATH
    events_path = events_path or EVENTS_PATH
    out_dir = Path(out_dir or OUT_DIR)
    try:
        raw = Path(events_path).read_bytes()
    except FileNotFoundError:
        raw = b""
    universe_raw = Path(universe_path).read_bytes()
    uni = pd.read_csv(BytesIO(universe_raw), dtype=str, encoding="utf-8-sig")
    secondary = load_secondary(Path(universe_path).with_name("sector_secondary.csv"), uni)
    con = _connect(db_path)
    try:
        key = data_key(con)
        # 同日換群也要更新個股與搜尋，避免價格日期沒變就沿用舊分類。
        key["classification_sha256"] = hashlib.sha256(
            universe_raw + b"\0" + json.dumps(secondary, sort_keys=True).encode()
        ).hexdigest()
        if raw:  # 同日補齊或修正事件表也要重產，不能沿用錯誤的價格口徑。
            key["events_sha256"] = hashlib.sha256(raw).hexdigest()
        if not scan_day and not force and _old_key(out_dir / META_NAME) == key:
            return False
        dates = [date.fromisoformat(key[k].split(":")[0]) for k, _ in _KEY_TABLES if key.get(k)]
        price_day = key["price"][:10] if key["price"] else None
        events = _read_events(raw, price_day)
        loaded = _load(con, max(dates) if dates else None, events)
        days = inst_days(loaded["inst"]["date"], loaded["inst"]["stock_id"], dict(zip(uni["stock_id"], uni["exchange"])))
        tables = {name: _by_stock(df) for name, df in loaded.items()}
        context = snapshot = None
        last_day = date.fromisoformat(price_day) if price_day else None
        trading_days = [r[0] for r in con.execute(
            "SELECT DISTINCT date FROM daily_prices WHERE date BETWEEN ? AND ? ORDER BY date",
            [last_day - timedelta(days=120), last_day]).fetchall()] if last_day else []
        market_info = kell_plan.market(market_history(last_day), last_day) if market_history and last_day else None
        if market_history and market_info is None:
            key["taiex"] = "missing"              # 寫進 _meta 後跟下一輪的 key 不同，會自動重試
        revenue = _latest_revenue(con, price_day)
        if scan_day and price_day == scan_day.isoformat() and events is not None:
            calendar = [r[0] for r in con.execute(
                "SELECT DISTINCT date FROM daily_prices WHERE date BETWEEN ? AND ? ORDER BY date",
                [date(scan_day.year-1, 1, 1), scan_day]).fetchall()]
            refs = defaultdict(dict)
            for event in events.itertuples(index=False):
                refs[event.stock_id][event.date.date()] = _event_prices(event)
            market = market_change(index, scan_day)
            context = calendar, refs, market
            snapshot = dict(version=SCAN_VERSION, date=price_day, market=market, rows=[], ready=[],
                            market_item=kell_plan.market_item(market_info))
        ohlcv = _ohlcv_by_stock(con, price_day, events, uni.stock_id.dropna().unique().tolist(), context, trading_days)
        markers = _markers_by_stock(events, price_day)
    finally:
        con.close()

    add_plan_context({sid: row["kell"] for sid, row in ohlcv.items() if row.get("kell")},
                     {str(r.stock_id): r.meta_sector for r in uni.itertuples(index=False) if isinstance(r.meta_sector, str)},
                     market_info, revenue, trading_days)
    empty = pd.DataFrame()
    out_dir.mkdir(parents=True, exist_ok=True)
    written, by_sector = set(), {}
    for r in uni.itertuples(index=False):
        sid = str(r.stock_id)
        if not _SAFE_ID.match(sid):
            continue
        sector = r.meta_sector if isinstance(r.meta_sector, str) else ""
        payload = build_stock(sid, r.stock_name, r.exchange, sector,
                              *(tables[t].get(sid, empty) for t in ("px", "inst", "margin", "fh", "sh", "insider")),
                              inst_days=days.get(r.exchange, days[None]))
        if sid in secondary:
            payload["secondary"] = secondary[sid]
        payload["v"] = SCHEMA_VERSION
        payload["holder_day"] = (key.get("shareholder") or "")[:10] or None
        payload.update(ohlcv.get(sid, {"ohlcv": [], "wk": [], "mo": [], "wk_warm": [], "mo_warm": []}))
        if snapshot and payload.get("kell"):
            add_stock(snapshot, payload, payload["kell"].pop("scan"))
        payload["events"] = markers.get(sid, [])
        if events is None:
            payload["adj_missing"] = True
        branch = branch_for(tables["px"].get(sid, empty), tables["branch"].get(sid, empty))
        if branch:
            payload["branch"] = branch
        _write(out_dir / f"{sid}.json", payload)
        written.add(f"{sid}.json")
        if sector:
            by_sector.setdefault(sector, []).append(payload)
    sectors = {s: sector_rows(ps) for s, ps in sorted(by_sector.items())}
    for members in sectors.values():
        for row in members:
            if row["stock_id"] in secondary:
                row["secondary"] = secondary[row["stock_id"]]
    _write(out_dir / SECTORS_NAME, sectors)
    for f in out_dir.glob("*.json"):                # 已經不在股票池的股票（興櫃的 json 同資料夾，不是這裡管的，2026-12-18）
        if not f.name.startswith("_") and f.name not in written and not _is_emerging_json(f):
            f.unlink()
    if snapshot:
        _write(out_dir / "_kell.json", snapshot)
    _write(out_dir / META_NAME, {"v": SCHEMA_VERSION, "key": key, "count": len(written),
                                 "generated_at": datetime.now().isoformat(timespec="seconds")})
    return True

def read_scan(day, intraday):
    path = OUT_DIR / "_kell.json"
    if path.exists():
        snapshot = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(snapshot, dict) or snapshot.get("version") != SCAN_VERSION:
            return None
        if snapshot["date"] == day.isoformat() or (intraday and snapshot["date"] < day.isoformat()):
            return snapshot
    return None
