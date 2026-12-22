import pandas as pd

from recommend.strategy_pause import RECOVER_MONTHS, month_stats, pause_note, same_period, status


def _trades(rows):
    return pd.DataFrame(rows, columns=["date", "r_multiple", "exit_reason", "ret"])


def test_month_stats_uses_last_complete_months_and_closed_trades_only():
    t = _trades([("2026-08-10", 2.0, "回落", 0.12), ("2026-09-03", -1.0, "停損", -0.06),
                 ("2026-10-05", 1.0, "回落", 0.06), ("2026-11-20", 3.0, "持有中", 0.18),
                 ("2026-11-21", 0.5, "到期", 0.03), ("2026-12-01", 9.0, "回落", 0.5)])
    m = month_stats(t, pd.Timestamp("2026-12-22"))
    assert [x["month"] for x in m] == ["2026-09", "2026-10", "2026-11"]          # 12 月沒過完不算
    assert [x["n"] for x in m] == [1, 1, 1]                                       # 持有中不算
    assert [x["mean_r"] for x in m] == [-1.0, 1.0, 0.5]
    assert len(m) == RECOVER_MONTHS


def test_paused_unless_every_recent_month_positive():
    pos = [{"month": "a", "n": 3, "mean_r": 0.2}] * 3
    assert status(pos)["paused"] is False
    assert status(pos[:2] + [{"month": "c", "n": 3, "mean_r": -0.1}])["paused"] is True
    assert status(pos[:2] + [{"month": "c", "n": 3, "mean_r": 0.0}])["paused"] is True   # 0 不算轉正
    assert status(pos[:2] + [{"month": "c", "n": 0, "mean_r": None}])["paused"] is True  # 沒交易＝沒證明恢復


def test_pause_note_lists_months_and_resume_rule():
    p = {"strategy_pause": {"paused": True, "months": [{"month": "2026-09", "n": 53, "mean_r": -0.86},
                                                     {"month": "2026-10", "n": 56, "mean_r": -0.8},
                                                     {"month": "2026-11", "n": 0, "mean_r": None}]},
         "strategy_paused_n": 4}
    s = pause_note(p)
    assert "突破策略暫停推薦" in s and "9 月 −0.86R" in s and "11 月 沒有交易" in s
    assert "3 個月都轉正才恢復" in s and "今天 4 檔符合條件" in s
    assert pause_note({"strategy_pause": {"paused": False, "months": []}}) is None
    assert pause_note({}) is None


def test_same_period_uses_only_recorded_live_signals():
    t = pd.DataFrame([("A", "2026-10-01", 5.0, "回落", 0.3), ("B", "2026-10-20", -1.0, "停損", -0.06),
                      ("C", "2026-11-02", 1.0, "回落", 0.06), ("D", "2026-11-03", 2.0, "持有中", 0.1),
                      ("E", "2026-11-04", 9.0, "回落", 0.5)],
                     columns=["stock_id", "date", "r_multiple", "exit_reason", "ret"])
    s = same_period(t, [("B", "2026-10-20"), ("C", "2026-11-02"), ("D", "2026-11-03")])   # A、E 實盤沒記
    assert s["n"] == 2 and abs(s["mean_r"] - 0.0) < 1e-9 and s["start"] == "2026-10-20"
    assert same_period(t, []) is None


def test_month_stats_ignores_trades_exiting_after_day():
    """重產過去日子：當天還沒出場的交易不能算（Debugger 12/22 🟡1）。"""
    t = pd.DataFrame([("2026-10-05", "2026-10-09", -1.0, "停損"), ("2026-10-06", "2026-11-20", 3.0, "回落")],
                     columns=["date", "exit_date", "r_multiple", "exit_reason"])
    oct_ = month_stats(t, pd.Timestamp("2026-11-03"))[-1]
    assert (oct_["n"], oct_["mean_r"]) == (1, -1.0)
    assert month_stats(t, pd.Timestamp("2026-11-30"))[-1]["n"] == 2


def test_near_zero_month_label_is_not_plus():
    p = {"strategy_pause": {"paused": True, "months": [{"month": "2026-11", "n": 5, "mean_r": -0.0}]}}
    assert "11 月 0.00R" in pause_note(p)


def test_paused_signal_dates_only_from_pause_start(monkeypatch):
    from recommend import strategy_pause as sp
    monkeypatch.setattr(sp, "status", lambda months: {"paused": True, "months": months})
    got = sp.paused_signal_dates(pd.DataFrame(), [pd.Timestamp("2026-12-19"), pd.Timestamp("2026-12-22"),
                                                  pd.Timestamp("2026-12-23")])
    assert got == {pd.Timestamp("2026-12-22"), pd.Timestamp("2026-12-23")}
