"""scripts/bt_branch_exit.py：強勢股分點離場回測（假 fetch，不連富邦）。"""
from datetime import date, timedelta

import duckdb
import pandas as pd

from scripts import bt_branch_exit as bt

STRONG = [100] * 100 + [90, 85, 80] + [80 + 5.4 * i for i in range(1, 16)] + [150, 140, 130] + [120] * 25


def _db(tmp_path):
    path = tmp_path / "s.db"
    con = duckdb.connect(str(path))
    days = pd.bdate_range("2026-01-05", periods=len(STRONG)).date
    df = pd.DataFrame({"stock_id": "7717", "date": days, "close": STRONG,
                       "high": [c * 1.01 for c in STRONG], "low": [c * 0.99 for c in STRONG], "volume": 5000})
    con.execute("CREATE TABLE daily_prices AS SELECT * FROM df")
    con.close()
    return str(path)


def test_week_ends_picks_last_trading_day_each_week():
    days = [date(2026, 12, 1), date(2026, 12, 2), date(2026, 12, 4), date(2026, 12, 7), date(2026, 12, 9)]
    assert bt.week_ends(days) == [date(2026, 12, 4), date(2026, 12, 9)]


def test_forward_return():
    closes = pd.Series([10.0, 11.0, 12.0, 13.0])
    assert bt.forward_return(closes, 0, 2) == 0.2
    assert bt.forward_return(closes, 2, 2) is None                      # 之後不到 2 天


def test_summarize_by_year_and_group():
    rows = pd.DataFrame({"date": [date(2025, 3, 7), date(2025, 3, 14), date(2026, 1, 9)],
                         "group": ["離場", "續抱", "離場"], "ret": [-0.1, 0.05, 0.02]})
    md = bt.summarize(rows, "底部收籌碼")
    assert "| 2025 | 離場 | 1 | -10.00% | -10.00% |" in md and "| 全部 | 離場 | 2 |" in md


def test_run_fetches_once_and_resumes(tmp_path, monkeypatch):
    days = pd.bdate_range("2026-01-05", periods=len(STRONG)).date
    calls = []

    def fake(sid, start, end, session=None):
        calls.append((start, end))
        if end == days[102]:                                            # 底部（到低點日）
            return [{"side": "buy", "rank": 1, "broker": "A", "buy": 30, "sell": 0, "net": 30}]
        if end == days[117]:                                            # 上漲段（到高點日）
            return [{"side": "buy", "rank": 1, "broker": "A", "buy": 50, "sell": 0, "net": 50}]
        return [{"side": "sell", "rank": 1, "broker": "A", "buy": 0, "sell": 70, "net": -70}]
    monkeypatch.setattr(bt, "fetch_range", fake)
    db = _db(tmp_path)
    first = bt.run(db, max_requests=2)
    assert first["requests"] == 2 and first["incomplete"] > 0          # 額度用完就停，下次續抓
    second = bt.run(db, max_requests=10_000)
    assert second["incomplete"] == 0 and second["samples"]
    n = len(calls)
    third = bt.run(db, max_requests=10_000)
    assert third["requests"] == 0 and len(calls) == n                  # 抓過的不重抓
    s = second["samples"][0]
    assert s["stock_id"] == "7717" and s["bottom_n"] == 1 and s["bottom_exit"] == 1
    assert len(set(calls)) == len(calls)


def test_history_start_rolls_from_measured_date():
    assert bt.history_start(date(2026, 12, 7)) == date(2021, 11, 15)
    assert bt.history_start(date(2026, 11, 1)) == date(2021, 11, 15)
    assert bt.history_start(date(2027, 1, 7)) == date(2021, 12, 16)              # 滾動保留：往後推


def test_samples_before_fubon_history_are_skipped(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(bt, "fetch_range", lambda *a, **k: calls.append(a) or [])
    res = bt.run(_db(tmp_path), earliest=date(2027, 1, 1))
    assert res["samples"] == [] and res["incomplete"] == 0 and calls == []


def test_default_start_is_2024(monkeypatch, tmp_path):
    seen = {}
    real = bt._sample

    def spy(sid, g, i, fetcher, earliest):
        seen["earliest"] = earliest
        return real(sid, g, i, fetcher, earliest)
    monkeypatch.setattr(bt, "_sample", spy)
    monkeypatch.setattr(bt, "fetch_range", lambda *a, **k: [])
    bt.run(_db(tmp_path))
    assert seen["earliest"] == date(2024, 1, 1)
