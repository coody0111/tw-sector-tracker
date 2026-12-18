"""興櫃股（spec docs/superpowers/specs/2026-12-18-emerging-stocks.md）：抓取、儲存、週月彙總。不連網路。"""
from datetime import date

import duckdb
import pytest

from processors import emerging_periods as ep
from scrapers import tpex_emerging as te
from storage import emerging as se

LATEST = [  # 12-18 實抓的格式（tpex_esb_latest_statistics），量是「股」
    {"Date": "1151217", "SecuritiesCompanyCode": "4573", "CompanyName": "高明鐵", "PreviousAveragePrice": "316.56",
     "Highest": "356.5", "Lowest": "342", "Average": "349.63", "LatestPrice": "355.5", "TransactionVolume": "448627"},
    {"Date": "1151217", "SecuritiesCompanyCode": "1260", "CompanyName": "富味鄉 ", "PreviousAveragePrice": "30.1",
     "Highest": "30.8", "Lowest": "30.8", "Average": "30.8", "LatestPrice": "30.8", "TransactionVolume": "11"},
    {"Date": "1151217", "SecuritiesCompanyCode": "7881", "CompanyName": "科明", "PreviousAveragePrice": "12.5",
     "Highest": "0", "Lowest": "0", "Average": "0", "LatestPrice": "", "TransactionVolume": "0"},    # 沒成交
]
HISTORY = {"stat": "ok", "tables": [{"title": "興櫃個股歷史行情", "data": [
    ["115/11/02", "473,936", "251,459,351", "561.00", "505.00", "530.58", "1,039", "0", "0", "0.00", "0.00", "0.00", "0"],
    ["115/11/03", "1,095,929", "543,750,146", "541.00", "470.00", "496.15", "2,740", "0", "0", "0.00", "0.00", "0.00", "0"],
    ["115/11/04", "0", "0", "0.00", "0.00", "0.00", "0", "0", "0", "0.00", "0.00", "0.00", "0"],
]}]}


class _Resp:
    def __init__(self, data):
        self.data = data

    def raise_for_status(self):
        pass

    def json(self):
        return self.data


def test_fetch_latest_parses_roc_date_names_and_skips_no_trade():
    calls = []
    day, names, rows = te.fetch_latest(get=lambda url, **kw: calls.append(url) or _Resp(LATEST))
    assert calls == [te.LATEST_URL] and day == date(2026, 12, 17)
    assert names == [("1260", "富味鄉"), ("4573", "高明鐵"), ("7881", "科明")]       # 名單含沒成交的
    assert rows == [
        {"stock_id": "1260", "date": date(2026, 12, 17), "high": 30.8, "low": 30.8, "avg": 30.8,
         "volume": 11, "amount": round(30.8 * 11)},
        {"stock_id": "4573", "date": date(2026, 12, 17), "high": 356.5, "low": 342.0, "avg": 349.63,
         "volume": 448627, "amount": round(349.63 * 448627)},
    ]


def test_fetch_month_parses_history_and_skips_no_trade():
    seen = {}
    def get(url, params=None, **kw):
        seen.update(url=url, params=params)
        return _Resp(HISTORY)
    rows = te.fetch_month("4573", 2026, 11, get=get)
    assert seen == {"url": te.HISTORY_URL, "params": {"code": "4573", "date": "2026/11/01", "response": "json"}}
    assert rows == [
        {"stock_id": "4573", "date": date(2026, 11, 2), "high": 561.0, "low": 505.0, "avg": 530.58,
         "volume": 473936, "amount": 251459351},
        {"stock_id": "4573", "date": date(2026, 11, 3), "high": 541.0, "low": 470.0, "avg": 496.15,
         "volume": 1095929, "amount": 543750146},
    ]


@pytest.mark.parametrize("bad", [{"stat": "fail"}, {"stat": "ok", "tables": []}, {"stat": "ok"}])
def test_fetch_month_raises_on_unexpected_payload(bad):
    with pytest.raises(te.EmergingDataError):
        te.fetch_month("4573", 2026, 11, get=lambda *a, **kw: _Resp(bad))


def test_fetch_latest_raises_on_empty_or_mixed_dates():
    with pytest.raises(te.EmergingDataError):
        te.fetch_latest(get=lambda *a, **kw: _Resp([]))
    mixed = [dict(LATEST[0]), dict(LATEST[1], Date="1151216")]
    with pytest.raises(te.EmergingDataError):
        te.fetch_latest(get=lambda *a, **kw: _Resp(mixed))


@pytest.fixture
def con(tmp_path):
    c = duckdb.connect(str(tmp_path / "t.db"))
    se.ensure_table(c)
    yield c
    c.close()


def test_upsert_replaces_same_day(con):
    row = {"stock_id": "4573", "date": date(2026, 12, 17), "high": 1.0, "low": 1.0, "avg": 1.0, "volume": 1, "amount": 1}
    assert se.upsert(con, [row]) == 1
    assert se.upsert(con, [dict(row, avg=2.0)]) == 1
    assert con.execute("SELECT count(*), max(avg) FROM emerging_prices").fetchone() == (1, 2.0)


def test_update_daily_waits_when_feed_date_is_not_expected(con, tmp_path):
    """資料沒到就等（鐵律 7）：每日資料日期不是預期交易日 → 不寫價格、不覆寫名單。"""
    uni = tmp_path / "emerging_universe.csv"
    fetch = lambda: (date(2026, 12, 16), [("4573", "高明鐵")], [])
    assert se.update_daily(con, date(2026, 12, 17), fetch=fetch, universe_path=uni) is None
    assert not uni.exists()
    fetch = lambda: te.fetch_latest(get=lambda *a, **kw: _Resp(LATEST))
    assert se.update_daily(con, date(2026, 12, 17), fetch=fetch, universe_path=uni) == 2
    assert uni.read_text(encoding="utf-8-sig").splitlines() == [
        "stock_id,stock_name", "1260,富味鄉", "4573,高明鐵", "7881,科明"]
    assert se.read_universe(uni) == [("1260", "富味鄉"), ("4573", "高明鐵"), ("7881", "科明")]


def test_period_bars_volume_weighted_average():
    rows = [  # (日期, 高, 低, 均價, 量, 金額)
        (date(2026, 11, 27), 10, 8, 9.0, 100, 900),       # 週五
        (date(2026, 11, 30), 12, 9, 10.0, 100, 1000),     # 下週一，跨月
        (date(2026, 12, 1), 15, 11, 14.0, 300, 4200),
    ]
    wk, mo = ep.period_bars(rows)
    assert wk == [["2026-11-27", 10, 8, 9.0, 100], ["2026-11-30", 15, 9, 13.0, 400]]       # (1000+4200)/400
    assert mo == [["2026-11-27", 12, 8, 9.5, 200], ["2026-12-01", 15, 11, 14.0, 300]]      # (900+1000)/200


def test_shareholder_saved_in_own_table_not_shareholder(con):
    """興櫃集保另存 emerging_shareholder：上市櫃讀 shareholder 的排行（get_shareholder_top 等）不會混到興櫃。"""
    rows = [{"stock_id": "4573", "date": "2026-12-11", "lv12_15_pct": 44.9304, "lv15_pct": 31.0076,
             "lv12_15_cnt": 17, "total_shares": 45696580, "total_cnt": 11778}]
    assert se.save_shareholder(con, rows) == 1
    assert se.save_shareholder(con, rows) == 1                       # 同週重抓覆蓋
    assert se.shareholder_dates(con) == {"20261211"}
    tables = {r[0] for r in con.execute("SELECT table_name FROM information_schema.tables").fetchall()}
    assert "shareholder" not in tables
    got = se.load_shareholder(con, date(2026, 1, 1))
    assert list(got) == ["4573"] and got["4573"].iloc[0]["lv12_15_pct"] == 44.9304


def test_fetch_month_before_listing_is_empty_not_error():
    """上興櫃之前的月份：櫃買回「查無股票代碼…之歷史資料」＝那個月本來就沒有，不是失敗（12-18 Debugger 🟡2）。"""
    data = {"stat": "查無股票代碼4573之歷史資料", "tables": []}
    assert te.fetch_month("4573", 2025, 1, get=lambda *a, **kw: _Resp(data)) == []


def test_data_key_changes_when_old_dates_are_backfilled(tmp_path):
    """回補只補舊日期：最新一天沒變也要換 key，json 才會帶到歷史（12-18 Debugger 🟡1）。"""
    con = duckdb.connect(str(tmp_path / "s.db"))
    row = lambda d: {"stock_id": "4573", "date": d, "high": 2.0, "low": 1.0, "avg": 1.5, "volume": 10, "amount": 15}
    se.upsert(con, [row(date(2026, 12, 17))])
    before = se.data_key(con)
    se.upsert(con, [row(date(2026, 11, 3))])
    assert se.data_key(con) != before


def test_shareholder_stock_ids(tmp_path):
    con = duckdb.connect(str(tmp_path / "s.db"))
    se.save_shareholder(con, [{"stock_id": "4573", "date": "2026-12-11", "lv12_15_pct": 1.0}])
    assert se.shareholder_stock_ids(con, "20261211") == {"4573"}
    assert se.shareholder_stock_ids(con, "20261204") == set()
