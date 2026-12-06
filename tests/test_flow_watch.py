import duckdb
import pandas as pd
from processors.flow_watch import get_flow_watch, missing_markets


def _make_flow_db(tmp_path, name, institutional_rows, price_rows):
    """institutional_rows: list of (stock_id,'YYYY-MM-DD',total_net)
    price_rows: list of (stock_id,'YYYY-MM-DD',close,volume)"""
    db = str(tmp_path / name)
    con = duckdb.connect(db)
    con.execute("CREATE TABLE institutional (stock_id VARCHAR, date DATE, total_net BIGINT)")
    if institutional_rows:
        con.executemany(
            "INSERT INTO institutional VALUES (?, ?, ?)",
            [(s, pd.to_datetime(d).date(), n) for (s, d, n) in institutional_rows],
        )
    con.execute("CREATE TABLE daily_prices (stock_id VARCHAR, date DATE, close DOUBLE, volume BIGINT)")
    if price_rows:
        con.executemany(
            "INSERT INTO daily_prices VALUES (?, ?, ?, ?)",
            [(s, pd.to_datetime(d).date(), c, v) for (s, d, c, v) in price_rows],
        )
    con.close()
    return db


def test_get_flow_watch_ranks_by_today_net_buy_and_computes_ratio_and_turnover(tmp_path):
    institutional_rows = [
        ("2330", "2026-07-01", 5000000), ("2330", "2026-06-30", 1000000),
        ("2317", "2026-07-01", 3000000), ("2317", "2026-06-30", 3000000),
    ]
    price_rows = [
        ("2330", "2026-07-01", 600.0, 20000),
        ("2317", "2026-07-01", 100.0, 50000000),
    ]
    db = _make_flow_db(tmp_path, "flow.db", institutional_rows, price_rows)
    universe_df = pd.DataFrame([
        {"stock_id": "2330", "stock_name": "台積電", "meta_sector": "晶圓代工"},
        {"stock_id": "2317", "stock_name": "鴻海", "meta_sector": "電子代工"},
    ])

    result = get_flow_watch(universe_df, db_path=db, trade_date="2026-07-01", top_n=10, avg_window=20)

    assert [r["stock_id"] for r in result] == ["2330", "2317"]  # 2330買超較多排第一
    assert result[0]["stock_name"] == "台積電"
    assert result[0]["net_buy_lots"] == 5000  # 5,000,000股/1000
    assert result[0]["vs_avg20_ratio"] == 5.0  # 今日500萬 / 過去一筆(6/30)100萬均值 = 5.0
    assert result[0]["turnover"] == round(600.0 * 20000 * 1000)  # volume 是張（2026-12-06：之前少乘 1000，成交值都是 0.0億）


def test_get_flow_watch_returns_empty_list_when_no_institutional_data_for_date(tmp_path):
    db = _make_flow_db(tmp_path, "empty.db", [], [])
    result = get_flow_watch(pd.DataFrame(columns=["stock_id", "stock_name", "meta_sector"]),
                             db_path=db, trade_date="2026-07-01")
    assert result == []


def test_get_flow_watch_handles_zero_history_average_as_none_ratio(tmp_path):
    """歷史均值查不到（新股或資料不足）時，vs_avg20_ratio 該是 None，不能除以零。"""
    institutional_rows = [("9999", "2026-07-01", 1000000)]  # 只有今天一筆，沒有歷史
    price_rows = [("9999", "2026-07-01", 50.0, 1000000)]
    db = _make_flow_db(tmp_path, "nohist.db", institutional_rows, price_rows)
    universe_df = pd.DataFrame([{"stock_id": "9999", "stock_name": "測試股", "meta_sector": "測試"}])

    result = get_flow_watch(universe_df, db_path=db, trade_date="2026-07-01")

    assert result[0]["vs_avg20_ratio"] is None


def test_missing_markets_names_market_without_today_institutional(tmp_path):
    """收盤摘要 17:00：上櫃（TPEx 沒有日期參數）可能還是前一天，要寫出哪個市場沒到（2026-12-06 Cody）。"""
    db = _make_flow_db(tmp_path, "m.db", [("2330", "2026-12-07", 100), ("6488", "2026-12-04", 50)], [])
    universe_df = pd.DataFrame([{"stock_id": "2330", "exchange": "TWSE"}, {"stock_id": "6488", "exchange": "TPEx"}])
    assert missing_markets(universe_df, db_path=db, trade_date="2026-12-07") == ["上櫃"]
    assert missing_markets(universe_df, db_path=db, trade_date="2026-12-08") == ["上市", "上櫃"]
    assert missing_markets(universe_df.drop(columns="exchange"), db_path=db, trade_date="2026-12-07") == []


def test_get_flow_watch_only_ranks_universe_stocks(tmp_path):
    """institutional 含 ETF／沒分族群的股票，不能排進來（2026-12-06 12/04 實際資料前兩名是主動式 ETF）。"""
    db = _make_flow_db(tmp_path, "u.db", [("00991A", "2026-12-04", 9_000_000), ("2330", "2026-12-04", 1_000_000)],
                       [("2330", "2026-12-04", 600.0, 1000)])
    universe_df = pd.DataFrame([{"stock_id": "2330", "stock_name": "台積電", "meta_sector": "晶圓代工"}])
    assert [r["stock_id"] for r in get_flow_watch(universe_df, db_path=db, trade_date="2026-12-04")] == ["2330"]
    assert [r["stock_id"] for r in get_flow_watch(None, db_path=db, trade_date="2026-12-04")] == ["00991A", "2330"]
