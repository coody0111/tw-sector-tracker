"""main._update_branch_ranges：收盤那輪補抓強勢股分點（假 fetch，不連富邦）。"""
from datetime import date, timedelta

import duckdb
import pandas as pd

import main


def _db(tmp_path, closes):
    path = tmp_path / "s.db"
    con = duckdb.connect(str(path))
    d0 = date(2026, 5, 1)
    df = pd.DataFrame({"stock_id": "7717", "date": [d0 + timedelta(days=i) for i in range(len(closes))],
                       "close": closes, "high": [c * 1.01 for c in closes], "low": [c * 0.99 for c in closes],
                       "volume": 5000})
    con.execute("CREATE TABLE daily_prices AS SELECT * FROM df")
    con.close()
    return str(path)


STRONG = [100] * 100 + [90, 85, 80] + [80 + 5.4 * i for i in range(1, 16)] + [150, 140, 130]


def test_update_fetches_three_periods_once(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr("scrapers.fubon_branch.fetch_range",
                        lambda sid, s, e, session=None: calls.append((sid, s, e)) or [])
    path = _db(tmp_path, STRONG)
    assert main._update_branch_ranges(False, db_path=path) == {"stocks": 1, "fetched": 3, "failed": 0}
    assert main._update_branch_ranges(False, db_path=path)["fetched"] == 0      # 抓過不重抓
    assert len(calls) == 3


def test_update_failure_is_isolated(tmp_path, monkeypatch):
    from scrapers.fubon_branch import FubonFetchError

    def boom(*a, **k):
        raise FubonFetchError("503")
    monkeypatch.setattr("scrapers.fubon_branch.fetch_range", boom)
    # 第一段失敗就換下一檔（不再抓同檔其他段）
    assert main._update_branch_ranges(False, db_path=_db(tmp_path, STRONG)) == {"stocks": 1, "fetched": 0, "failed": 1}


def test_update_stops_after_consecutive_failures(tmp_path, monkeypatch):
    from scrapers.fubon_branch import FubonFetchError
    calls = []

    def boom(*a, **k):
        calls.append(a)
        raise FubonFetchError("timeout")
    monkeypatch.setattr("scrapers.fubon_branch.fetch_range", boom)
    monkeypatch.setattr(main, "BRANCH_MAX_CONSECUTIVE_FAILS", 1)
    main._update_branch_ranges(False, db_path=_db(tmp_path, STRONG))
    assert len(calls) == 1


def test_update_skipped_intraday(tmp_path):
    assert main._update_branch_ranges(True, db_path=str(tmp_path / "none.db"))["stocks"] == 0


def test_update_respects_max_requests(tmp_path, monkeypatch):
    monkeypatch.setattr("scrapers.fubon_branch.fetch_range", lambda *a, **k: [])
    out = main._update_branch_ranges(False, db_path=_db(tmp_path, STRONG), max_requests=2)
    assert out["fetched"] == 2
