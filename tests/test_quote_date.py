"""行情是哪一天的，只看來源自己標的日期（2026-12-28：日期被丟掉，改拿 2330 收盤價猜，整輪收盤退回前一天）。"""
from datetime import date
from unittest.mock import MagicMock, patch

import pandas as pd

from main import _incomplete_markets, _quote_trade_date
from scrapers import daily_prices, tpex, twse

DAY = date(2026, 12, 28)
CSV = """日期,證券代號,證券名稱,成交股數,成交金額,開盤價,最高價,最低價,收盤價,漲跌價差,成交筆數
"1151228","2330","台積電","17762000","1","2120","2130","2110","2120","0","1"
"""
JSON = {"stat": "OK", "date": "20261228", "fields": list(range(10)),
        "data": [["2330", "台積電", "1", "1", "2120", "2130", "2110", "2120", "0", "17762"]]}
TPEX = {"Date": "1151228", "SecuritiesCompanyCode": "6488", "CompanyName": "環球晶", "Close": "500", "Change": "0",
        "Open": "500", "High": "500", "Low": "500", "TradingShares": "1000"}


def _tpex(row):
    with patch("scrapers.tpex.requests.get", return_value=MagicMock(json=lambda: [row])):
        return tpex.fetch_daily_prices(DAY)


def _without(data, key):
    return {k: v for k, v in data.items() if k != key}


def test_every_official_source_keeps_its_own_date():
    for df in (twse._parse_csv(CSV), twse._parse_json(JSON), _tpex(TPEX)):
        assert _quote_trade_date(df) == DAY


def test_bad_or_missing_source_date_is_unknown_not_guessed():
    assert _quote_trade_date(twse._parse_csv(CSV.replace("1151228", "--"))) is None
    assert _quote_trade_date(twse._parse_json(_without(JSON, "date"))) is None
    assert _quote_trade_date(_tpex(_without(TPEX, "Date"))) is None


def test_markets_on_different_days_are_not_mixed(monkeypatch, tmp_path):
    def market(sid, day):
        return lambda _: pd.DataFrame({"stock_id": [sid], "stock_name": [sid], "quote_date": [day]})
    monkeypatch.setattr(daily_prices, "_NAME_CACHE", tmp_path / "names.csv")
    monkeypatch.setattr(daily_prices, "fetch_twse", market("2330", "20261228"))
    monkeypatch.setattr(daily_prices, "fetch_tpex", market("6488", "20261224"))
    assert daily_prices.fetch_prices_for_stocks([], DAY)["stock_id"].tolist() == ["2330"]
    # 名稱快取兩個市場都要留
    assert len(pd.read_csv(tmp_path / "names.csv")) == 2


def test_incomplete_market_is_reported_with_counts():
    pool = {**{f"1{i:03d}": "TWSE" for i in range(10)}, **{f"6{i:03d}": "TPEx" for i in range(10)}}

    def got(twse, tpex):
        ids = [f"1{i:03d}" for i in range(twse)] + [f"6{i:03d}" for i in range(tpex)]
        return _incomplete_markets(pd.DataFrame({"stock_id": ids}), pool)
    assert got(10, 8) == []
    assert got(10, 7) == ["TPEx 7/10 檔"]
    assert got(0, 10) == ["TWSE 0/10 檔"]
    assert _incomplete_markets(pd.DataFrame({"stock_id": ["1000"]}), None) == []


def test_name_cache_kept_when_one_market_fails(monkeypatch, tmp_path):
    cache = tmp_path / "names.csv"
    cache.write_text("舊的完整清單", encoding="utf-8")
    monkeypatch.setattr(daily_prices, "_NAME_CACHE", cache)
    monkeypatch.setattr(daily_prices, "fetch_twse",
                        lambda _: pd.DataFrame({"stock_id": ["2330"], "stock_name": ["台積電"], "quote_date": ["20261228"]}))
    monkeypatch.setattr(daily_prices, "fetch_tpex", MagicMock(side_effect=RuntimeError("逾時")))
    daily_prices.fetch_prices_for_stocks([], DAY)
    assert cache.read_text(encoding="utf-8") == "舊的完整清單"
