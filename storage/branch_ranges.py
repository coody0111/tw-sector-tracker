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


def fetched_at(con, stock_id: str, start: date, end: date):
    """這個區間上次抓的時間；沒抓過回 None。"""
    row = con.execute("SELECT max(fetched_at) FROM branch_ranges WHERE stock_id=? AND start_date=? AND end_date=?",
                      [stock_id, start, end]).fetchone()
    return row[0] if row else None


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
