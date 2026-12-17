from datetime import date, timedelta

import duckdb
import pandas as pd
import pytest

import main
from notifications import exit_alerts as alerts
from processors.branch_exit import BACKTEST, exit_triggers
from scripts import run_scheduled as runner
from storage import tg_watchlist


def branch(**kwargs):
    return dict({"low": {"date": "2026-11-01"}, "high": {"date": "2026-11-30"},
                 "bottom": [{"broker": "甲", "status": "離場"}, {"broker": "乙", "status": "續抱"}],
                 "pushers": [{"broker": b, "status": "離場"} for b in "甲乙"]}, **kwargs)


def test_only_two_kinds_even_when_majority():
    assert exit_triggers(branch()) == [{"kind": "bottom", "brokers": ["甲"]},
                                       {"kind": "pushers", "brokers": ["甲", "乙"]}]
    for p in [None, {}, branch(error="缺"), {"summary": {"pushers": {"離場": 7}}},
              {"bottom": [{"broker": "甲", "status": "減碼"}]}]:
        assert exit_triggers(p) == []


def test_close_send_before_mark_and_retry(tmp_path, monkeypatch):
    path = tmp_path / "sent.csv"
    monkeypatch.setattr(alerts, "SENT_PATH", path)
    monkeypatch.setitem(BACKTEST["rows"][0], "diff", -1.23)
    monkeypatch.setitem(BACKTEST, "days", 19)
    def pending(**changes):
        return alerts.pending({"2330": branch(**changes)}, {"2330": "台積電"})
    summary = {"exit_alerts": pending()}
    sent = []
    monkeypatch.setattr(runner, "send_telegram_message", lambda m: sent.append(m) or len(sent) > 1)
    runner.send_close_message(summary, "", date(2026, 12, 16))
    assert not path.exists() and len(pending()) == 2
    runner.send_close_message(summary, "", date(2026, 12, 16))
    assert sent[0] == sent[1] and sent[0].endswith(summary["exit_alerts"][-1]["text"])
    assert all(s in sent[0] for s in ("2330 台積電", "甲、乙", "1.23%", "19 日", "3.71%", "可信"))
    assert "過半" not in sent[0] and "1.07" not in sent[0]
    assert not pending()
    assert len(pending(low={"date": "2026-11-02"})) == len(pending(high={"date": "2026-12-02"})) == 2
    assert len(alerts.pending({"2331": branch()}, {})) == 2
    path.unlink()
    alerts.mark_sent(summary["exit_alerts"][:1])
    assert pending() == summary["exit_alerts"][1:]


def test_fresh_ranges_only_and_held_union(tmp_path, monkeypatch):
    db = str(tmp_path / "tmp.db")
    monkeypatch.setattr(main, "BRANCH_DB_PATH", db)
    monkeypatch.setattr(tg_watchlist, "PATH", tmp_path / "watchlist.csv")
    monkeypatch.setattr(alerts, "SENT_PATH", tmp_path / "sent.csv")
    closes = [100] * 100 + [90, 85, 80] + [80 + 5.4 * i for i in range(1, 16)] + [150, 140, 130]
    days = [date(2026, 5, 1) + timedelta(days=i) for i in range(len(closes))]
    ids = ["1111", "2222", "3333", "4444", "5555"]
    df = pd.concat([pd.DataFrame({"stock_id": sid, "date": days, "close": closes, "high": closes,
                                  "low": closes, "volume": 5000}) for sid in ids])
    with duckdb.connect(db) as con:
        con.execute("create table daily_prices as select * from df")
        con.execute("create table recommendations (stock_id varchar, exit_reason varchar)")
        con.execute("insert into recommendations values ('1111','持有中'), ('2222','持有中'), "
                    "('3333', NULL), ('4444', '停損')")
    tg_watchlist.add(tg_watchlist.PATH, ["2222", "5555"], days[-1])
    universe = pd.DataFrame({"stock_id": ids, "stock_name": list("甲乙丙丁戊")})
    def fetch(sid, start, end):
        sell = end == days[-1]
        return [dict(side="sell" if sell else "buy", rank=1, broker="元", buy=0 if sell else 10,
                     sell=30 if sell else 0, net=-30 if sell else 10)]
    monkeypatch.setattr("scrapers.fubon_branch.fetch_range", fetch)
    updated = set()
    main._update_branch_ranges(False, fresh_after=updated)
    assert updated == set(ids)
    rows = main._close_exit_alerts(updated, days[-1], universe)
    assert [r["key"][0] for r in rows] == ["1111", "1111", "2222", "2222", "5555", "5555"]
    assert not main._close_exit_alerts(updated, days[-1] + timedelta(days=1), universe)
    assert len(main._close_exit_alerts({"2222"}, days[-1], universe)) == 2
    updated.clear()
    main._update_branch_ranges(False, fresh_after=updated)
    assert not updated and not main._close_exit_alerts(updated, days[-1], universe)


@pytest.mark.parametrize("failure", ["empty", "error", "partial"])
def test_no_fresh_after_for_failed_or_incomplete_fetch(monkeypatch, failure):
    from scrapers.fubon_branch import FubonFetchError
    day = date(2026, 10, 1)
    def fetch(*args):
        if failure == "error":
            raise FubonFetchError("503")
        return [] if failure == "empty" else [{"broker": "甲"}]
    monkeypatch.setattr(main, "_branch_todo", lambda *args: (1, [("1234", [("base", day, day), ("after", day, day)])]))
    monkeypatch.setattr("scrapers.fubon_branch.fetch_range", fetch)
    monkeypatch.setattr(main, "_save_branch_range", lambda *args: None)
    fresh = set()
    main._update_branch_ranges(False, fresh_after=fresh, max_requests=1 if failure == "partial" else 2)
    assert not fresh
