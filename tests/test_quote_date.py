"""行情是哪一天的，只看來源自己標的日期（2026-12-28：日期被丟掉，改拿 2330 收盤價猜，整輪收盤退回前一天）。"""
from datetime import date
from unittest.mock import MagicMock, patch

import pandas as pd
import pytest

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


class _ReachedCompute(Exception):
    """run() 走過日期檢查、開始算績效。"""


def _run_close(monkeypatch, tmp_path, dates, **kwargs):
    """收盤那輪跑 run()：四檔（上市、上櫃各兩檔）的報價日期由 dates 指定。回傳寫進收盤檔的股票。"""
    import main
    monkeypatch.chdir(tmp_path)
    ids = ["2330", "2317", "6488", "5483"]
    universe = tmp_path / "universe.csv"
    pd.DataFrame({"stock_id": ids, "stock_name": ids, "sub_sector": "x",
                  "exchange": ["TWSE", "TWSE", "TPEx", "TPEx"]}).to_csv(universe, index=False, encoding="utf-8-sig")
    quotes = pd.DataFrame({"stock_id": ids, "close": 100.0, "change": 0.0, "change_pct": 0.0,
                           "volume": 1, "quote_date": dates})
    monkeypatch.setattr(main, "UNIVERSE_PATH", universe)
    monkeypatch.setattr(main, "fetch_realtime_prices", lambda *a, **k: quotes.copy())
    written = []
    monkeypatch.setattr(main.CsvWriter, "write_daily_prices", lambda self, df, day: written.extend(df["stock_id"]))

    def stop(*a, **k):
        raise _ReachedCompute
    monkeypatch.setattr(main, "calc_universe_performance", stop)
    try:
        main.run(trade_date=date(2026, 12, 29), push=False, **kwargs)
    except _ReachedCompute:
        pass
    return written


def test_scheduled_close_waits_when_quotes_are_from_previous_day(monkeypatch, tmp_path):
    """排程已確認今天是交易日：來源還停在前一天＝還沒更新，要重試，不能當休市發前一天的摘要。"""
    import main
    with pytest.raises(main.PricesNotReadyError, match="2026-12-28.*2026-12-29"):
        _run_close(monkeypatch, tmp_path, ["20261228"] * 4, require_today=True)


def test_scheduled_close_waits_when_one_market_is_from_previous_day(monkeypatch, tmp_path):
    import main
    with pytest.raises(main.PricesNotReadyError, match="TPEx 0/2"):
        _run_close(monkeypatch, tmp_path, ["20261229", "20261229", "20261228", "20261228"], require_today=True)


def test_scheduled_close_writes_when_quotes_are_from_today(monkeypatch, tmp_path):
    assert len(_run_close(monkeypatch, tmp_path, ["20261229"] * 4, require_today=True)) == 4


def test_manual_rerun_on_holiday_still_uses_previous_day_without_writing(monkeypatch, tmp_path):
    """休市日、半夜手動重跑 main.py：照舊用前一交易日產頁，不寫行情。"""
    assert _run_close(monkeypatch, tmp_path, ["20261228"] * 4) == []
