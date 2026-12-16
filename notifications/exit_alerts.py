"""本輪有新分點的強勢股，收盤摘要送達後才記錄波段。"""
import csv
from pathlib import Path

import duckdb
import pandas as pd

from export.stock_chips_data import branch_for
from processors.branch_exit import BACKTEST, exit_triggers
from storage import branch_ranges, tg_watchlist
from storage.atomic_csv import write_rows

SENT_PATH = Path("data/exit_alerts_sent.csv")
_FIELDS = ("stock_id", "low_date", "high_date", "kind")


def _sent():
    try:
        with SENT_PATH.open(encoding="utf-8-sig", newline="") as f:
            return {tuple(row[k] for k in _FIELDS) for row in csv.DictReader(f)}
    except FileNotFoundError:
        return set()


def mark_sent(alerts):
    if alerts:
        write_rows(SENT_PATH, _FIELDS, sorted(_sent() | {tuple(a["key"]) for a in alerts}))


def _text(stock, kind, brokers):
    bottom = kind == "bottom"
    row = BACKTEST["rows"][0 if bottom else 2]
    who = "底部收籌碼分點" if bottom else "上漲段推升分點"
    comparison = "比沒離場" if bottom else "比續抱"
    diff = row["diff"]
    return (f"{stock}：{who} {len(brokers)} 家離場（{'、'.join(brokers)}）。"
            f"回測：{who}離場，之後 {BACKTEST['days']} 日{comparison}{'少' if diff < 0 else '多'}"
            f" {abs(diff):.2f}%（{row['grade']}）。")


def pending(branches, names):
    sent = _sent()
    out = []
    for sid, branch in sorted(branches.items()):
        for trigger in exit_triggers(branch):
            kind = trigger["kind"]
            key = [sid, branch["low"]["date"], branch["high"]["date"], kind]
            if tuple(key) not in sent:
                stock = f"{sid} {names.get(sid, '')}".strip()
                out.append({"key": key, "text": _text(stock, kind, trigger["brokers"])})
    return out


def collect(db_path, fresh_after, trade_date, universe):
    """收盤當輪已寫入 after 區間，且三段皆能對上本日最新波段才判斷。"""
    with duckdb.connect(str(db_path), read_only=True) as con:
        ids = set(tg_watchlist.load(tg_watchlist.PATH))
        if con.execute("SELECT 1 FROM information_schema.tables WHERE table_name='recommendations'").fetchone():
            ids.update(s for s, in con.execute(
                "SELECT DISTINCT stock_id FROM recommendations WHERE exit_reason='持有中'").fetchall())
        ids.intersection_update(fresh_after)
        if not ids:
            return []
        px = con.execute("SELECT stock_id, date, high, low, close, volume FROM daily_prices "
                         "WHERE stock_id IN (SELECT unnest(?)) AND date BETWEEN ?::DATE - INTERVAL 260 DAY AND ?",
                         [sorted(ids), trade_date, trade_date]).df()
        ranges = branch_ranges.load(con, ids)
    px["date"] = pd.to_datetime(px.date).dt.date
    for c in ("start_date", "end_date"):
        ranges[c] = pd.to_datetime(ranges[c]).dt.date
    branches = {}
    for sid, group in px.groupby("stock_id"):
        branch = branch_for(group, ranges[ranges.stock_id == sid])
        if branch and branch["asof"] == str(trade_date):
            branches[sid] = branch
    names = dict(zip(universe.stock_id, universe.stock_name)) if universe is not None else {}
    return pending(branches, names)
