"""剛轉強隔日開盤重算：t+1 開盤進場、一字鎖漲停不買、族群籃子減全族群平均。"""
import numpy as np
import pandas as pd
import pytest

from research.chips_backtests import grade_turn_open as g


def _features(rows):
    return pd.DataFrame(rows, columns=["stock_id", "date", "meta_sector", "aopen", "aclose", "one_word", "limit_up"])


def test_next_open_entry_excludes_locked_limit_up_and_uses_t_plus_h_close():
    days = list(pd.bdate_range("2026-01-05", periods=12))
    rows = []
    for i, d in enumerate(days):
        rows.append(["A1", d, "甲", 10.0, 10.0, False, False])
        # A2：t+1（第 1 天）一字鎖漲停 → 不進籃子；之後大漲也不算
        rows.append(["A2", d, "甲", 11.0 if i == 1 else 20.0, {0: 10.0, 1: 11.0}.get(i, 20.0), i == 1, i == 1])
        rows.append(["B1", d, "乙", 10.0, 10.0 + (1.0 if i >= 2 else 0.0), False, False])
    out = g.sector_returns(_features(rows), days)
    t = days[0]
    ex = out["open_next", 5]
    # 甲：只有 A1，10→10 = 0；乙：t+1 開盤 10 → t+5 收盤 11 = +10%；平均 5% → 甲 −5%、乙 +5%
    assert ex.at[t, "甲"] == pytest.approx(-0.05) and ex.at[t, "乙"] == pytest.approx(0.05)
    # t 收盤進場對照：A2（t 收盤 10 → t+5 收盤 20）會被算進去，跟隔日開盤不同
    assert out["close_t", 5].at[t, "甲"] != pytest.approx(ex.at[t, "甲"])


def test_summarize_missing_sector_is_nan_not_zero():
    days = list(pd.bdate_range("2026-01-05", periods=3))
    table = pd.DataFrame({"甲": [0.01, np.nan, 0.02]}, index=days)
    ev = pd.DataFrame({"date": [days[0], days[1], days[2]], "sector": ["甲", "甲", "丙"]})
    res = g.summarize(ev, table)
    assert res["n"] == 1
