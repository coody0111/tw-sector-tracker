"""逆轟持有追蹤（recommend/nigong_track.py）：出場改用突破策略的 6% 停損／20% 回落／60 天。"""
import duckdb
import pandas as pd
import pytest

from recommend import nigong_track as nt
from recommend.scorecard import ensure_table


def _db(tmp_path, closes, sid="2330", start="2026-11-02", opens=None):
    con = duckdb.connect(str(tmp_path / "t.db"))
    ensure_table(con)
    con.execute("CREATE TABLE daily_prices (stock_id VARCHAR, date DATE, open DOUBLE, high DOUBLE, low DOUBLE, close DOUBLE)")
    dates = pd.bdate_range(start, periods=len(closes))
    for i, (d, c) in enumerate(zip(dates, closes)):
        o = opens[i] if opens else c
        con.execute("INSERT INTO daily_prices VALUES (?, ?, ?, ?, ?, ?)", [sid, d.date(), o, max(o, c) + 1, min(o, c) - 1, c])
    return con, [d.date().isoformat() for d in dates]


def _row(sid="2330", label="進場候選", close=100.0):
    return {"stock_id": sid, "final_label": label, "close": close}


def test_record_only_entry_candidates_and_skip_held(tmp_path):
    con, days = _db(tmp_path, [100.0] * 3)
    rows = [_row("2330"), _row("2317", label="續強觀察"), _row("2454")]
    assert nt.record_candidates(con, rows, days[0], held={"2454"}) == 1
    assert nt.record_candidates(con, rows, days[0]) == 1              # 2330 已存在跳過，2454 這次沒持有
    got = con.execute("SELECT strategy, stock_id FROM recommendations ORDER BY stock_id").fetchall()
    assert got == [("逆轟", "2330"), ("逆轟", "2454")]


def test_holding_then_stop_hit_today(tmp_path):
    con, days = _db(tmp_path, [100, 100, 102, 96, 93.9], opens=[100, 100, 100, 100, 100])
    nt.record_candidates(con, [_row()], days[0])
    p = nt.positions(con, days[3])["2330"]
    assert p["state"] == "持有中" and p["entry"] == 100 and p["hit"] is None and p["hold"] == 3
    assert p["stop"] == pytest.approx(94.0) and p["trail"] == pytest.approx(102 * 0.8)
    p = nt.positions(con, days[4])["2330"]
    assert p["hit"] == "停損"


def test_exit_from_earlier_day_not_listed(tmp_path):
    con, days = _db(tmp_path, [100, 100, 90, 95], opens=[100, 100, 100, 100])
    nt.record_candidates(con, [_row()], days[0])
    assert nt.positions(con, days[2])["2330"]["hit"] == "停損"
    assert nt.positions(con, days[3]) == {}


def test_trailing_from_peak(tmp_path):
    con, days = _db(tmp_path, [100, 100, 150, 119.9], opens=[100] * 4)
    nt.record_candidates(con, [_row()], days[0])
    assert nt.positions(con, days[3])["2330"]["hit"] == "回落"


def test_max_hold_60_days(tmp_path):
    con, days = _db(tmp_path, [100.0] * 62)
    nt.record_candidates(con, [_row()], days[0])
    assert nt.positions(con, days[60])["2330"]["hit"] == "到期"
    assert nt.positions(con, days[59])["2330"]["state"] == "持有中"


def test_waiting_entry_when_no_next_day(tmp_path):
    con, days = _db(tmp_path, [100.0])
    nt.record_candidates(con, [_row()], days[0])
    assert nt.positions(con, days[0])["2330"]["state"] == "等進場"


def test_one_word_limit_up_entry_skipped(tmp_path):
    con, days = _db(tmp_path, [100.0, 110.0], opens=[100.0, 110.0])
    con.execute("UPDATE daily_prices SET high=close, low=close WHERE date=?", [days[1]])
    nt.record_candidates(con, [_row()], days[0])
    assert nt.positions(con, days[1]) == {}


def test_signal_while_holding_not_a_new_position(tmp_path):
    con, days = _db(tmp_path, [100, 100, 101, 102, 103], opens=[100] * 5)
    nt.record_candidates(con, [_row()], days[0])
    con.execute("INSERT INTO recommendations (strategy, stock_id, signal_date) VALUES ('逆轟', '2330', ?)", [days[2]])
    p = nt.positions(con, days[4])["2330"]
    assert p["signal_date"] == days[0]


def test_page_positions_section():
    from datetime import date
    from export.momentum_generator import _positions_html, _waiting_html
    pos = {"2330": {"state": "持有中", "hit": None, "entry_date": date(2026, 12, 1), "entry": 100.0, "close": 105.0,
                    "peak": 106.0, "hold": 5, "stop": 94.0, "trail": 84.8, "signal_date": "2026-11-28"},
           "2454": {"state": "等進場", "signal_date": "2026-12-08"}}
    html = _positions_html(pos, {"2330": "台積電"}, {"n": 3, "mean_r": -0.5, "win_rate": 1 / 3})
    assert "2330 台積電" in html and "94.00" in html and "84.80" in html
    assert "等隔天開盤進場" in _waiting_html(pos, {}) and "2454" not in html and _waiting_html({}, {}) == ""
    assert "實盤已出場 3 筆，平均 −0.50R，勝率 33%；另有 1 檔持有中，還沒算進去" in html
    assert "目前沒有持有中的逆轟訊號" in _positions_html({}, {}, None)
    assert "實盤還沒有出場紀錄" in _positions_html({}, {}, None)


def test_main_records_only_at_close_and_passes_positions(tmp_path, monkeypatch):
    import inspect
    import main
    src = inspect.getsource(main.run)
    assert "positions=nigong_pos" in src and "if not realtime:      # 收盤那輪才記訊號" in src
    con, days = _db(tmp_path, [100.0, 100.0, 101.0], opens=[100.0] * 3)
    con.close()
    monkeypatch.setattr(main, "NIGONG_DB_PATH", str(tmp_path / "t.db"))
    assert main._nigong_record([_row()], days[0], {}) == 1
    pos, score = main._nigong_positions(days[2])
    assert pos["2330"]["state"] == "持有中" and score["n"] == 0
    assert main._nigong_record([_row()], days[2], pos) == 0           # 持有中不重複記


def test_main_positions_failure_returns_empty(tmp_path, monkeypatch):
    import main
    monkeypatch.setattr(main, "NIGONG_DB_PATH", str(tmp_path / "nope" / "x.db"))
    assert main._nigong_positions("2026-12-08") == ({}, None)


def test_exit_day_evidence_says_exit_and_name_fallback():
    from datetime import date
    from export.momentum_generator import _exit_evidence, _positions_html
    p = {"state": "出場", "hit": "停損", "entry_date": date(2026, 12, 1), "entry": 100.0, "close": 93.0,
         "peak": 100.0, "hold": 3, "stop": 94.0, "trail": 80.0, "signal_date": "2026-11-28", "stock_name": "台積電"}
    assert _exit_evidence(p)[0] == ("出場：12/01 進場 100.00", True)
    assert "2330 台積電" in _positions_html({"2330": p}, {}, None)


@pytest.mark.parametrize("entry,peak,edge,reason", [
    (10., 10., 940, "停損"), (7.5, 9.2, 736, "回落"),
])
@pytest.mark.parametrize("offset", [-1, 0, 1])
def test_positions_inclusive_exit_at_one_cent_boundary(tmp_path, entry, peak, edge, reason, offset):
    con, days = _db(tmp_path, [entry, entry, peak, (edge + offset) / 100])
    with con:
        nt.record_candidates(con, [_row(close=entry)], days[0])
        today = nt.positions(con, days[-1])["2330"]
        assert today["hit"] == (reason if offset <= 0 else None)


def test_positions_stop_first_even_on_day_60(tmp_path):
    con, days = _db(tmp_path, [10.] * 59 + [12., 9.40])
    with con:
        nt.record_candidates(con, [_row(close=10.)], days[0])
        assert nt.positions(con, days[60])["2330"]["hit"] == "停損"


def test_positions_still_skips_flat_rise_below_estimated_limit(tmp_path):
    con, days = _db(tmp_path, [6.70, 7.36], sid="9105", start="2026-05-22")
    with con:
        con.execute("UPDATE daily_prices SET high=close, low=close WHERE date=?", [days[1]])
        nt.record_candidates(con, [_row("9105", close=6.70)], days[0])
        assert nt.positions(con, days[1]) == {}


def _open(close, stop, trail, **kw):
    return {"state": "持有中", "hit": None, "entry": 100.0, "close": close, "peak": 100.0, "hold": 5, "stop": stop,
            "trail": trail, "signal_date": "2026-12-01", **kw}


def test_positions_show_the_higher_exit_line_nearest_first_and_exits_on_top():
    """2026-12-30 Cody：兩條出場線只列較高的；今天出場的在最上面，其餘離出場價近的在前，等進場的另列一行。"""
    from bs4 import BeautifulSoup
    from export.momentum_generator import _positions_html, _waiting_html
    pos = {"1111": _open(150.0, 94.0, 130.0), "2222": _open(95.0, 94.0, 80.0),
           "3333": _open(93.0, 94.0, 80.0, state="出場", hit="停損"), "4444": {"state": "等進場", "signal_date": "2026-12-08"}}
    soup = BeautifulSoup(_positions_html(pos, {"4444": "<b>等"}, None), "html.parser")
    rows = [[td.get_text() for td in tr.find_all("td")] for tr in soup.select("tbody tr")]
    assert [r[0][:4] for r in rows] == ["3333", "2222", "1111"]
    assert "今天出場：停損" in rows[0][0] and rows[0][4] == "已出場"
    assert rows[1][3].startswith("停損 6%94.00") and rows[2][3].startswith("回落 20%130.00")
    assert (rows[1][4], rows[2][4]) == ("−1.1%", "−13.3%")
    assert soup.select("tbody tr")[2].find_all("td")[3]["title"] == "停損 94.00、回落線 130.00"      # 沒列的那條仍查得到
    assert "4444 <b>等" in BeautifulSoup(_waiting_html(pos, {"4444": "<b>等"}), "html.parser").get_text() and "另有 2 檔持有中" in soup.select_one(".lead").get_text()


def test_time_exit_does_not_claim_a_price_was_hit():
    """滿 60 天出場時收盤還高過兩條線，不可以寫出場價（2026-12-30 情境檢查）。"""
    from export.momentum_generator import _positions_html
    html = _positions_html({"1111": _open(150.0, 94.0, 130.0, state="出場", hit="到期", hold=60)}, {}, None)
    assert ">滿 60 天<" in html and ">130.00" not in html and "今天出場：到期" in html and "今天出場 1 檔" in html


def test_only_waiting_signals_still_shows_empty_message():
    from export.momentum_generator import _positions_html
    html = _positions_html({"4444": {"state": "等進場", "signal_date": "2026-12-08"}}, {}, None)
    assert "目前沒有持有中的逆轟訊號" in html and "<table" not in html
