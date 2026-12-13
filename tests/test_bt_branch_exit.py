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
    res = bt.run(_db(tmp_path), fubon_earliest=date(2027, 1, 1))
    assert res["samples"] == [] and res["incomplete"] == 0 and calls == []


def test_start_filters_sample_date_not_base_start(tmp_path, monkeypatch):
    """「2024～2026」看樣本日（Debugger 🟡4：原本擋底部起日，2024 年 1～2 月樣本被排除）。"""
    monkeypatch.setattr(bt, "fetch_range", lambda *a, **k: [])
    db = _db(tmp_path)
    days = pd.bdate_range("2026-01-05", periods=len(STRONG)).date
    all_samples = bt.run(db, start=date(2024, 1, 1))["samples"]
    assert all_samples and min(s["date"] for s in all_samples) <= days[125]
    cut = days[125]
    later = bt.run(db, start=cut)["samples"]
    assert later and all(s["date"] >= cut for s in later) and len(later) < len(all_samples)


def test_forward_return_uses_adjusted_close(tmp_path, monkeypatch):
    """除權息那 20 天報酬要用還原價（Debugger 🟡2）：除息 10 元，原始收盤掉 10 但還原後不算跌。"""
    monkeypatch.setattr(bt, "fetch_range", lambda *a, **k: [])
    db = _db(tmp_path)
    days = pd.bdate_range("2026-01-05", periods=len(STRONG)).date
    ev = tmp_path / "events.csv"
    pd.DataFrame({"stock_id": ["7717"], "date": [days[130]], "pre_close": [120.0], "ref": [108.0]}).to_csv(ev, index=False)
    con = duckdb.connect(db)
    con.execute("UPDATE daily_prices SET close = close * 0.9 WHERE date >= ?", [days[130]])
    con.close()
    px = bt._load_prices(db, str(ev))["7717"]
    i = int(px.index[px["date"] == days[125]][0])                      # 收盤 120，20 天後除息日之後
    assert bt.forward_return(px["aclose"], i) == 0.0                     # 120 → 120 還原後持平
    assert bt.forward_return(px["close"], i) == -0.1


def test_report_has_literal_exit_vs_hold_groups():
    """§8 字面「離場 vs 續抱」（Cody 12/07：跟原本兩種分組都列）。"""
    rows = [dict(date=date(2025, 3, 7), stock_id="1", bottom_n=1, bottom_exit=1, bottom_hold=0,
                 pushers_n=2, pushers_exit=2, pushers_hold=0, ret=-0.1),
            dict(date=date(2025, 3, 7), stock_id="2", bottom_n=1, bottom_exit=0, bottom_hold=1,
                 pushers_n=2, pushers_exit=0, pushers_hold=2, ret=0.1),
            dict(date=date(2025, 3, 7), stock_id="3", bottom_n=2, bottom_exit=1, bottom_hold=1,
                 pushers_n=2, pushers_exit=1, pushers_hold=1, ret=0.0)]
    md = bt.report({"samples": rows, "requests": 0, "incomplete": 0})
    assert "③ 照 §8 字面：離場 vs 續抱（底部收籌碼分點）" in md
    assert "| 2025 | 離場 | 1 | -10.00% |" in md and "| 2025 | 續抱 | 1 | 10.00% |" in md   # 3 號兩種都有：不算
    assert "④ 照 §8 字面：離場 vs 續抱（上漲段推升分點）" in md


def test_summarize_has_t_and_grade_columns_and_diff_line():
    """鐵律 8（2026-12-13）：回測報表必附 research.verdict 的 t／等級。"""
    rows = pd.DataFrame({"date": [date(2025, 3, 7), date(2025, 3, 14), date(2026, 1, 9)],
                         "group": ["離場", "續抱", "離場"], "ret": [-0.1, 0.05, 0.02]})
    md = bt.summarize(rows, "底部收籌碼", ("離場", "續抱"))
    assert "| 年 | 組 | n | 平均 | 中位數 | t | 等級 |" in md
    assert "| 2025 | 離場 | 1 | -10.00% | -10.00% | — | 樣本太少 |" in md
    assert "- **離場 − 續抱**（全部年份）" in md and "等級：**樣本太少**" in md


def test_report_grades_every_section():
    rows = [dict(date=date(2025, 3, 7), stock_id="1", bottom_n=1, bottom_exit=1, bottom_hold=0,
                 pushers_n=2, pushers_exit=2, pushers_hold=0, ret=-0.1),
            dict(date=date(2025, 4, 7), stock_id="2", bottom_n=1, bottom_exit=0, bottom_hold=1,
                 pushers_n=2, pushers_exit=0, pushers_hold=2, ret=0.1)]
    md = bt.report({"samples": rows, "requests": 0, "incomplete": 0})
    assert md.count("| t | 等級 |") == 4 and md.count("等級：**") == 4
    assert "沒做顯著性檢定" not in md
