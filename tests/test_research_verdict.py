"""research/verdict.py：回測結論分級（鐵律 8，2026-12-13）。"""

from datetime import date

import numpy as np
import pandas as pd
import pytest

from research import verdict as vd


def _monthly(n_months: int, per_month: int, mean: float, sd: float, seed: int = 0, start: str = "2020-01-01"):
    """每個月 per_month 筆，月份各自獨立。"""
    rng = np.random.default_rng(seed)
    months = pd.date_range(start, periods=n_months, freq="MS")
    dates = np.repeat(months, per_month)
    return rng.normal(mean, sd, len(dates)), dates


# ---------- label_for：四種等級＋邊界 ----------

def test_label_too_few_below_30():
    assert vd.label_for(29, 5.0, 0.01, 0.02) == "樣本太少"


def test_label_n_exactly_30_is_not_too_few():
    assert vd.label_for(30, 5.0, 0.01, 0.02) == "方向一致、沒證實"   # n<100 不能可信


def test_label_halves_differ_is_no_evidence():
    assert vd.label_for(500, 4.0, -0.01, 0.02) == "沒有證據"


def test_label_zero_or_missing_half_is_no_evidence():
    assert vd.label_for(500, 4.0, 0.0, 0.02) == "沒有證據"
    assert vd.label_for(500, 4.0, float("nan"), 0.02) == "沒有證據"


def test_label_credible_boundary_t_exactly_2_and_n_exactly_100():
    assert vd.label_for(100, 2.0, 0.01, 0.02) == "可信"
    assert vd.label_for(100, -2.0, -0.01, -0.02) == "可信"      # 一致偏空也算可信（可信地差）


def test_label_just_below_thresholds_is_unproven():
    assert vd.label_for(99, 3.0, 0.01, 0.02) == "方向一致、沒證實"
    assert vd.label_for(100, 1.999, 0.01, 0.02) == "方向一致、沒證實"
    assert vd.label_for(500, float("nan"), 0.01, 0.02) == "方向一致、沒證實"


# ---------- grade：四種 label 各一個實際樣本 ----------

def test_grade_too_few():
    v, d = _monthly(10, 2, 0.05, 0.01)
    assert vd.grade(v, d)["label"] == "樣本太少"


def test_grade_credible():
    v, d = _monthly(60, 5, 0.02, 0.05)
    g = vd.grade(v, d)
    assert g["n"] == 300 and g["t"] >= 2 and g["label"] == "可信"
    assert g["first_half_mean"] > 0 and g["second_half_mean"] > 0


def test_grade_no_evidence_when_halves_flip():
    v1, d1 = _monthly(30, 5, -0.02, 0.01, seed=1, start="2020-01-01")
    v2, d2 = _monthly(30, 5, 0.03, 0.01, seed=2, start="2023-01-01")
    g = vd.grade(np.r_[v1, v2], np.r_[d1, d2])
    assert g["first_half_mean"] < 0 < g["second_half_mean"] and g["label"] == "沒有證據"


def test_grade_unproven_same_sign_but_weak():
    shock = np.tile([0.05, -0.05], 20)                  # 每月大起大落，兩半各 10 正 10 負
    v = np.repeat(shock, 5) + 0.002
    d = np.repeat(pd.date_range("2020-01-01", periods=40, freq="MS"), 5)
    g = vd.grade(v, d)
    assert g["first_half_mean"] > 0 and g["second_half_mean"] > 0
    assert abs(g["t"]) < 2 and g["label"] == "方向一致、沒證實"


def test_grade_split_explicit():
    v = [0.1] * 20 + [-0.1] * 20
    d = [date(2021, 1, 1)] * 20 + [date(2024, 1, 1)] * 20
    g = vd.grade(v, d, split=date(2024, 1, 1))
    assert g["first_half_mean"] == pytest.approx(0.1) and g["second_half_mean"] == pytest.approx(-0.1)


def test_grade_default_split_is_median_date():
    d = [date(2020, m, 1) for m in range(1, 11)]
    v = [1.0] * 5 + [2.0] * 5
    g = vd.grade(v, d)
    assert g["first_half_mean"] == pytest.approx(1.0) and g["second_half_mean"] == pytest.approx(2.0)


def test_grade_hand_computed_t():
    """抽一筆手算：兩個月各兩筆 → 殘差 (−1.5, −0.5 | 0.5, 1.5) 月加總 (−2, 2)，SE = sqrt(8)/4。"""
    v = [1.0, 2.0, 3.0, 4.0]
    d = [date(2020, 1, 5), date(2020, 1, 20), date(2020, 2, 5), date(2020, 2, 20)]
    g = vd.grade(v, d)
    assert g["mean"] == pytest.approx(2.5)
    assert g["t"] == pytest.approx(2.5 / (np.sqrt(8) / 4))


# ---------- 月群集：同月重複樣本不會讓 t 膨脹 ----------

def test_same_month_duplicates_do_not_inflate_t():
    v, d = _monthly(40, 1, 0.01, 0.05, seed=7)
    t1 = vd.grade(v, d)["t"]
    t10 = vd.grade(np.repeat(v, 10), np.repeat(d, 10))["t"]
    assert t10 == pytest.approx(t1)
    naive = lambda x: x.mean() / (x.std(ddof=0) / np.sqrt(len(x)))   # noqa: E731
    assert naive(np.repeat(v, 10)) == pytest.approx(naive(v) * np.sqrt(10))   # 不群集會暴增 √10 倍


def test_single_month_t_is_nan():
    g = vd.grade([0.1, 0.2, 0.3], [date(2020, 1, d) for d in (1, 2, 3)])
    assert np.isnan(g["t"])


# ---------- 缺值 ----------

def test_nan_values_are_dropped_and_reflected_in_n():
    v, d = _monthly(40, 1, 0.01, 0.05, seed=8)
    with_nan = np.r_[v, [np.nan, np.nan, np.inf]]
    dates = np.r_[d, d[:3]]
    g, g0 = vd.grade(with_nan, dates), vd.grade(v, d)
    assert g["n"] == 40 and g["mean"] == pytest.approx(g0["mean"]) and g["t"] == pytest.approx(g0["t"])


def test_missing_dates_are_dropped():
    g = vd.grade([0.1, 0.2, 0.3], [date(2020, 1, 1), None, date(2020, 2, 1)])
    assert g["n"] == 2


def test_empty_is_too_few():
    g = vd.grade([], [])
    assert g["n"] == 0 and g["label"] == "樣本太少"


def test_length_mismatch_raises():
    with pytest.raises(ValueError):
        vd.grade([0.1, 0.2], [date(2020, 1, 1)])


# ---------- grade_table / grade_diff ----------

def test_grade_table_by_group():
    v1, d1 = _monthly(60, 5, 0.02, 0.05, seed=4)
    v2, d2 = _monthly(5, 2, 0.02, 0.05, seed=5)
    df = pd.DataFrame({"ret": np.r_[v1, v2], "date": np.r_[d1, d2], "grp": ["A"] * 300 + ["B"] * 10})
    out = vd.grade_table(df, "ret", "date", "grp")
    assert list(out.columns) == ["grp", "n", "mean", "t", "first_half_mean", "second_half_mean", "label"]
    assert out.set_index("grp")["label"].to_dict() == {"A": "可信", "B": "樣本太少"}


def test_grade_diff_detects_consistent_gap_and_uses_smaller_group():
    rng = np.random.default_rng(6)
    months = np.repeat(pd.date_range("2020-01-01", periods=60, freq="MS"), 4)
    is_a = np.tile([True, False, False, False], 60)
    ret = rng.normal(0, 0.03, len(months)) + np.where(is_a, -0.03, 0.0)
    g = vd.grade_diff(ret, months, is_a)
    assert g["n_a"] == 60 and g["n_b"] == 180 and g["n"] == 60
    assert g["mean"] < 0 and g["t"] <= -2
    assert g["label"] == "方向一致、沒證實"       # t 夠但較少那組 n=60 < 100


def test_grade_diff_one_side_empty():
    g = vd.grade_diff([0.1, 0.2], [date(2020, 1, 1), date(2020, 2, 1)], [True, True])
    assert g["label"] == "樣本太少" and np.isnan(g["mean"])
