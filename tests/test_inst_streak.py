"""連買天數：單日不到 1 張當 0，三處同一個算法（2026-12-30 Cody）。"""
import inspect

import duckdb
import pandas as pd
import pytest

from processors import stock_chips
from screener import database, institutional, patterns
from streak_utils import inst_days, inst_streak, on_days


@pytest.mark.parametrize("shares, days", [
    ([2000, 15, 3000, 4000], 2),          # 研揚 6579：12/10 只買超 15 股，斷在那天
    ([5000, 999, 1000], 1),               # 999 股不算、剛好 1 張算
    ([5000, 700, 5000], 1),               # 不可四捨五入成 1 張
    ([1000, -2000, -999, -3000], -1),     # 連賣同樣要滿 1 張
    ([3000, 500], 0), ([3000, float("nan")], 0), ([3000, None, 2000], 1), ([3000, pd.NA, 2000], 1), ([3000, pd.NA], 0), ([], 0),
])
def test_days_under_one_lot_break_the_streak(shares, days):
    assert inst_streak(shares) == days


def test_pattern_page_looks_back_as_far_as_the_stock_page():
    from export.stock_chips_data import PRICE_LOOKBACK_DAYS
    assert patterns._INST_LOOKBACK_DAYS == PRICE_LOOKBACK_DAYS


def test_ranking_drawer_and_stock_page_share_one_rule():
    for fn in (institutional.scan_institutional, database.get_chips_trend, stock_chips._inst_block, patterns._load_chips_context):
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


def test_day_without_institutional_trades_breaks_the_streak():
    """6722：12/30、12/21 有買超，中間幾天沒有法人列 → 連買 1 日，不是 2 日（2026-12-30 Cody）。"""
    assert inst_streak(on_days([21, 30], [6000, 1000], [18, 21, 22, 30])) == 1
    assert inst_streak(on_days([28, 29], [6000, 1000], [28, 29, 30])) == 0      # 交易所已公布 30 日，這檔當天沒有
    assert inst_streak(on_days([29, 30], [6000, 1000], [28, 29, 30])) == 2      # 開始有資料之前不補 0
    assert on_days([], [], [1, 2]) == []


def test_exchange_that_has_not_published_yet_is_not_a_zero_day():
    """上市已公布 30 日、上櫃還停在 29 日：上櫃與查不到交易所的股票不可以整批歸零。"""
    days = inst_days([29, 30, 29, 29, 30], ["1", "1", "2", "9", "9"], {"1": "TWSE", "2": "TPEx", "9": float("nan")})
    assert days == {"TWSE": [29, 30], "TPEx": [29], None: [29]}
    assert inst_streak(on_days([29], [5000], days["TPEx"])) == 1 and inst_streak(on_days([29], [5000], days[None])) == 1
    assert inst_streak(on_days([29], [5000], days["TWSE"])) == 0
    assert inst_days([], [], {}) == {None: []}


def test_one_mislabelled_stock_does_not_publish_for_its_exchange():
    """9 是上市、股票池還標上櫃；上櫃 30 日還沒公布，不可因為它一檔有資料就讓整個上櫃歸零（2026-12-30 Cody：過半才算）。"""
    ex = dict.fromkeys("1239", "TPEx")
    rows = [(d, s) for s in "123" for d in (28, 29)] + [(d, "9") for d in (28, 29, 30)]
    days = inst_days(*zip(*rows), ex)
    assert days["TPEx"] == [28, 29] == days[None]
    assert inst_streak(on_days([28, 29], [5000, 5000], days["TPEx"])) == 2
    half, more = rows + [(30, "1")], rows + [(30, "1"), (30, "2")]
    assert inst_days(*zip(*half), ex)["TPEx"] == [28, 29]             # 剛好一半不算
    assert inst_days(*zip(*more), ex)["TPEx"] == [28, 29, 30]


def test_ranking_uses_exchange_days(tmp_path, monkeypatch):
    path = str(tmp_path / "t.db")
    con = duckdb.connect(path)
    con.execute("CREATE TABLE institutional (stock_id VARCHAR, date DATE, foreign_net BIGINT, trust_net BIGINT, dealer_net BIGINT, total_net BIGINT)")
    con.execute("CREATE TABLE daily_prices (stock_id VARCHAR, date DATE, close DOUBLE, change_pct DOUBLE, volume BIGINT)")
    rows = [(s, d) for s in ("1111", "4444") for d in (28, 29, 30)] + [("2222", d) for d in (28, 30)] + [("3333", d) for d in (28, 29)]
    for sid, day in rows:                       # 2222 缺 29 日；3333 是上櫃，30 日還沒公布
        con.execute("INSERT INTO institutional VALUES (?, ?, 5000, 5000, 0, 10000)", [sid, f"2026-12-{day}"])
    con.close()
    monkeypatch.setattr(institutional, "_load_exchange_map", lambda: {"1111": "TWSE", "4444": "TWSE", "2222": "TWSE", "3333": "TPEx"})
    got = {r["stock_id"]: (r["foreign_streak"], r["both_streak"], r["cum_foreign"])
           for r in institutional.scan_institutional("2026-12-30", db_path=path)}
    assert got == {"1111": (3, 3, 15000), "4444": (3, 3, 15000), "2222": (1, 1, 10000), "3333": (2, 2, 10000)}
