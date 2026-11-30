"""docs/stocks/ 產生與「同一組資料日期不重寫」（export/stock_chips_data.py）。"""
import json

import duckdb
import pandas as pd
import pytest

import export.stock_chips_data as scd


def _seed(db, days=30):
    con = duckdb.connect(str(db))
    con.execute("CREATE TABLE daily_prices (stock_id VARCHAR, date DATE, close DOUBLE, volume BIGINT, change_pct DOUBLE)")
    con.execute("CREATE TABLE institutional (stock_id VARCHAR, date DATE, foreign_net BIGINT, trust_net BIGINT, "
                "dealer_net BIGINT, total_net BIGINT)")
    con.execute("CREATE TABLE margin (stock_id VARCHAR, date DATE, margin_balance BIGINT, margin_change BIGINT, "
                "short_balance BIGINT, short_change BIGINT)")
    con.execute("CREATE TABLE foreign_holdings (stock_id VARCHAR, date DATE, foreign_pct DOUBLE)")
    con.execute("CREATE TABLE shareholder (stock_id VARCHAR, date DATE, lv12_15_pct DOUBLE, lv15_pct DOUBLE, "
                "lv12_15_cnt INTEGER, total_shares BIGINT)")
    con.execute("CREATE TABLE insider_holdings (stock_id VARCHAR, report_date DATE, company_shares BIGINT, "
                "company_chg BIGINT, company_pledge_pct DOUBLE, major_holder_shares BIGINT, major_holder_chg BIGINT, "
                "major_holder_pledge_pct DOUBLE)")
    for d in pd.bdate_range(end="2026-11-27", periods=days).date:
        for sid, close in (("2345", 1600.0), ("3596", 150.0)):
            con.execute("INSERT INTO daily_prices VALUES (?, ?, ?, 5000, 1.0)", [sid, d, close])
            con.execute("INSERT INTO institutional VALUES (?, ?, -100000, 50000, 0, -50000)", [sid, d])
            con.execute("INSERT INTO margin VALUES (?, ?, 2800, 0, 6, 0)", [sid, d])
            con.execute("INSERT INTO foreign_holdings VALUES (?, ?, 55.0)", [sid, d])
    for i, d in enumerate(pd.date_range(end="2026-11-27", periods=6, freq="7D").date):
        for sid in ("2345", "3596"):
            con.execute("INSERT INTO shareholder VALUES (?, ?, ?, 58.0, 210, 561117897)", [sid, d, 70.0 + i * 0.2])
    con.close()


@pytest.fixture
def env(tmp_path):
    db = tmp_path / "screener.db"
    _seed(db)
    uni = tmp_path / "stock_universe.csv"
    pd.DataFrame({"stock_id": ["2345", "3596"], "stock_name": ["智邦", "智易"], "exchange": ["TWSE", "TWSE"],
                  "meta_sector": ["網通設備", "網通設備"], "sub_sector": ["", ""], "note": ["", ""]}
                 ).to_csv(uni, index=False, encoding="utf-8-sig")
    out = tmp_path / "stocks"
    kw = dict(db_path=db, universe_path=uni, events_path=tmp_path / "no_events.csv", out_dir=out)
    return db, uni, out, kw


def _read(path):
    return json.loads(path.read_text(encoding="utf-8"), parse_constant=lambda c: pytest.fail(f"JSON 有 {c}"))


def test_publish_writes_stock_sector_and_meta(env):
    db, uni, out, kw = env
    assert scd.publish(**kw) is True
    p = _read(out / "2345.json")
    assert p["name"] == "智邦" and p["sector"] == "網通設備"
    assert p["inst"]["days"][-1] == {"date": "2026-11-27", "foreign": -100, "trust": 50, "dealer": 0}   # 股 → 張
    assert p["summary"]["w4"] == 0.8
    sectors = _read(out / "_sectors.json")
    assert sorted(r["stock_id"] for r in sectors["網通設備"]) == ["2345", "3596"]
    meta = _read(out / "_meta.json")
    assert meta["key"] == {"price": "2026-11-27:2", "inst": "2026-11-27:2", "margin": "2026-11-27:2",
                           "foreign": "2026-11-27:2", "shareholder": "2026-11-27:2"} and meta["count"] == 2


def test_publish_skips_same_key_and_reruns_on_new_data(env):
    db, uni, out, kw = env
    assert scd.publish(**kw) is True
    assert scd.publish(**kw) is False
    con = duckdb.connect(str(db))
    con.execute("INSERT INTO institutional VALUES ('2345', '2026-11-30', 1000, 1000, 0, 2000)")
    con.close()
    assert scd.publish(**kw) is True
    assert _read(out / "_meta.json")["key"]["inst"] == "2026-11-30:1"


def test_late_market_same_day_triggers_rerun(env):
    """上市、上櫃同一天分開到：日期不變但筆數變了也要重產（2026-11-30 Debugger 🔴，融資先到上櫃）。"""
    db, uni, out, kw = env
    con = duckdb.connect(str(db))
    con.execute("INSERT INTO margin VALUES ('2345', '2026-11-30', 2900, 100, 6, 0)")       # 先到一個市場
    con.close()
    assert scd.publish(**kw) is True
    assert _read(out / "2345.json")["margin"]["date"] == "2026-11-30"
    assert _read(out / "3596.json")["margin"]["date"] == "2026-11-27"
    con = duckdb.connect(str(db))
    con.execute("INSERT INTO margin VALUES ('3596', '2026-11-30', 2900, 100, 6, 0)")       # 另一個市場晚到
    con.close()
    assert scd.publish(**kw) is True
    assert _read(out / "3596.json")["margin"]["date"] == "2026-11-30"


def test_foreign_holdings_in_key(env):
    db, uni, out, kw = env
    assert scd.publish(**kw) is True
    con = duckdb.connect(str(db))
    con.execute("INSERT INTO foreign_holdings VALUES ('2345', '2026-11-30', 56.0)")
    con.close()
    assert scd.publish(**kw) is True


def test_force_rewrites(env):
    db, uni, out, kw = env
    scd.publish(**kw)
    assert scd.publish(**kw, force=True) is True


def test_removed_stock_file_is_deleted(env):
    db, uni, out, kw = env
    scd.publish(**kw)
    pd.DataFrame({"stock_id": ["2345"], "stock_name": ["智邦"], "exchange": ["TWSE"], "meta_sector": ["網通設備"],
                  "sub_sector": [""], "note": [""]}).to_csv(uni, index=False, encoding="utf-8-sig")
    scd.publish(**kw, force=True)
    assert not (out / "3596.json").exists()
    assert (out / "_sectors.json").exists() and (out / "_meta.json").exists()


def test_unsafe_stock_id_skipped(env):
    db, uni, out, kw = env
    pd.DataFrame({"stock_id": ["../x", "2345"], "stock_name": ["壞", "智邦"], "exchange": ["TWSE", "TWSE"],
                  "meta_sector": ["網通設備", "網通設備"], "sub_sector": ["", ""], "note": ["", ""]}
                 ).to_csv(uni, index=False, encoding="utf-8-sig")
    scd.publish(**kw)
    assert sorted(f.name for f in out.iterdir()) == ["2345.json", "_meta.json", "_sectors.json"]
