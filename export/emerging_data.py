"""興櫃個股 json（docs/stocks/<代號>.json, market: emerging）與搜尋清單 docs/stocks/_emerging.json。

spec docs/superpowers/specs/2026-12-18-emerging-stocks.md §3。興櫃沒有開盤、收盤價：一律用成交均價；
沒有法人、融資、董監、分點；沒有還原資料（原始均價）。跟上市櫃同一個資料夾，但只動興櫃的檔。
"""
import json
from datetime import date, timedelta
from pathlib import Path

import duckdb

from export.stock_chips_data import _split_periods, _warmup_start, _write
from processors.emerging_periods import period_bars
from processors.stock_chips import holder_change, holder_weeks, HOLDER_HISTORY
from storage import emerging as store

DB_PATH = "data/screener.db"
OUT_DIR = Path("docs/stocks")
INDEX_NAME = "_emerging.json"
META_NAME = "_emerging_meta.json"
SCHEMA_VERSION = 1
SHAREHOLDER_LOOKBACK_DAYS = 7 * (HOLDER_HISTORY + 2)


def _year_before(day: date) -> date:
    return date(day.year - 1, day.month, min(day.day, 28 if day.month == 2 else day.day))


def _pct(a, b):
    return None if a is None or not b else round((a / b - 1) * 100, 2)


def build(sid: str, name: str, rows: list[tuple], holders, cutoff: date, month1: date) -> dict:
    """rows：[(日期, 高, 低, 均價, 量, 金額)] 遞增（從暖機起點開始）。"""
    wk, mo = period_bars(rows)
    mo = [bar for bar in mo if bar[0] >= month1.isoformat()]          # 查詢起點那個月不完整
    wk, wk_warm = _split_periods(wk, cutoff, lambda d: d - timedelta(days=d.weekday()), value_index=3)
    mo, mo_warm = _split_periods(mo, cutoff, lambda d: d.replace(day=1), value_index=3)
    shown = [r for r in rows if r[0] >= cutoff]
    weeks = holder_weeks(holders)[-HOLDER_HISTORY:] if holders is not None else []
    last, prev = (rows[-1][3] if rows else None), (rows[-2][3] if len(rows) > 1 else None)
    return {
        "v": SCHEMA_VERSION, "market": "emerging", "stock_id": sid, "name": name, "exchange": "ESB", "sector": "",
        "close": last, "change_pct": _pct(last, prev),
        "asof": {"price": rows[-1][0].isoformat() if rows else None, "holder": weeks[-1]["date"] if weeks else None},
        "avg": [[d.isoformat(), high, low, avg, volume] for d, high, low, avg, volume, _ in shown],
        "wk": wk, "mo": mo, "wk_warm": wk_warm, "mo_warm": mo_warm,
        "holder": {"weeks": weeks}, "summary": {"wk": weeks[-1]["chg"] if weeks else None, "w4": holder_change(weeks, 4)},
        "signals": [],
    }


def _old_key(path: Path):
    try:
        meta = json.loads(path.read_text(encoding="utf-8"))
        return meta.get("key") if meta.get("v") == SCHEMA_VERSION else None
    except (OSError, ValueError, AttributeError):
        return None


def _is_emerging_file(path: Path) -> bool:
    try:
        return json.loads(path.read_text(encoding="utf-8")).get("market") == "emerging"
    except (OSError, ValueError, AttributeError):
        return False


def publish(db_path=None, universe_path=None, out_dir=None, force: bool = False) -> bool:
    """回傳這次有沒有寫檔（資料日期沒變就 False）。"""
    out_dir = Path(out_dir or OUT_DIR)
    names = store.read_universe(Path(universe_path or store.UNIVERSE_PATH))
    con = duckdb.connect(str(db_path or DB_PATH), read_only=True)
    try:
        key = {**store.data_key(con), "names": len(names)}
        if not force and _old_key(out_dir / META_NAME) == key:
            return False
        last = date.fromisoformat(key["price"].split(":")[0]) if key["price"] else None
        query_from, month1 = _warmup_start(last) if last else (date.max, date.max)
        prices = store.load(con, query_from) if last else {}
        holders = store.load_shareholder(con, date.today() - timedelta(days=SHAREHOLDER_LOOKBACK_DAYS))
    finally:
        con.close()
    out_dir.mkdir(parents=True, exist_ok=True)
    cutoff = _year_before(last) if last else None
    written = set()
    for sid, name in names:
        existing = out_dir / f"{sid}.json"
        if existing.exists() and not _is_emerging_file(existing):
            continue                            # 轉上市櫃那幾天兩邊都有：上市櫃的 json 為準
        if sid in prices:
            _write(out_dir / f"{sid}.json", build(sid, name, prices[sid], holders.get(sid), cutoff, month1))
            written.add(f"{sid}.json")
    for f in out_dir.glob("*.json"):            # 已經不在興櫃名單（轉上市櫃、下櫃）的舊興櫃 json
        if not f.name.startswith("_") and f.name not in written and _is_emerging_file(f):
            f.unlink()
    _write(out_dir / INDEX_NAME, [{"stock_id": sid, "name": name} for sid, name in names])
    _write(out_dir / META_NAME, {"v": SCHEMA_VERSION, "key": key, "count": len(written)})
    return True


def watchlist_rows(con, names: list[tuple[str, str]]) -> dict:
    """自選股卡片用：均價、對前一日均價漲跌、近 5／7／10／14 日（交易日）漲跌。"""
    since = date.today() - timedelta(days=60)
    prices = store.load(con, since)
    out = {}
    for sid, name in names:
        rows = prices.get(sid)
        if not rows:
            continue
        avgs = [r[3] for r in rows]
        row = {"stock_id": sid, "stock_name": name, "meta_sector": "興櫃", "market": "emerging",
               "close": avgs[-1], "change_pct": _pct(avgs[-1], avgs[-2] if len(avgs) > 1 else None),
               "date": rows[-1][0].isoformat(), "data_status": "ok"}
        for n in (5, 7, 10, 14):
            row[f"roll{n}"] = _pct(avgs[-1], avgs[-1 - n]) if len(avgs) > n else None
        out[sid] = row
    return out
