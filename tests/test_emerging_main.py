"""main.py 的興櫃接點：收盤每日更新、個股 json 發布、回補、集保（spec 2026-12-18-emerging-stocks.md）。不連網路。"""
from datetime import date

import duckdb
import pytest

import main
from scrapers import tpex_emerging as te
from storage import emerging as se


@pytest.fixture
def db(tmp_path, monkeypatch):
    path = tmp_path / "screener.db"
    monkeypatch.setattr(main, "init_db", lambda: None)
    monkeypatch.setattr(main, "_EMERGING_DB_PATH", str(path))
    monkeypatch.setattr(se, "UNIVERSE_PATH", tmp_path / "emerging_universe.csv")
    return path


def test_update_emerging_db_writes_only_when_feed_is_today(db, monkeypatch):
    row = {"stock_id": "4573", "date": date(2026, 12, 17), "high": 2.0, "low": 1.0, "avg": 1.5, "volume": 10, "amount": 15}
    monkeypatch.setattr(te, "fetch_latest", lambda: (date(2026, 12, 17), [("4573", "高明鐵")], [row]))
    warnings = []
    main._update_emerging_db(date(2026, 12, 18), warnings)            # 資料還是昨天的：不寫
    assert not se.read_universe() and warnings == []
    main._update_emerging_db(date(2026, 12, 17), warnings)
    with duckdb.connect(str(db), read_only=True) as con:
        assert se.load(con, date(2026, 1, 1))["4573"][0][3] == 1.5
    assert se.read_universe() == [("4573", "高明鐵")]


def test_update_emerging_db_failure_is_warning_not_crash(db, monkeypatch):
    monkeypatch.setattr(te, "fetch_latest", lambda: (_ for _ in ()).throw(te.EmergingDataError("壞")))
    warnings = []
    main._update_emerging_db(date(2026, 12, 17), warnings)
    assert warnings == ["興櫃行情更新失敗"]


def test_publish_stock_chips_also_publishes_emerging_even_if_listed_fails(monkeypatch):
    import export.emerging_data as ed
    import export.stock_chips_data as scd
    monkeypatch.setattr(scd, "publish", lambda: (_ for _ in ()).throw(RuntimeError("上市櫃壞")))
    calls = []
    monkeypatch.setattr(ed, "publish", lambda: calls.append(1) or True)
    assert main._publish_stock_chips(push=False) is True and calls == [1]
    monkeypatch.setattr(scd, "publish", lambda: False)
    monkeypatch.setattr(ed, "publish", lambda: (_ for _ in ()).throw(RuntimeError("興櫃壞")))
    assert main._publish_stock_chips(push=False) is False


def test_backfill_emerging_months_retry_and_writes(db, monkeypatch):
    monkeypatch.setattr(te, "fetch_latest", lambda: (date(2026, 12, 17), [("4573", "高明鐵"), ("7881", "科明")], []))
    asked, fails = [], {"n": 0}

    def fetch_month(sid, year, month):
        asked.append((sid, year, month))
        if sid == "7881" and fails["n"] < 2:                         # 前兩次失敗，第三次成功
            fails["n"] += 1
            raise te.EmergingDataError("暫時")
        return [{"stock_id": sid, "date": date(year, month, 3), "high": 2.0, "low": 1.0, "avg": 1.5,
                 "volume": 10, "amount": 15}]
    monkeypatch.setattr(te, "fetch_month", fetch_month)
    monkeypatch.setattr(main, "_emerging_pause", lambda: None)
    main.backfill_emerging(months=3, today=date(2026, 12, 17))
    months = [(2026, 10), (2026, 11), (2026, 12)]
    assert [(y, m) for s, y, m in asked if s == "4573"] == months
    assert len([a for a in asked if a[0] == "7881"]) == 5             # 2 次失敗＋3 個月
    with duckdb.connect(str(db), read_only=True) as con:
        got = se.load(con, date(2026, 1, 1))
    assert {sid: len(rows) for sid, rows in got.items()} == {"4573": 3, "7881": 3}
    assert se.read_universe() == [("4573", "高明鐵"), ("7881", "科明")]


def test_emerging_shareholder_fetches_latest_week_once(db, monkeypatch):
    import scrapers.shareholder as sh
    se.write_universe([("4573", "高明鐵")])
    monkeypatch.setattr(sh, "get_available_dates", lambda: ["20261211", "20261204"])
    fetched = []

    def fetch(ids, date_str=None):
        fetched.append((ids, date_str))
        return [{"stock_id": "4573", "date": "2026-12-11", "lv12_15_pct": 44.93, "lv15_pct": 31.0,
                 "lv12_15_cnt": 17, "total_shares": 1, "total_cnt": 1}]
    monkeypatch.setattr(sh, "fetch_shareholder_weekly", fetch)
    main._backfill_emerging_shareholder()
    main._backfill_emerging_shareholder()                            # 這週已經有了：不再抓
    assert fetched == [(["4573"], "20261211")]


def test_emerging_shareholder_refetches_only_missing_stocks(db, monkeypatch):
    """第一次 TDCC 有幾檔失敗：下次只補缺的那幾檔，不是整週跳過（12-18 Debugger 🟡3）。"""
    import scrapers.shareholder as sh
    se.write_universe([("4573", "高明鐵"), ("7881", "科明")])
    monkeypatch.setattr(sh, "get_available_dates", lambda: ["20261211"])
    fetched = []

    def fetch(ids, date_str=None):
        fetched.append(list(ids))
        return [{"stock_id": "4573", "date": "2026-12-11", "lv12_15_pct": 44.93}] if "4573" in ids else []
    monkeypatch.setattr(sh, "fetch_shareholder_weekly", fetch)
    main._backfill_emerging_shareholder()                            # 7881 這次沒抓到
    main._backfill_emerging_shareholder()
    assert fetched == [["4573", "7881"], ["7881"]]


def test_backfill_emerging_skips_stocks_already_backfilled(db, monkeypatch):
    """回補中斷後重跑：已經有歷史（60 天前的資料）的股票跳過，只補沒做完的（12-19 回補跑到 220/376 被中斷）。
    每檔是全部月份抓完才寫，所以有舊資料＝那檔做完了。"""
    import duckdb as _ddb
    with _ddb.connect(str(db)) as con:
        se.upsert(con, [{"stock_id": "4573", "date": date(2026, 9, 1), "high": 2.0, "low": 1.0, "avg": 1.5,
                         "volume": 10, "amount": 15},
                        {"stock_id": "7881", "date": date(2026, 12, 15), "high": 2.0, "low": 1.0, "avg": 1.5,
                         "volume": 10, "amount": 15}])                 # 7881 只有最近的（每日抓的），還要補
    monkeypatch.setattr(te, "fetch_latest", lambda: (date(2026, 12, 17), [("4573", "高明鐵"), ("7881", "科明")], []))
    asked = []
    monkeypatch.setattr(te, "fetch_month", lambda sid, y, m: asked.append(sid) or [])
    monkeypatch.setattr(main, "_emerging_pause", lambda: None)
    main.backfill_emerging(months=2, today=date(2026, 12, 17))
    assert asked == ["7881", "7881"]


def test_backfill_emerging_does_not_write_stock_with_failed_month(db, monkeypatch):
    """有月份重試 3 次仍失敗：那檔整檔不寫，下次重跑才不會因為「有舊資料」被跳過（12-19 Debugger 🟡）。"""
    monkeypatch.setattr(te, "fetch_latest", lambda: (date(2026, 12, 17), [("4573", "高明鐵"), ("7881", "科明")], []))

    def fetch_month(sid, year, month):
        if sid == "7881" and month == 11:
            raise te.EmergingDataError("斷線")
        return [{"stock_id": sid, "date": date(year, month, 3), "high": 2.0, "low": 1.0, "avg": 1.5,
                 "volume": 10, "amount": 15}]
    monkeypatch.setattr(te, "fetch_month", fetch_month)
    monkeypatch.setattr(main, "_emerging_pause", lambda: None)
    main.backfill_emerging(months=3, today=date(2026, 12, 17))
    with duckdb.connect(str(db), read_only=True) as con:
        got = se.load(con, date(2026, 1, 1))
    assert set(got) == {"4573"}
