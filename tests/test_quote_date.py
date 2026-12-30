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


def _official(sid, close=100.0, change=0.0):
    return {"stock_id": sid, "stock_name": sid, "open": 100.0, "high": 110.0, "low": 90.0, "close": close,
            "change": change, "volume": 5, "next_ref": None}


def _run_close(monkeypatch, tmp_path, dates, twse=None, tpex=None, frames=None, fallback=False, **kwargs):
    """收盤那輪跑 run()：四檔（上市、上櫃各兩檔）的報價日期由 dates 指定；twse／tpex 是官方收盤檔的內容。
    回傳寫進收盤檔的股票（frames 給 list 就連整份 DataFrame 一起留）。"""
    import main
    from scrapers import official_prices
    twse = [_official("2330"), _official("2317")] if twse is None else twse
    tpex = [_official("6488"), _official("5483")] if tpex is None else tpex
    for name, rows in (("fetch_twse_day", twse), ("fetch_tpex_day", tpex)):
        monkeypatch.setattr(official_prices, name, rows if callable(rows) else lambda _, r=rows: r or None)
    monkeypatch.chdir(tmp_path)
    ids = ["2330", "2317", "6488", "5483"]
    universe = tmp_path / "universe.csv"
    pd.DataFrame({"stock_id": ids, "stock_name": ids, "sub_sector": "x",
                  "exchange": ["TWSE", "TWSE", "TPEx", "TPEx"]}).to_csv(universe, index=False, encoding="utf-8-sig")
    quotes = pd.DataFrame({"stock_id": ids, "close": 100.0, "change": 0.0, "change_pct": 0.0,
                           "volume": 1, "time": "13:30:00", "quote_date": dates})
    if fallback:      # 即時來源全失敗，改走備援 API：沒有 time 欄，除權息日的漲跌被補成 0
        quotes = quotes.drop(columns="time")
    monkeypatch.setattr(main, "UNIVERSE_PATH", universe)
    monkeypatch.setattr(main, "fetch_realtime_prices", lambda *a, **k: pd.DataFrame({"stock_id": []}) if fallback else quotes.copy())
    monkeypatch.setattr(main, "fetch_prices_for_stocks", lambda *a, **k: quotes.copy())
    written = []
    monkeypatch.setattr(main.CsvWriter, "write_daily_prices", lambda self, df, day: (
        written.extend(df["stock_id"]), frames is not None and frames.append(df)))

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


def test_scheduled_close_follows_official_when_one_realtime_market_is_behind(monkeypatch, tmp_path):
    """即時來源有一個市場停在前一天：寫的是官方收盤，官方兩邊都有今天就照寫；官方檔數不齊才等。"""
    import main
    dates = ["20261229", "20261229", "20261228", "20261228"]
    assert len(_run_close(monkeypatch, tmp_path, dates, require_today=True)) == 4
    with pytest.raises(main.PricesNotReadyError, match="TPEx 1/2"):
        _run_close(monkeypatch, tmp_path, dates, require_today=True, tpex=[_official("6488")])


def test_scheduled_close_writes_when_quotes_are_from_today(monkeypatch, tmp_path):
    assert len(_run_close(monkeypatch, tmp_path, ["20261229"] * 4, require_today=True)) == 4


def test_manual_rerun_on_holiday_still_uses_previous_day_without_writing(monkeypatch, tmp_path):
    """休市日、半夜手動重跑 main.py：照舊用前一交易日產頁，不寫行情。"""
    assert _run_close(monkeypatch, tmp_path, ["20261228"] * 4) == []


def test_close_run_writes_official_close_not_bid_price(monkeypatch, tmp_path):
    """8101 12/29：最後一盤沒成交，即時來源給的是買價 9.06，官方收盤 9.87（2026-12-29）。"""
    frames = []
    _run_close(monkeypatch, tmp_path, ["20261229"] * 4, frames=frames, require_today=True,
               twse=[_official("2330", close=109.0, change=9.0), _official("2317")])
    row = frames[0].set_index("stock_id").loc["2330"]
    assert (row["close"], row["change"], row["change_pct"], row["volume"]) == (109.0, 9.0, 9.0, 5)
    assert (frames[0]["source"] == "official").all()
    assert _quote_trade_date(frames[0]) == date(2026, 12, 29)


def test_close_run_ex_dividend_day_uses_reference_price(monkeypatch, tmp_path):
    """除權息日官方不給漲跌：基準用即時來源的參考價（這裡是 100），不用前一天收盤、也不寫成 0。"""
    frames = []
    _run_close(monkeypatch, tmp_path, ["20261229"] * 4, frames=frames,
               twse=[_official("2330", close=105.0, change=None), _official("2317")])
    row = frames[0].set_index("stock_id").loc["2330"]
    assert (row["change"], row["change_pct"]) == (5.0, 5.0)


@pytest.mark.parametrize("market", ["twse", "tpex"])
def test_close_run_waits_when_official_close_not_published(monkeypatch, tmp_path, market):
    import main
    with pytest.raises(main.PricesNotReadyError, match="官方收盤"):
        _run_close(monkeypatch, tmp_path, ["20261229"] * 4, **{market: []})


def test_close_run_waits_when_official_source_fails(monkeypatch, tmp_path):
    import main

    def blocked(_):
        raise official_error("擋頁")
    from scrapers.chips import TWSEBlockedError as official_error
    with pytest.raises(main.PricesNotReadyError, match="官方收盤"):
        _run_close(monkeypatch, tmp_path, ["20261229"] * 4, twse=blocked)


def test_realtime_run_never_overwrites_official_close(monkeypatch, tmp_path):
    """收盤檔寫好後又跑一次盤中：不能把官方收盤蓋回即時報價。"""
    saved = tmp_path / "data" / "daily_prices" / "2026-12-29.csv"
    saved.parent.mkdir(parents=True)
    pd.DataFrame([{**_official("2330"), "change_pct": 0.0, "source": "official"}]).to_csv(saved, index=False)
    assert _run_close(monkeypatch, tmp_path, ["20261229"] * 4, realtime=True) == []


def test_close_run_does_not_trust_fallback_change_on_ex_dividend_day(monkeypatch, tmp_path):
    """即時來源全失敗：備援 API 除權息日漲跌是 0，不能當參考價（6230 會寫成 0%，應為 +1.18%）。沒基準就不寫。"""
    import main
    frames = []
    from scrapers import twse_events
    monkeypatch.setattr(twse_events, "fetch_outlier_bases", lambda targets, sleep_sec: [])      # 證交所也查不到
    with pytest.raises(main.PricesNotReadyError, match="TWSE 1/2"):      # 兩檔缺一檔，不到 80%
        _run_close(monkeypatch, tmp_path, ["20261229"] * 4, frames=frames, fallback=True,
                   twse=[_official("2330", change=None), _official("2317")])
    assert frames == []


def _saved_close(monkeypatch, tmp_path, twse, **extra):
    import main
    from scrapers import official_prices
    monkeypatch.chdir(tmp_path)
    folder = tmp_path / "data" / "daily_prices"
    folder.mkdir(parents=True)
    path = folder / "2026-12-29.csv"
    pd.DataFrame([{"stock_id": "2330", "close": 95.0, "change": 1.0, **extra}]).to_csv(path, index=False)
    universe = tmp_path / "universe.csv"
    pd.DataFrame({"stock_id": ["2330", "6488"], "exchange": ["TWSE", "TPEx"]}).to_csv(universe, index=False)
    monkeypatch.setattr(main, "UNIVERSE_PATH", universe)
    monkeypatch.setattr(official_prices, "fetch_twse_day", lambda _: twse)
    monkeypatch.setattr(official_prices, "fetch_tpex_day", lambda _: [_official("6488")])
    imported = []
    monkeypatch.setattr(main, "import_csv_prices", lambda **k: imported.append(k))
    return main._ensure_official_close(date(2026, 12, 29)), pd.read_csv(path, dtype={"stock_id": str}), imported


def test_publish_repairs_intraday_leftover_with_official_close(monkeypatch, tmp_path):
    ok, saved, imported = _saved_close(monkeypatch, tmp_path, [_official("2330", close=98.0, change=None)], time="14:59:00")
    assert ok and imported == [{"incremental": True}]
    row = saved.set_index("stock_id").loc["2330"]
    assert (row["close"], row["change"]) == (98.0, 4.0)      # 基準 95 − 1 = 94


def test_publish_waits_when_official_close_still_missing(monkeypatch, tmp_path):
    ok, saved, imported = _saved_close(monkeypatch, tmp_path, None, time="14:59:00")
    assert not ok and imported == [] and saved["close"].tolist() == [95.0]


def test_publish_does_not_refetch_when_close_is_official(monkeypatch, tmp_path):
    ok, saved, imported = _saved_close(monkeypatch, tmp_path, None, source="official")
    assert ok and imported == []
