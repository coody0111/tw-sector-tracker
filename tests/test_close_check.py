"""收盤核對、參考價跳動、還原價報酬（2026-12-30：錯的收盤存了兩個月沒人知道；分割被當成大跌）。"""
from datetime import date

import duckdb
import pandas as pd
import pytest

from scrapers import close_check, official_prices

DAY = date(2026, 12, 30)


def _row(sid, close=100.0, volume=5, change=0.0):
    return {"stock_id": sid, "stock_name": sid, "open": close, "high": close, "low": close, "close": close,
            "change": change, "volume": volume, "next_ref": None}


def _save(folder, day, rows):
    frame = pd.DataFrame(rows).assign(source="official")
    if "change_pct" not in frame:
        frame["change_pct"] = (frame["change"] / (frame["close"] - frame["change"]) * 100).round(2)
    frame.to_csv(folder / f"{day}.csv", index=False)


def _markets(monkeypatch, twse, tpex):
    monkeypatch.setattr(close_check, "fetch_twse_day", lambda d: twse)
    monkeypatch.setattr(close_check, "fetch_tpex_day", lambda d: tpex)


def test_recheck_is_silent_when_previous_close_matches(monkeypatch, tmp_path):
    _save(tmp_path, "2026-12-29", [_row("8101", 9.87), _row("6488")])
    _markets(monkeypatch, [_row("8101", 9.87)], [_row("6488"), _row("9999")])      # 9999 不在股票池
    assert close_check.recheck_previous_close(DAY, {"8101", "6488"}, tmp_path) is None


def test_recheck_reports_wrong_missing_and_extra(monkeypatch, tmp_path):
    _save(tmp_path, "2026-12-29", [_row("8101", 9.06), _row("3064")])
    _markets(monkeypatch, [_row("8101", 9.87)], [_row("6488")])
    msg = close_check.recheck_previous_close(DAY, {"8101", "6488", "3064"}, tmp_path)
    assert "8101 收盤 9.06／官方 9.87" in msg and "少了 1 檔（6488）" in msg and "3064" in msg
    assert "--refetch-close 2026-12-29" in msg


def test_recheck_volume_only_difference_is_reported(monkeypatch, tmp_path):
    _save(tmp_path, "2026-12-29", [_row("8101", volume=5)])
    _markets(monkeypatch, [_row("8101", volume=6)], [_row("6488")])
    assert "1 檔跟官方不同" in close_check.recheck_previous_close(DAY, {"8101"}, tmp_path)


def test_recheck_failure_is_reported_not_raised(monkeypatch, tmp_path):
    _save(tmp_path, "2026-12-29", [_row("8101")])
    _markets(monkeypatch, None, [_row("6488")])
    assert "沒核對成" in close_check.recheck_previous_close(DAY, {"8101"}, tmp_path)

    def boom(_):
        raise official_prices.TWSEBlockedError("擋頁")
    monkeypatch.setattr(close_check, "fetch_twse_day", boom)
    assert "沒核對成" in close_check.recheck_previous_close(DAY, {"8101"}, tmp_path)


def test_base_jump_without_event_is_reported():
    con = duckdb.connect()
    con.execute("CREATE TABLE daily_prices (stock_id VARCHAR, date DATE, close DOUBLE, change DOUBLE)")
    con.execute("INSERT INTO daily_prices VALUES ('6870','2026-12-16',531,0), ('6870','2026-12-28',119.5,-13.5),"
                " ('2330','2026-12-24',2000,0), ('2330','2026-12-28',2200,200)")
    day = date(2026, 12, 28)
    assert "6870 531→133" in close_check.unexplained_base_jumps(con, day, {})      # 2330 是真漲，不算
    assert close_check.unexplained_base_jumps(con, day, {("2026-12-28", "6870"): 132.75}) is None
    assert close_check.unexplained_base_jumps(con, day, {("2026-12-25", "6870"): 132.75}) is None     # 颱風假順延
    assert close_check.unexplained_base_jumps(con, day, {("2026-12-16", "6870"): 132.75})             # 更早的事件不算


EVENTS = ("stock_id,date,pre_close,ref,limit_up,open_base,base,src\n"
          "6870,2026-12-28,531,132.75,146,133,132.75,上櫃變更面額\n")


@pytest.fixture
def split_db(tmp_path, monkeypatch):
    from recommend import data
    events = tmp_path / "events.csv"
    events.write_text(EVENTS, encoding="utf-8")
    monkeypatch.setattr(data, "EVENTS_PATH", str(events))
    path = str(tmp_path / "s.db")
    with duckdb.connect(path) as con:
        con.execute("CREATE TABLE daily_prices (stock_id VARCHAR, date DATE, close DOUBLE)")
        con.execute("CREATE TABLE margin (stock_id VARCHAR, date DATE, margin_balance INT)")
        for day, close, bal in [("2026-12-15", 531, 1000), ("2026-12-16", 531, 1000), ("2026-12-28", 119.475, 4400),
                                ("2026-12-29", 119.475, 4400)]:
            con.execute("INSERT INTO daily_prices VALUES ('6870', ?, ?)", [day, close])
            con.execute("INSERT INTO margin VALUES ('6870', ?, ?)", [day, bal])
    return path


def test_rolling_returns_do_not_count_split_as_loss(split_db, monkeypatch):
    from screener import database
    monkeypatch.setattr(database, "DB_PATH", split_db)
    monkeypatch.setattr(database, "window_is_reliable", lambda *a: True)
    assert database.get_rolling_returns((2,))["6870"][2] == -10.0      # 不是 −77.5%


def test_margin_divergence_skips_stock_whose_share_count_changed(split_db):
    from processors.performance import get_margin_divergence
    universe = pd.DataFrame([{"stock_id": "6870", "stock_name": "騰雲", "meta_sector": "雲端"}])
    out = get_margin_divergence(universe, db_path=split_db)
    assert out["bearish"] == [] and out["bullish"] == []


def _backfill(monkeypatch, folder, twse, tpex, start, end, **kw):
    monkeypatch.setattr(official_prices, "fetch_twse_day", lambda d: twse[d.isoformat()])
    monkeypatch.setattr(official_prices, "fetch_tpex_day", lambda d: tpex)
    return official_prices.backfill_official_prices(["8101", "6488", *map(str, range(1000, 1010))], start, end, output_dir=str(folder), sleep_sec=0, **kw)


def test_refetch_replaces_official_file_and_keeps_original(monkeypatch, tmp_path):
    folder = tmp_path / "daily_prices"
    folder.mkdir()
    _save(folder, "2026-12-29", [_row("8101", 9.06)])
    day = date(2026, 12, 29)
    fresh = {"2026-12-29": [_row("8101", 9.87)]}
    assert _backfill(monkeypatch, folder, fresh, [_row("6488")], day, day)["written"] == 0      # 平常會跳過官方檔
    assert _backfill(monkeypatch, folder, fresh, [_row("6488")], day, day, refetch=True)["written"] == 1
    assert 9.87 in pd.read_csv(folder / "2026-12-29.csv")["close"].tolist()
    kept = list((tmp_path / "daily_prices_replaced").iterdir())
    assert len(kept) == 1 and pd.read_csv(kept[0])["close"].tolist() == [9.06]


def test_refetch_asks_exchange_for_base_instead_of_writing_zero(monkeypatch, tmp_path):
    """官方沒給漲跌、原檔又缺這檔：查證交所開盤競價基準；查不到就不寫，不能寫 0%（6230 應 +1.18%）。"""
    from scrapers import twse_events
    folder = tmp_path / "daily_prices"
    folder.mkdir()
    day = date(2026, 12, 29)
    _save(folder, day, [_row("6488")])
    fresh = {"2026-12-29": [_row("8101", 77.4, change=None)]}
    monkeypatch.setattr(twse_events, "fetch_outlier_bases", lambda targets, sleep_sec: [{"stock_id": "8101", "base": 76.5}])
    _backfill(monkeypatch, folder, fresh, [_row("6488")], day, day, refetch=True)
    saved = pd.read_csv(folder / f"{day}.csv", dtype={"stock_id": str}).set_index("stock_id")
    assert saved.loc["8101", "change_pct"] == 1.18
    _save(folder, day, [_row("6488")])
    monkeypatch.setattr(twse_events, "fetch_outlier_bases", lambda targets, sleep_sec: [])
    _backfill(monkeypatch, folder, fresh, [_row("6488")], day, day, refetch=True)
    assert "8101" not in pd.read_csv(folder / f"{day}.csv", dtype={"stock_id": str})["stock_id"].tolist()


def test_refetch_does_not_shrink_existing_file(monkeypatch, tmp_path):
    """重抓只跑一天：官方上櫃只回一部分，不能把 1,025 檔的收盤檔寫成 676 檔。"""
    folder = tmp_path / "daily_prices"
    folder.mkdir()
    day = date(2026, 12, 29)
    _save(folder, day, [_row("8101"), _row("6488")])
    stats = _backfill(monkeypatch, folder, {"2026-12-29": [_row("8101")]}, [_row("9999")], day, day, refetch=True)
    assert stats["written"] == 0 and len(pd.read_csv(folder / f"{day}.csv")) == 2


def test_tpex_official_change_wins_over_event_reference():
    """6870 12/28：官方 −13.5（基準 133），事件表參考價 132.75，要跟官方顯示的一樣。"""
    row = {**_row("6870", 119.5, change=-13.5), "next_ref": 119.5}
    out = official_prices.finalize_rows([row], {}, {"6870"}, {"6870": 132.75})
    assert out[0]["change"] == -13.5 and out[0]["change_pct"] == -10.15


def test_recheck_names_the_field_and_checks_change(monkeypatch, tmp_path):
    _save(tmp_path, "2026-12-29", [_row("8101", change=0.0), _row("6488")])
    _markets(monkeypatch, [_row("8101", change=3.0)], [{**_row("6488"), "open": 98.0}])
    msg = close_check.recheck_previous_close(DAY, {"8101", "6488"}, tmp_path)
    assert "8101 漲跌 0／官方 3" in msg and "6488 開盤 100／官方 98" in msg


def test_recheck_reports_wrong_change_pct(monkeypatch, tmp_path):
    _save(tmp_path, "2026-12-29", [{**_row("8101"), "change_pct": 99.0}, {**_row("6488"), "change_pct": 0.0}])
    _markets(monkeypatch, [_row("8101")], [_row("6488")])
    msg = close_check.recheck_previous_close(DAY, {"8101", "6488"}, tmp_path)
    assert "1 檔跟官方不同（8101 漲跌幅 99%／應為 0.00%）" in msg


def test_recheck_catches_half_the_real_change(monkeypatch, tmp_path):
    """2330 +20 寫成 +10：差收盤價的 0.47%，也要報（2026-12-30 Debugger 第 2 輪）。"""
    _save(tmp_path, "2026-12-29", [_row("2330", 2120.0, change=10.0), _row("6488")])
    _markets(monkeypatch, [_row("2330", 2120.0, change=20.0)], [_row("6488")])
    assert "2330 漲跌 10／官方 20" in close_check.recheck_previous_close(DAY, {"2330", "6488"}, tmp_path)


def test_partial_threshold_is_three_percent(tmp_path):
    path = tmp_path / "2026-12-29.csv"
    ids = [str(i) for i in range(1000, 2000)]
    pd.DataFrame({"stock_id": ids}).to_csv(path, index=False)
    assert not official_prices._is_partial(set(ids[20:]), path, set(ids))      # 少 2%：正常
    assert official_prices._is_partial(set(ids[40:]), path, set(ids))          # 少 4%：官方只回一部分


def test_refetch_stops_cleanly_when_base_table_changes_format(monkeypatch, tmp_path):
    from scrapers import twse_events
    folder = tmp_path / "daily_prices"
    folder.mkdir()
    day = date(2026, 12, 29)
    _save(folder, day, [_row("6488")])

    def changed(targets, sleep_sec):
        raise KeyError("data")
    monkeypatch.setattr(twse_events, "fetch_outlier_bases", changed)
    stats = _backfill(monkeypatch, folder, {"2026-12-29": [_row("8101", change=None)]}, [_row("6488")], day, day, refetch=True)
    assert stats["written"] == 0 and stats["stopped"] == "2026-12-29"


def test_recheck_broken_file_does_not_raise(monkeypatch, tmp_path):
    (tmp_path / "2026-12-29.csv").write_text("", encoding="utf-8")
    _markets(monkeypatch, [_row("8101")], [_row("6488")])
    assert "沒核對成" in close_check.recheck_previous_close(DAY, {"8101"}, tmp_path)


def test_backfill_does_not_write_when_official_returns_part_of_market(monkeypatch, tmp_path):
    folder = tmp_path / "daily_prices"
    folder.mkdir()
    full = [_row(str(i)) for i in range(1000, 1010)]
    stats = _backfill(monkeypatch, folder, {"2026-12-28": full, "2026-12-29": full[:7]}, [_row("6488")],
                      date(2026, 12, 28), date(2026, 12, 29))
    assert stats["written"] == 1 and stats["partial"] == 1 and not (folder / "2026-12-29.csv").exists()
