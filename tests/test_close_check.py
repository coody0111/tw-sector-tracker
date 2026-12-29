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
    pd.DataFrame(rows).assign(source="official").to_csv(folder / f"{day}.csv", index=False)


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
    return official_prices.backfill_official_prices(["8101", "6488"], start, end, output_dir=str(folder), sleep_sec=0, **kw)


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


def test_backfill_does_not_write_when_official_returns_part_of_market(monkeypatch, tmp_path):
    folder = tmp_path / "daily_prices"
    folder.mkdir()
    full = [_row(str(i)) for i in range(1000, 1010)]
    stats = _backfill(monkeypatch, folder, {"2026-12-28": full, "2026-12-29": full[:7]}, [_row("6488")],
                      date(2026, 12, 28), date(2026, 12, 29))
    assert stats["written"] == 1 and stats["partial"] == 1 and not (folder / "2026-12-29.csv").exists()
