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


def _set_fetched_at(path, when):
    con = duckdb.connect(path)
    con.execute("UPDATE branch_ranges SET fetched_at = ?", [when])
    con.close()


def test_refresh_latest_refetches_today_after_period_once(tmp_path, monkeypatch):
    """17:00 富邦可能還沒更新當天分點（Debugger 🟡1，Cody 12/07：晚上推薦那輪重抓迄日＝今天那段）。"""
    from datetime import datetime
    calls = []
    monkeypatch.setattr("scrapers.fubon_branch.fetch_range",
                        lambda sid, s, e, session=None: calls.append((s, e)) or [])
    path = _db(tmp_path, STRONG)
    main._update_branch_ranges(False, db_path=path)                       # 收盤那輪：三段
    last = date(2026, 5, 1) + timedelta(days=len(STRONG) - 1)
    _set_fetched_at(path, datetime.combine(last, datetime.min.time()).replace(hour=17))
    assert main._update_branch_ranges(False, db_path=path)["fetched"] == 0      # 一般收盤：抓過不重抓
    out = main._update_branch_ranges(False, db_path=path, refresh_latest=True)  # 晚上：只重抓拉回那段
    assert out["fetched"] == 1 and calls[-1][1] == last
    assert main._update_branch_ranges(False, db_path=path, refresh_latest=True)["fetched"] == 0   # 已在晚上抓過


def test_recommend_round_refreshes_branch_before_stock_chips():
    import inspect
    import re
    src = inspect.getsource(main.publish_recommend)
    assert re.search(r"_update_branch_ranges\(False, refresh_latest=True\)[\s\S]{0,200}_publish_stock_chips\(push=False\)", src)


def test_default_db_path_is_isolated_in_tests():
    """conftest 把 BRANCH_DB_PATH 導到 tmp：在 master 資料夾跑 pytest 不能動真的 DB（2026-12-07 dev 測試建出 data/screener.db）。"""
    assert "no_branch_screener.db" in main.BRANCH_DB_PATH


def test_close_run_reports_branch_outage_and_partial_failure(tmp_path, monkeypatch):
    """2026-12-30 富邦換主機，分點停了兩天只寫在 log：沒收到離場提醒，看起來像沒有離場。"""
    from scrapers.fubon_branch import FubonFetchError, FubonLayoutError

    def gone(*a, **k):
        raise FubonFetchError("7717 HTTP 410")
    monkeypatch.setattr("scrapers.fubon_branch.fetch_range", gone)
    warnings = []
    main._update_branch_ranges(False, db_path=_db(tmp_path, STRONG), warnings=warnings)
    assert len(warnings) == 1 and "全部抓不到" in warnings[0] and "不代表沒有離場" in warnings[0] and "410" in warnings[0]

    replies = iter([[], FubonLayoutError("改版")])

    def second_fails(*a, **k):
        reply = next(replies)
        if isinstance(reply, Exception):
            raise reply
        return reply
    (tmp_path / "b").mkdir()
    monkeypatch.setattr("scrapers.fubon_branch.fetch_range", second_fails)
    warnings = []
    main._update_branch_ranges(False, db_path=_db(tmp_path / "b", STRONG), warnings=warnings)
    assert len(warnings) == 1 and "有 1 檔抓不到" in warnings[0]


def test_close_run_is_quiet_when_branch_data_is_fine_and_passes_warnings(tmp_path, monkeypatch):
    import inspect
    monkeypatch.setattr("scrapers.fubon_branch.fetch_range", lambda *a, **k: [])
    warnings = []
    main._update_branch_ranges(False, db_path=_db(tmp_path, STRONG), warnings=warnings)
    assert warnings == []
    assert "fresh_after=fresh_after, warnings=_run_warnings)" in inspect.getsource(main.run)


def test_outage_count_includes_stocks_never_tried(tmp_path, monkeypatch):
    """連續失敗會提早停手：沒試到的也沒抓齊，通知不能只算失敗的次數（12-31 Debugger：寫 5 檔、實際 44 檔）。"""
    from scrapers.fubon_branch import FubonFetchError
    day = date(2026, 5, 1)
    todo = [(str(1000 + i), [("base", day, day), ("after", day, day)]) for i in range(9)]
    monkeypatch.setattr(main, "_branch_todo", lambda *a: (9, todo))
    monkeypatch.setattr(main, "_branch_gap_days", lambda *a: 0)
    monkeypatch.setattr(main, "_save_branch_range", lambda *a: None)

    def only_first_stock(sid, *a, **k):
        if sid != "1000":
            raise FubonFetchError("timeout")
        return []
    monkeypatch.setattr("scrapers.fubon_branch.fetch_range", only_first_stock)
    warnings = []
    out = main._update_branch_ranges(False, db_path="x", warnings=warnings)
    assert out["failed"] == main.BRANCH_MAX_CONSECUTIVE_FAILS and "有 8 檔抓不到" in warnings[0]


def test_first_recovery_after_outage_says_alerts_may_be_missing_once(tmp_path, monkeypatch):
    monkeypatch.setattr("scrapers.fubon_branch.fetch_range", lambda *a, **k: [])
    path = _db(tmp_path, STRONG)
    main._update_branch_ranges(False, db_path=path)
    last = date(2026, 5, 1) + timedelta(days=len(STRONG) - 1)
    con = duckdb.connect(path)
    con.execute("UPDATE branch_ranges SET end_date = end_date - 3")          # 停在 3 天前，中間漏 2 個交易日
    con.close()
    warnings = []
    main._update_branch_ranges(False, db_path=path, warnings=warnings)
    assert len(warnings) == 1 and "漏了 2 個交易日" in warnings[0] and "不會補發" in warnings[0]
    warnings.clear()
    main._update_branch_ranges(False, db_path=path, warnings=warnings)       # 同一天重跑不再說
    assert warnings == [] and last
