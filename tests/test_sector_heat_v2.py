import numpy as np
import pandas as pd
import pytest

from recommend.sector_heat import _prepare
from recommend.sector_heat_v2 import ignition_flags, liquid_members, mainstream_scores


DAYS = list(pd.bdate_range("2026-08-03", periods=65))


def _member(sector, index, rates, turnover=120e6, net=0):
    return pd.DataFrame({
        "stock_id": f"{sector}-{index}", "date": DAYS, "meta_sector": sector, "close": 100.0,
        "aclose": 100.0 * np.cumprod(1 + np.asarray(rates)), "volume": np.asarray(turnover) / 100_000,
        "foreign_net": net, "trust_net": 0, "total_shares": 10_000_000,
        "fpct5": 0.0, "big1w": 0.0, "limit_up": False, "liq": True,
    })


def _panel(*members):
    return _prepare(pd.concat(members, ignore_index=True))


def test_median_not_pulled_by_one_outlier():
    returns = [.83, -.05, -.06, -.07, -.08]
    panel = _panel(*[_member("LED", index, [0] * 44 + [(1 + ret) ** (1 / 21) - 1] * 21, net=20_000)
                     for index, ret in enumerate(returns)])
    row = mainstream_scores(panel, DAYS, 64, 1e8).iloc[0]
    assert row.med21 == pytest.approx(-.06, abs=.005)
    assert row.up_ratio21 == pytest.approx(.2)
    assert row.inst_ratio == pytest.approx(1)
    assert row.score == 100


def test_liquidity_threshold_changes_membership():
    panel = _panel(*[_member("LED", index, [0] * 65, turnover=1e8 if index < 5 else [3e7] * 64 + [1e10])
                     for index in range(8)])
    assert len(liquid_members(panel, DAYS[-1], 1e8)) == 5
    assert len(liquid_members(panel, DAYS[-1], 3e7)) == 8
    row = mainstream_scores(panel, DAYS, 64, 1e8).iloc[0]
    assert (row.n, row.n_all) == (5, 8)


def test_sector_below_min_members_absent():
    panel = _panel(*[_member("LED", index, [0] * 65) for index in range(4)])
    assert mainstream_scores(panel, DAYS, 64, 1e8).empty
    assert ignition_flags(panel, DAYS, 64, 1e8).empty


def test_member_missing_start_of_21_day_window_is_not_used():
    full = [_member("LED", index, [.002] * 65) for index in range(5)]
    newcomer = _member("LED", 9, [.02] * 65).iloc[-21:]
    panel = _panel(*full, newcomer)
    assert len(liquid_members(panel, DAYS[-1], 1e8)) == 6
    row = mainstream_scores(panel, DAYS, 64, 1e8).iloc[0]
    assert (row.n, row.n_all, row.up_ratio21) == (5, 6, 1)
    assert mainstream_scores(_panel(*full[:4], newcomer), DAYS, 64, 1e8).empty


def test_missing_share_count_does_not_inflate_institutional_ratio():
    members = [_member("LED", index, [.002] * 65, net=50_000) for index in range(5)]
    members[0]["total_shares"] = np.nan
    row = mainstream_scores(_panel(*members), DAYS, 64, 1e8).iloc[0]
    assert pd.isna(row.inst_ratio) and pd.isna(row.score)


def _ignition_panel(stable_count=12, include_controls=True):
    stable = [_member(f"基準{index}", member, [(index + 1) * .0006] * 65)
              for index in range(stable_count) for member in range(5)]
    contenders = [("轉強", 6, -.006, True)]
    if include_controls:
        contenders.extend([("廣度不足", 3, -.008, True), ("量不足", 6, -.01, False), ("排名不足", 6, .035, True)])
    candidates = [_member(name, index, [prev] * 60 + [.04 if index < advancing else -.001] * 5,
                          turnover=[120e6] * 60 + [180e6 if boost else 120e6] * 5)
                  for name, advancing, prev, boost in contenders for index in range(6)]
    return _panel(*stable, *candidates)


def test_ignition_requires_all_three():
    result = ignition_flags(_ignition_panel(), DAYS, 64, 1e8).set_index("sector")
    rank_change = result.rank5_prev - result.rank5_now
    assert bool(result.loc["轉強", "flag"])
    assert rank_change["廣度不足"] >= 10 and result.loc["廣度不足", "vol_ratio"] == pytest.approx(.5)
    assert result.loc["廣度不足", "up_ratio5"] == pytest.approx(.5) and not result.loc["廣度不足", "flag"]
    assert rank_change["量不足"] >= 10 and result.loc["量不足", "up_ratio5"] == 1
    assert result.loc["量不足", "vol_ratio"] == 0 and not result.loc["量不足", "flag"]
    assert rank_change["排名不足"] < 10 and result.loc["排名不足", "up_ratio5"] == 1
    assert result.loc["排名不足", "vol_ratio"] == pytest.approx(.5) and not result.loc["排名不足", "flag"]

    edge = _ignition_panel(7, include_controls=False)
    normal = ignition_flags(edge, DAYS, 64, 1e8).set_index("sector").loc["轉強"]
    relaxed = ignition_flags(edge, DAYS, 64, 1e8, rank_jump=5).set_index("sector").loc["轉強"]
    assert normal.rank5_prev - normal.rank5_now == 7
    assert not normal.flag and bool(relaxed.flag)


def test_v2_uses_only_data_up_to_day():
    full = _ignition_panel()
    truncated = full[full.date <= DAYS[60]].copy()
    full.loc[full.date > DAYS[60], ["_dr", "volume", "_net5", "close"]] = 1e15
    for calculate in (mainstream_scores, ignition_flags):
        pd.testing.assert_frame_equal(calculate(full, DAYS, 60, 1e8),
                                      calculate(truncated, DAYS[:61], 60, 1e8))
