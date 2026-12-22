"""加權季線濾網（2026-12-08 Cody「go」）：訊號日加權收盤 ≤ 60 日均線 → 不推薦、不記成績單。
回測（2025-01～2026-12，2,131 筆）：季線下 112 筆 2025 −0.91R／2026 −1.44R，季線上 +1.25R／+1.14R；MA40～120 都一樣。"""
from datetime import date, timedelta

import pandas as pd

from recommend.daily import build_payload
from recommend.market import ma60_note
from recommend.regime import REGIME_MA, below_ma_dates
from tests.test_recommend_daily import _FakeStrategy, _feat

import pytest

@pytest.fixture(autouse=True)
def _strategy_not_paused(monkeypatch):
    """這支測試的假資料沒有 3 個月歷史；突破策略暫停另外在 test_strategy_pause／test_recommend_daily 測。"""
    monkeypatch.setattr("recommend.daily.pause_status", lambda months: {"paused": False, "months": months})



def _rows(closes):
    d0 = date(2026, 1, 1)
    return [{"date": d0 + timedelta(days=i), "close": c} for i, c in enumerate(closes)]


def test_below_ma_dates_marks_close_at_or_under_ma60():
    rows = _rows([100.0] * (REGIME_MA - 1) + [100.0, 90.0, 200.0])
    out = below_ma_dates(rows)
    assert rows[REGIME_MA - 1]["date"].isoformat() in out        # 收盤＝均線 → 不在季線上
    assert rows[REGIME_MA]["date"].isoformat() in out            # 90 < 均線
    assert rows[REGIME_MA + 1]["date"].isoformat() not in out    # 200 > 均線
    assert all(r["date"].isoformat() not in out for r in rows[:REGIME_MA - 1])   # 不足 60 筆不判斷


def test_below_ma_dates_accepts_string_dates_and_empty():
    assert below_ma_dates([]) == set()
    rows = [{"date": r["date"].isoformat(), "close": r["close"]} for r in _rows([100.0] * 59 + [50.0])]
    assert rows[-1]["date"] in below_ma_dates(rows)


def test_paused_days_drop_signals_from_cards_and_scorecard(monkeypatch):
    f, d = _feat()
    strat = _FakeStrategy([("C", d[-1]), ("A", d[-1]), ("A", d[-3])])
    monkeypatch.setattr("recommend.daily.ALL_STRATEGIES", [strat])
    p = build_payload(f, d[-1], paused_dates={d[-1].date().isoformat()})
    assert p["new"] == [] and p["paused_n"] == 2
    assert [c["stock_id"] for c in p["active"]] == ["A"]          # 前幾天不在季線下的照常保留
    assert set(p["signals"]["date"]) == {d[-3]}                   # 成績單只記沒被擋的
    assert p["header"]["limit_up"] is not None                    # 頁首照算


def test_not_paused_keeps_everything(monkeypatch):
    f, d = _feat()
    monkeypatch.setattr("recommend.daily.ALL_STRATEGIES", [_FakeStrategy([("C", d[-1])])])
    p = build_payload(f, d[-1])
    assert p["paused_n"] == 0 and p["new"][0]["count"] == 1


def test_ma60_note_says_how_many_were_paused():
    p = {"taiex_above_ma60": False, "taiex_ma60_gap": -0.123, "paused_n": 3}
    assert ma60_note(p) == "加權在季線下（低 12.3%），暫停新倉：今天 3 檔符合條件，不推薦。"
    assert ma60_note({**p, "paused_n": 0}) == "加權在季線下（低 12.3%），暫停新倉。"


def test_drop_paused_signals():
    from recommend.regime import drop_paused
    sig = pd.DataFrame({"stock_id": ["a", "b"], "date": pd.to_datetime(["2026-11-04", "2026-10-21"])})
    out = drop_paused(sig, {"2026-11-04"})
    assert out["stock_id"].tolist() == ["b"]


def test_backtest_cli_applies_regime_filter():
    """13.18 的 BACKTEST_REF 要能用 --backtest-recommend 重現：回測也要套季線濾網。"""
    import inspect
    import main
    src = inspect.getsource(main.backtest_recommend_cli)
    assert "drop_paused(" in src and "below_ma_dates(" in src


def test_fetch_taiex_history_can_pause_between_months(monkeypatch):
    import scrapers.taiex as tx
    calls, slept = [], []
    monkeypatch.setattr(tx, "_fetch_taiex_month", lambda m: calls.append(m) or [])
    monkeypatch.setattr(tx.time, "sleep", lambda s: slept.append(s))
    tx.fetch_taiex_history(date(2026, 12, 8), months=3, pause=1.5)
    assert len(calls) == 3 and slept == [1.5, 1.5]
