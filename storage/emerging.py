"""興櫃行情存檔（emerging_prices 表＋data/emerging_universe.csv）。

跟上市櫃的 daily_prices／stock_universe.csv 分開：上市櫃的計算只讀那兩個，興櫃不會混進去
（tests/test_data_source_boundary.py 擋）。spec docs/superpowers/specs/2026-12-18-emerging-stocks.md。
"""
import csv
import logging
from datetime import date
from pathlib import Path

from storage.atomic_csv import write_rows

logger = logging.getLogger(__name__)

UNIVERSE_PATH = Path("data/emerging_universe.csv")
COLUMNS = ("stock_id", "date", "high", "low", "avg", "volume", "amount")


def ensure_table(con) -> None:
    con.execute("""
        CREATE TABLE IF NOT EXISTS emerging_prices (
            stock_id VARCHAR, date DATE, high DOUBLE, low DOUBLE, avg DOUBLE,
            volume BIGINT, amount BIGINT, PRIMARY KEY (stock_id, date))""")
    # 興櫃集保另存一張（不寫進 shareholder）：上市櫃讀 shareholder 的排行、週報才不會混到興櫃
    con.execute("""
        CREATE TABLE IF NOT EXISTS emerging_shareholder (
            stock_id VARCHAR, date DATE, lv12_15_pct DOUBLE, lv15_pct DOUBLE, lv12_15_cnt INTEGER,
            total_shares BIGINT, total_cnt INTEGER, PRIMARY KEY (stock_id, date))""")


def upsert(con, rows: list[dict]) -> int:
    if not rows:
        return 0
    ensure_table(con)
    con.executemany("INSERT OR REPLACE INTO emerging_prices VALUES (?, ?, ?, ?, ?, ?, ?)",
                    [[r[c] for c in COLUMNS] for r in rows])
    return len(rows)


def _has(con, table: str) -> bool:
    """讀的函式不建表（唯讀連線不能 CREATE）：表還不存在就當沒資料。"""
    return bool(con.execute("SELECT count(*) FROM information_schema.tables WHERE table_name = ?", [table]).fetchone()[0])


_SH_COLUMNS = ("stock_id", "date", "lv12_15_pct", "lv15_pct", "lv12_15_cnt", "total_shares", "total_cnt")


def save_shareholder(con, rows: list[dict]) -> int:
    """scrapers.shareholder.fetch_shareholder_weekly 的結果（date 'YYYY-MM-DD'）。"""
    if not rows:
        return 0
    ensure_table(con)
    con.executemany("INSERT OR REPLACE INTO emerging_shareholder VALUES (?, ?, ?, ?, ?, ?, ?)",
                    [[r.get(c) for c in _SH_COLUMNS] for r in rows])
    return len(rows)


def shareholder_dates(con) -> set[str]:
    """已有的集保週（'YYYYMMDD'，跟 TDCC 可查日期同格式）。"""
    if not _has(con, "emerging_shareholder"):
        return set()
    return {d.strftime("%Y%m%d") for (d,) in con.execute("SELECT DISTINCT date FROM emerging_shareholder").fetchall()}


def ids_with_data_before(con, day: date) -> set[str]:
    """在 day 之前就有行情的代號（回補做完的股票；每日抓取只會寫最近的日子）。"""
    if not _has(con, "emerging_prices"):
        return set()
    return {s for (s,) in con.execute("SELECT DISTINCT stock_id FROM emerging_prices WHERE date < ?", [day]).fetchall()}


def shareholder_stock_ids(con, day: str) -> set[str]:
    """某一週（'YYYYMMDD'）已經有集保的興櫃代號。"""
    if not _has(con, "emerging_shareholder"):
        return set()
    d = f"{day[:4]}-{day[4:6]}-{day[6:]}"
    return {s for (s,) in con.execute("SELECT stock_id FROM emerging_shareholder WHERE date = ?::DATE", [d]).fetchall()}


def load_shareholder(con, since: date) -> dict:
    """代號 → DataFrame(date, lv12_15_pct, lv15_pct, lv12_15_cnt)，給 processors.stock_chips.holder_weeks。"""
    if not _has(con, "emerging_shareholder"):
        return {}
    df = con.execute("SELECT stock_id, date, lv12_15_pct, lv15_pct, lv12_15_cnt FROM emerging_shareholder "
                     "WHERE date >= ? ORDER BY stock_id, date", [since]).df()
    return {sid: g.drop(columns="stock_id").reset_index(drop=True) for sid, g in df.groupby("stock_id")}


def data_key(con) -> dict:
    """這批資料的日期＋筆數：沒變就不重產 json。"""
    out = {"price": None, "holder": None}
    for key, table in (("price", "emerging_prices"), ("holder", "emerging_shareholder")):
        if not _has(con, table):
            continue
        # 總筆數也算進去：回補只補舊日期時最新一天沒變，也要重產（12-18 Debugger 🟡1）
        day, n, total = con.execute(f"SELECT max(date), count(*) FILTER (WHERE date = (SELECT max(date) FROM {table})), "
                                    f"count(*) FROM {table}").fetchone()
        out[key] = f"{day}:{n}:{total}" if day else None
    return out


def write_universe(names: list[tuple[str, str]], path: Path | None = None) -> None:
    # 預設路徑在呼叫時才讀（測試 patch UNIVERSE_PATH 才有效；12-18 一支測試因此寫進真的 data/）
    write_rows(Path(path or UNIVERSE_PATH), ["stock_id", "stock_name"], names)


def read_universe(path: Path | None = None) -> list[tuple[str, str]]:
    try:
        with open(path or UNIVERSE_PATH, encoding="utf-8-sig", newline="") as f:
            return [(r["stock_id"], r["stock_name"]) for r in csv.DictReader(f) if r.get("stock_id")]
    except FileNotFoundError:
        return []


def update_daily(con, expected_day: date, fetch=None, universe_path: Path | None = None) -> int | None:
    """收盤那輪：抓每日全體。資料日期不是預期交易日 → 不寫、回 None，下一輪再抓（鐵律 7）。"""
    if fetch is None:
        from scrapers.tpex_emerging import fetch_latest as fetch
    day, names, rows = fetch()
    if day != expected_day:
        logger.info("興櫃每日資料是 %s（預期 %s），這輪不寫、等下一輪", day, expected_day)
        return None
    write_universe(names, universe_path)
    return upsert(con, rows)


def load(con, since: date) -> dict[str, list[tuple]]:
    """代號 → [(日期, 高, 低, 均價, 量, 金額)]，日期遞增。"""
    if not _has(con, "emerging_prices"):
        return {}
    out: dict[str, list[tuple]] = {}
    for sid, *rest in con.execute(
            "SELECT stock_id, date, high, low, avg, volume, amount FROM emerging_prices "
            "WHERE date >= ? ORDER BY stock_id, date", [since]).fetchall():
        out.setdefault(sid, []).append(tuple(rest))
    return out
