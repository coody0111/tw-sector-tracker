"""docs/stocks/ 產生與「同一組資料日期不重寫」（export/stock_chips_data.py）。"""
import json
from datetime import date, timedelta

import duckdb
import pandas as pd
import pytest

import export.stock_chips_data as scd


def _seed(db, days=30):
    con = duckdb.connect(str(db))
    con.execute("CREATE TABLE daily_prices (stock_id VARCHAR, date DATE, open DOUBLE, high DOUBLE, low DOUBLE, "
                "close DOUBLE, volume BIGINT, change_pct DOUBLE)")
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
            con.execute("INSERT INTO daily_prices VALUES (?, ?, ?, ?, ?, ?, 5000, 1.0)",
                        [sid, d, close - 1, close + 2, close - 2, close])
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
    assert len(meta["key"].pop("classification_sha256")) == 64
    assert meta["key"] == {"price": "2026-11-27:2", "inst": "2026-11-27:2", "margin": "2026-11-27:2",
                           "foreign": "2026-11-27:2", "shareholder": "2026-11-27:2",
                           "branch": None} and meta["count"] == 2   # 沒有 branch_ranges 表


def test_publish_skips_same_key_and_reruns_on_new_data(env):
    db, uni, out, kw = env
    assert scd.publish(**kw) is True
    assert scd.publish(**kw) is False
    con = duckdb.connect(str(db))
    con.execute("INSERT INTO institutional VALUES ('2345', '2026-11-30', 1000, 1000, 0, 2000)")
    con.close()
    assert scd.publish(**kw) is True
    assert _read(out / "_meta.json")["key"]["inst"] == "2026-11-30:1"


def test_stock_json_has_12m_ohlcv(env):
    db, _, out, kw = env
    days = pd.bdate_range(end="2026-11-27", periods=300).date
    con = duckdb.connect(str(db))
    con.execute("DELETE FROM daily_prices")
    con.executemany("INSERT INTO daily_prices VALUES (?, ?, 101, 106, 97, 104, 5000, 1.0)",
                    [("2345", day) for day in reversed(days)] +
                    [("3596", day) for day in reversed(days[-100:])])
    # The price horizon follows the latest price day, even after a newer chip date arrives.
    con.execute("INSERT INTO institutional VALUES ('2345', '2026-12-01', 1000, 1000, 0, 2000)")
    con.close()

    assert scd.publish(**kw)
    full = _read(out / "2345.json")["ohlcv"]
    short = _read(out / "3596.json")["ohlcv"]
    assert [row[0] for row in full] == [d.isoformat() for d in days if d >= date(2025, 11, 27)]
    assert full[-1] == ["2026-11-27", 101, 106, 97, 104, 5000]
    assert [row[0] for row in short] == [d.isoformat() for d in days[-100:]]


def test_publish_upgrades_existing_snapshot_once_even_with_same_data_dates(env):
    _, _, out, kw = env
    assert scd.publish(**kw)
    meta_path = out / "_meta.json"
    meta = _read(meta_path)
    meta["v"] = 2
    meta_path.write_text(json.dumps(meta), encoding="utf-8")
    stock_path = out / "2345.json"
    stock_path.write_text('{"v":2}', encoding="utf-8")

    assert scd.publish(**kw)
    payload = _read(stock_path)
    assert payload["v"] == _read(meta_path)["v"] == scd.SCHEMA_VERSION == 9
    assert payload["adj_missing"] and payload["ohlcv"] and not payload["events"]
    assert payload["wk"][-1] == ["2026-11-23", 1599, 1602, 1598, 1600, 25000]
    assert payload["mo"][-1] == ["2026-11-02", 1599, 1602, 1598, 1600, 100000]
    assert scd.publish(**kw) is False


def test_week_and_month_use_adjusted_ohlc_and_unchanged_daily_bars(env):
    db, _, out, kw = env
    with duckdb.connect(str(db)) as con:
        con.execute("DELETE FROM daily_prices WHERE stock_id='2345'")
        con.execute("""INSERT INTO daily_prices VALUES
            ('2345','2026-11-24',100,110,90,100,25,0),
            ('2345','2026-11-25',50,52,48,50,30,0),
            ('2345','2026-11-27',100,103,97,102,35,2)""")
    kw["events_path"].write_text(
        "stock_id,date,pre_close,ref,base,src\n"
        "2345,2025-11-26,5,4,4,除權息\n"
        "2345,2026-11-27,50,100,100,減資\n"
        "2345,2026-11-25,100,40,50,除權息\n"
        "2345,2026-11-30,102,1,1,變更面額\n"
        "3596,2026-11-03,150,148,,上櫃除權息\n"
        "3596,2026-11-26,150,75,75,變更面額\n", encoding="utf-8")
    assert scd.publish(**kw)
    p = _read(out / "2345.json")
    assert not p.get("adj_missing")
    assert p["wk"] == p["mo"] == [["2026-11-24", 100, 110, 90, 102, 90]]
    assert p["ohlcv"][1] == ["2026-11-25", 50, 52, 48, 50, 30]
    assert p["events"] == [["2026-11-25", "除", "除權息", 100, 40, 50],
                           ["2026-11-27", "減", "減資", 50, 100, 100]]
    other = _read(out / "3596.json")
    assert other["events"] == [["2026-11-03", "除", "上櫃除權息", 150, 148, 148],
                               ["2026-11-26", "面", "變更面額", 150, 75, 75]]


def test_event_table_arrives_or_disappears_without_new_prices(env):
    _, _, out, kw = env
    assert scd.publish(**kw)
    kw["events_path"].write_text("stock_id,date,pre_close,ref,src\n2345,2026-11-25,1600,800,除權息\n",
                                 encoding="utf-8")
    assert scd.publish(**kw)
    p = _read(out / "2345.json")
    assert p["wk"][-1] == ["2026-11-23", 799.5, 1602, 799, 1600, 25000]
    assert p["events"] == [["2026-11-25", "除", "除權息", 1600, 800, 800]]
    assert not scd.publish(**kw)
    kw["events_path"].unlink()
    assert scd.publish(**kw)
    assert _read(out / "2345.json")["adj_missing"]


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


# ── 強勢股分點（規格 2026-12-07-branch-exit.md）────────────────────────────
STRONG = [100] * 100 + [90, 85, 80] + [80 + 5.4 * i for i in range(1, 16)] + [150, 140, 130]
BR = lambda side, rank, broker, b, s: {"side": side, "rank": rank, "broker": broker, "buy": b, "sell": s,  # noqa: E731
                                       "net": b - s if side == "buy" else -(s - b)}


def _make_strong(db, periods_to_save=("base", "rally", "after")):
    """把 2345 的行情換成強勢股走勢，並存指定幾段的分點。回傳 swing。"""
    from datetime import datetime

    from processors.branch_exit import find_swing
    from storage import branch_ranges as br
    con = duckdb.connect(str(db))
    con.execute("DELETE FROM daily_prices WHERE stock_id = '2345'")
    days = pd.bdate_range(end="2026-11-27", periods=len(STRONG)).date
    for d, c in zip(days, STRONG):
        con.execute("INSERT INTO daily_prices VALUES ('2345', ?, ?, ?, ?, ?, 5000, 1.0)",
                    [d, c, c * 1.01, c * 0.99, c])
    px = con.execute("SELECT date, high, low, close, volume FROM daily_prices WHERE stock_id = '2345'").df()
    px["date"] = pd.to_datetime(px["date"]).dt.date
    swing = find_swing(px)
    br.ensure_table(con)
    rows = {"base": [BR("buy", 1, "A", 30, 0)], "rally": [BR("buy", 1, "A", 50, 0), BR("buy", 2, "B", 40, 0)],
            "after": [BR("sell", 1, "A", 0, 70)]}
    for k in periods_to_save:
        br.save_range(con, "2345", *swing["periods"][k], rows[k], datetime(2026, 11, 27, 17))
    con.close()
    return swing


def test_strong_stock_json_has_branch(env):
    db, _, out, kw = env
    swing = _make_strong(db)
    assert scd.publish(**kw) is True
    payload = _read(out / "2345.json")
    assert payload["v"] == scd.SCHEMA_VERSION
    assert len(payload["ohlcv"]) == len(STRONG)
    b = payload["branch"]
    assert b["periods"]["rally"][1] == str(swing["high_date"])
    assert [(r["broker"], r["status"]) for r in b["bottom"]] == [("A", "離場")]          # 30+50=80，賣 70
    assert {r["broker"]: r["status"] for r in b["pushers"]} == {"A": "離場", "B": "進出不大"}
    assert "branch" not in _read(out / "3596.json")                                    # 不是強勢股


def test_strong_stock_missing_period_shows_error(env):
    db, _, out, kw = env
    _make_strong(db, periods_to_save=("base", "rally"))
    scd.publish(**kw)
    assert _read(out / "2345.json")["branch"]["error"] == "分點資料暫時抓不到"


def test_old_db_without_branch_table_still_publishes(env):
    db, _, out, kw = env
    _make_strong(db, periods_to_save=())
    con = duckdb.connect(str(db))
    con.execute("DROP TABLE branch_ranges")
    con.close()
    assert scd.publish(**kw) is True
    assert _read(out / "2345.json")["branch"]["error"] == "分點資料暫時抓不到"
    assert "branch" not in _read(out / "3596.json")


def test_new_branch_fetch_triggers_rerun(env):
    from datetime import datetime

    from storage import branch_ranges as br
    db, _, _, kw = env
    _make_strong(db)
    assert scd.publish(**kw) is True
    assert scd.publish(**kw) is False
    con = duckdb.connect(str(db))
    br.save_range(con, "2345", pd.Timestamp("2026-11-28").date(), pd.Timestamp("2026-11-28").date(), [],
                  datetime(2026, 11, 28, 17))
    con.close()
    assert scd.publish(**kw) is True                                                    # 新抓一段分點就重產


def test_week_month_carry_warmup_closes_for_macd(env):
    """12-18 Debugger 🔴：週／月 K 只帶 1 年，MACD 暖機不夠（950 檔有 59 檔 MACD 線正負號反了）。
    畫面仍只顯示 1 年，另外帶前幾年的週／月還原收盤（wk_warm／mo_warm）只給 MACD 暖機（Cody 12-18 選）。
    第一根要是完整的一週／一月（12-18 Debugger 🟡2）。"""
    from processors.kline_periods import period_bars
    db, _, out, kw = env
    days = pd.bdate_range(end="2026-11-27", periods=2200).date      # 約 8.4 年
    with duckdb.connect(str(db)) as con:
        con.execute("DELETE FROM daily_prices")
        con.executemany("INSERT INTO daily_prices VALUES ('2345', ?, ?, ?, ?, ?, 1000, 0)",
                        [(d, 100 + i % 17, 110 + i % 17, 90 + i % 17, 101 + i % 13) for i, d in enumerate(days)])
    kw["events_path"].write_text("stock_id,date,pre_close,ref,base,src\n2345,2024-06-03,120,60,60,除權息\n",
                                 encoding="utf-8")
    assert scd.publish(**kw)
    p = _read(out / "2345.json")
    cutoff = date(2025, 11, 27)
    shown_days = [r[0] for r in p["ohlcv"]]
    assert shown_days[0] >= cutoff.isoformat()                         # 日 K 一樣只 1 年
    first_wk = date.fromisoformat(p["wk"][0][0])
    first_mo = date.fromisoformat(p["mo"][0][0])
    assert first_wk.weekday() == 0 and first_wk >= cutoff              # 2025-12-01 週一，整週
    assert (first_mo.year, first_mo.month, first_mo >= cutoff) == (2025, 12, True)
    # 暖機＋顯示 ＝ 從 WARMUP_YEARS 年前起的完整週／月還原收盤（因子照事件表算）
    month1 = date(2026 - scd.WARMUP_YEARS, 11, 1)                     # 暖機從 N 年前那個月 1 號所在的週一起
    start = month1 - timedelta(days=month1.weekday())
    used = [d for d in days if d >= start]
    rows = [(d, 100 + i % 17, 110 + i % 17, 90 + i % 17, 101 + i % 13, 1000)
            for i, d in enumerate(days) if d >= start]
    factors = [0.5 if d < date(2024, 6, 3) else 1.0 for d in used]
    wk, mo = period_bars(rows, factors)
    assert p["wk_warm"] + [r[4] for r in p["wk"]] == pytest.approx([r[4] for r in wk], abs=1e-4)
    assert p["mo_warm"] + [r[4] for r in p["mo"]] == pytest.approx(
        [r[4] for r in mo if r[0] >= month1.isoformat()], abs=1e-4)
    assert len(p["wk_warm"]) > 250 and len(p["mo_warm"]) > 55
    assert p["wk"] == [r for r in wk if date.fromisoformat(r[0]) >= first_wk]


def test_short_history_keeps_first_partial_period_and_no_warmup(env):
    """上市不到 1 年：第一根就是第一個交易日（不砍），沒有暖機資料。"""
    _, _, out, kw = env
    assert scd.publish(**kw)
    p = _read(out / "2345.json")
    assert p["wk_warm"] == [] and p["mo_warm"] == []
    assert p["wk"][0][0] == p["ohlcv"][0][0]


def test_publish_keeps_emerging_json_in_same_folder(env):
    """興櫃 json 跟上市櫃放同一個資料夾（2026-12-18）：上市櫃清舊檔不能把興櫃的刪掉
    （興櫃那邊資料沒變就不重產，刪了就一直不見）。不在股票池、也不是興櫃的才刪。"""
    db, uni, out, kw = env
    out.mkdir()
    (out / "4573.json").write_text('{"market":"emerging","stock_id":"4573"}', encoding="utf-8")
    (out / "_emerging.json").write_text("[]", encoding="utf-8")
    (out / "1111.json").write_text('{"stock_id":"1111"}', encoding="utf-8")         # 下市的上市櫃股
    assert scd.publish(**kw)
    assert (out / "4573.json").exists() and (out / "_emerging.json").exists()
    assert not (out / "1111.json").exists()


def test_reclassify_same_day_refreshes_index_without_duplicating_peers(env):
    _, uni, out, kw = env
    assert scd.publish(**kw)
    df = pd.read_csv(uni, dtype=str)
    df.loc[0, "meta_sector"] = "衛星通訊"
    df.to_csv(uni, index=False)
    assert scd.publish(**kw)
    peers = _read(out / "_sectors.json")
    second = uni.with_name("sector_secondary.csv")
    second.write_text("stock_id,meta_sector,reason\n2345,網通設備,網路產品\n", encoding="utf-8")
    assert scd.publish(**kw)
    assert not scd.publish(**kw)
    p = _read(out / "2345.json")
    assert p["sector"] == "衛星通訊" and p["secondary"] == ["網通設備"]
    new = _read(out / "_sectors.json")
    assert new["衛星通訊"][0].pop("secondary") == ["網通設備"]
    assert peers == new and len(new["網通設備"]) == 1
    second.unlink()
    assert scd.publish(**kw) and "secondary" not in _read(out / "2345.json")


def test_kell_full_history_uses_base_missing_events_and_stale(env):
    db, _, out, kw = env
    with duckdb.connect(str(db)) as con:
        con.execute("DELETE FROM daily_prices")
        days = pd.bdate_range(end="2026-11-27", periods=400).date
        con.executemany("INSERT INTO daily_prices VALUES ('2345', ?, ?, ?, ?, ?, 900, 0)",
                        [(d, x, x, x, x) for i,d in enumerate(days)
                         for x in [140 if i<150 else 100 if i<390 else 50]])
        con.execute("INSERT INTO daily_prices VALUES ('3596','2026-11-26',10,10,10,10,NULL,0)")
    assert scd.publish(**kw)
    assert not _read(out / '2345.json').get('kell')
    kw['events_path'].write_text("stock_id,date,pre_close,ref,base,src\n"
                                 f"2345,{days[390]},100,44,50,減資\n", encoding="utf-8")
    assert scd.publish(**kw)
    p = _read(out / '2345.json')
    assert not _read(out / '3596.json').get('kell')
    assert p['kell']['date'] == '2026-11-27'
    adj = pd.Series([70.]*150+[50.]*250)
    expected = adj.ewm(span=20,adjust=False).mean().to_numpy()
    expected[:390] *= 2
    assert [v[1] for v in p['kell']['ema']] == pytest.approx(expected[-len(p['ohlcv']):],abs=.000051)
    assert not any(d==str(days[390]) for d,label in p['kell']['stages'])


def test_close_scan_snapshot(env):
    db, _, out, kw = env
    day = date(2026, 11, 27)
    kw["events_path"].write_text("stock_id,date,pre_close,ref,base,src\n2345,2026-11-27,1600,1500,1550,除權息\n", encoding="utf-8")
    with duckdb.connect(str(db)) as con:
        con.execute("UPDATE daily_prices SET volume=15001 WHERE date=?", [day])
    assert scd.publish(**kw, scan_day=day, index=dict(date=day, change_pct=-1))
    later = day + timedelta(days=3)
    assert scd.read_scan(later, False) is None
    snapshot = scd.read_scan(later, True)
    row = next(r for r in snapshot["rows"] if r["stock_id"] == "2345")
    assert row["change_pct"] == 3.23
    assert row["patterns"] == ["爆量", "跳空", "強勢"]
    assert row["notes"] == ["資料未滿 52 週"]
    assert "scan" not in _read(out / "2345.json")["kell"]
    with duckdb.connect(str(db)) as con:
        con.execute("INSERT INTO daily_prices VALUES ('2345', ?, 10,10,10,10,500,0)", [later])
        events = scd._read_events(kw["events_path"].read_bytes(), str(day))
        calendar = [r[0] for r in con.execute(
            "SELECT DISTINCT date FROM daily_prices WHERE date <= ? ORDER BY date", [day]).fetchall()]
        context = calendar, {"2345": {day: (1500, 1550)}}, -1
        result = scd._ohlcv_by_stock(con, str(day), events, ["2345"], context)
        kell = result["2345"]["kell"]
        scan = kell.pop("scan")
        assert scan == {k: row[k] for k in scan}
        written = _read(out / "2345.json")["kell"]
        assert written.pop("plan")["items"]                  # 交易計畫另有測試
        assert kell == written


def test_scan_snapshot_null_is_unavailable(env, monkeypatch):
    _, _, out, _ = env
    monkeypatch.setattr(scd, "OUT_DIR", out)
    out.mkdir(exist_ok=True)
    (out / "_kell.json").write_text("null")
    assert scd.read_scan(date(2026, 12, 23), True) is None

@pytest.mark.parametrize("base", [None, float("nan"), 182.5])
def test_event_basis_fallback(base):
    from types import SimpleNamespace
    event = SimpleNamespace(ref=173.9)
    if base is not None:
        event.base = base
    assert scd._event_prices(event) == (173.9, 173.9 if pd.isna(base) else base)


def _rows(day, n=300, start=30000.0):
    return [{"date": d.date(), "close": start - i * 10} for i, d in enumerate(pd.bdate_range(end=day, periods=n))]


def _plan_env(env, tmp_path):
    db, uni, out, kw = env
    db.unlink()
    _seed(db, days=60)
    events = tmp_path / "events.csv"
    events.write_text("stock_id,date,pre_close,ref,src\n9999,2026-01-05,10,9,除權息\n", encoding="utf-8")
    return db, out, dict(kw, events_path=events)


def test_plan_items_follow_kell_order(env, tmp_path):
    db, out, kw = _plan_env(env, tmp_path)
    assert scd.publish(**kw, market_history=_rows)
    plan = _read(out / "2345.json")["kell"]["plan"]
    assert [i[0] for i in plan["items"]] == ["大盤", "領導股", "階段", "延伸", "型態與關鍵價", "停損距離"]
    assert plan["items"][0][1] == "不符合" and plan["total_cap"] == 30
    assert plan["items"][1][1] == "—" and "不到 3 檔" in plan["items"][1][2]
    assert plan["pivot"] is None and plan["block"]


def test_missing_taiex_shows_dash_and_retries_next_round(env, tmp_path):
    db, out, kw = _plan_env(env, tmp_path)
    assert scd.publish(**kw, market_history=lambda day: None)
    plan = _read(out / "2345.json")["kell"]["plan"]
    assert plan["items"][0] == ["大盤", "—", "加權資料不足"] and plan["total_cap"] is None
    assert scd.publish(**kw, market_history=_rows) is True          # 資料日沒變也要重試
    assert _read(out / "2345.json")["kell"]["plan"]["total_cap"] == 30
    calls = []
    assert scd.publish(**kw, market_history=calls.append) is False and calls == []


def test_missing_events_has_no_plan(env):
    db, uni, out, kw = env
    assert scd.publish(**kw, market_history=_rows)
    assert _read(out / "2345.json").get("kell") is None


@pytest.mark.parametrize("day,month,report,want", [
    ("2026-11-27", "2026-10-01", "2026-11-10", ("2026-10", 41.5)), ("2026-11-27", "2026-10-01", None, ("2026-10", 41.5)),
    ("2026-11-27", "2026-09-01", None, None), ("2026-11-05", "2026-09-01", None, ("2026-09", 41.5)),
    ("2026-11-05", "2026-10-01", "2026-11-09", None), ("2026-11-27", "2026-11-01", None, None)])
def test_latest_revenue_only_expected_month(day, month, report, want):
    con = duckdb.connect()
    assert scd._latest_revenue(con, day) == {}
    con.execute("CREATE TABLE monthly_revenue (stock_id VARCHAR, revenue_month DATE, reported_yoy_pct DOUBLE, report_date DATE)")
    con.execute("INSERT INTO monthly_revenue VALUES ('2345', ?, 41.5, ?)", [month, report])
    assert scd._latest_revenue(con, day).get("2345") == want


def test_every_event_source_has_a_chart_mark():
    """2026-12-31：新增上櫃減資、變更面額後對照表沒跟著加，19 檔圖上沒標，持股檢查漏掉停損換算。"""
    from scrapers.twse_events import EVENT_SOURCES, TPEX_SOURCES
    marks = {name: scd.EVENT_MARKS.get(name) for _, name, *_ in (*EVENT_SOURCES, *TPEX_SOURCES)}
    assert marks == {"除權息": "除", "上櫃除權息": "除", "減資": "減", "上櫃減資": "減", "變更面額": "面", "上櫃變更面額": "面"}
