"""連買天數：單日不到 1 張當 0，三處同一個算法（2026-12-30 Cody）。"""
import inspect

import duckdb
import pandas as pd
import pytest

from processors import stock_chips
from screener import database, institutional
from streak_utils import inst_streak


@pytest.mark.parametrize("shares, days", [
    ([2000, 15, 3000, 4000], 2),          # 研揚 6579：12/10 只買超 15 股，斷在那天
    ([5000, 999, 1000], 1),               # 999 股不算、剛好 1 張算
    ([5000, 700, 5000], 1),               # 不可四捨五入成 1 張
    ([1000, -2000, -999, -3000], -1),     # 連賣同樣要滿 1 張
    ([3000, 500], 0), ([3000, float("nan")], 0), ([3000, None, 2000], 1), ([3000, pd.NA, 2000], 1), ([3000, pd.NA], 0), ([], 0),
])
def test_days_under_one_lot_break_the_streak(shares, days):
    assert inst_streak(shares) == days


def test_ranking_drawer_and_stock_page_share_one_rule():
    for fn in (institutional.scan_institutional, database.get_chips_trend, stock_chips._inst_block):
        assert "inst_streak(" in inspect.getsource(fn), fn.__name__


def test_null_in_database_does_not_stop_the_run(tmp_path):
    """法人欄有 NULL：當天當 0、其他天照算，整輪不可中斷（2026-12-30 Debugger 🟡）。"""
    path = str(tmp_path / "t.db")
    con = duckdb.connect(path)
    con.execute("CREATE TABLE institutional (stock_id VARCHAR, date DATE, foreign_net BIGINT, trust_net BIGINT, dealer_net BIGINT, total_net BIGINT)")
    con.execute("CREATE TABLE daily_prices (stock_id VARCHAR, date DATE, close DOUBLE, change_pct DOUBLE, volume BIGINT)")
    for day, foreign, trust in ((25, 2000, None), (26, None, 3000), (27, 3000, 3000), (28, 4000, None)):
        con.execute("INSERT INTO institutional VALUES ('1111', ?, ?, ?, NULL, NULL)", [f"2026-12-{day}", foreign, trust])
    con.execute("INSERT INTO institutional VALUES ('2222', '2026-12-28', NULL, NULL, NULL, NULL)")
    frame = con.execute("SELECT * FROM institutional WHERE stock_id = '1111' ORDER BY date").df()
    con.close()

    block = stock_chips._inst_block(frame, frame["date"].max())
    assert (block["foreign_streak"], block["trust_streak"]) == (2, 0)
    rows = {r["stock_id"]: r for r in institutional.scan_institutional("2026-12-28", db_path=path)}
    a, b = rows["1111"], rows["2222"]
    assert (a["foreign_streak"], a["trust_streak"], a["both_streak"], a["cum_foreign"], a["trust_net"]) == (2, 0, 0, 9000, None)
    assert (b["foreign_net"], b["foreign_streak"], b["cum_foreign"]) == (None, 0, 0)
