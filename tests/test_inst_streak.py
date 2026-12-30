"""連買天數：單日不到 1 張當 0，三處同一個算法（2026-12-30 Cody）。"""
import inspect

import pytest

from processors import stock_chips
from screener import database, institutional
from streak_utils import inst_streak


@pytest.mark.parametrize("shares, days", [
    ([2000, 15, 3000, 4000], 2),          # 研揚 6579：12/10 只買超 15 股，斷在那天
    ([5000, 999, 1000], 1),               # 999 股不算、剛好 1 張算
    ([5000, 700, 5000], 1),               # 不可四捨五入成 1 張
    ([1000, -2000, -999, -3000], -1),     # 連賣同樣要滿 1 張
    ([3000, 500], 0), ([3000, float("nan")], 0), ([3000, None, 2000], 1), ([], 0),
])
def test_days_under_one_lot_break_the_streak(shares, days):
    assert inst_streak(shares) == days


def test_ranking_drawer_and_stock_page_share_one_rule():
    for fn in (institutional.scan_institutional, database.get_chips_trend, stock_chips._inst_block):
        assert "inst_streak(" in inspect.getsource(fn), fn.__name__
