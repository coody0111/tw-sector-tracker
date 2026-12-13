from datetime import date, datetime

import duckdb

from storage import branch_ranges as br


def _con():
    con = duckdb.connect(":memory:")
    br.ensure_table(con)
    return con


def test_save_and_load_roundtrip():
    con = _con()
    rows = [{"side": "buy", "rank": 1, "broker": "美商高盛", "buy": 1151, "sell": 481, "net": 670}]
    br.save_range(con, "7717", date(2026, 11, 7), date(2026, 12, 2), rows, datetime(2026, 12, 7, 17))
    assert br.has_range(con, "7717", date(2026, 11, 7), date(2026, 12, 2))
    df = br.load(con, ["7717"])
    assert df.iloc[0]["broker"] == "美商高盛" and df.iloc[0]["net"] == 670


def test_empty_result_is_remembered_not_refetched():
    con = _con()
    br.save_range(con, "8183", date(2026, 12, 4), date(2026, 12, 4), [], datetime(2026, 12, 7, 17))
    assert br.has_range(con, "8183", date(2026, 12, 4), date(2026, 12, 4))
    assert br.load(con, ["8183"]).query("side != 'none'").empty


def test_save_same_range_replaces():
    con = _con()
    a = [{"side": "buy", "rank": 1, "broker": "A", "buy": 2, "sell": 1, "net": 1}]
    br.save_range(con, "1", date(2026, 1, 1), date(2026, 1, 2), a, datetime(2026, 1, 2))
    br.save_range(con, "1", date(2026, 1, 1), date(2026, 1, 2), a, datetime(2026, 1, 3))
    assert len(br.load(con, ["1"])) == 1


def test_init_db_creates_branch_ranges(tmp_path, monkeypatch):
    import screener.database as db_mod

    path = str(tmp_path / "s.duckdb")
    monkeypatch.setattr(db_mod, "DB_PATH", path)
    db_mod.init_db()
    con = duckdb.connect(path)
    assert con.execute("SELECT count(*) FROM branch_ranges").fetchone() == (0,)
    con.close()
