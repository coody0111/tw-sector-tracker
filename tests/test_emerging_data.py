"""興櫃個股 json 與搜尋清單（export/emerging_data.py，spec 2026-12-18-emerging-stocks.md §3）。"""
import json
from datetime import date, timedelta

import duckdb
import pandas as pd
import pytest

from export import emerging_data as ed
from storage import emerging as se


@pytest.fixture
def env(tmp_path):
    db = tmp_path / "screener.db"
    con = duckdb.connect(str(db))
    se.ensure_table(con)
    days = pd.bdate_range(end="2026-12-17", periods=520).date        # 約 2 年
    rows = [{"stock_id": "4573", "date": d, "high": 100 + i % 9 + 2, "low": 100 + i % 9 - 2, "avg": 100 + i % 9,
             "volume": 1000, "amount": (100 + i % 9) * 1000} for i, d in enumerate(days)]
    rows += [{"stock_id": "7881", "date": d, "high": 13, "low": 11, "avg": 12.0, "volume": 10, "amount": 120}
             for d in days[-3:]]
    se.upsert(con, rows)
    se.save_shareholder(con, [{"stock_id": "4573", "date": f"2026-12-{d:02d}", "lv12_15_pct": p, "lv15_pct": 30.0,
                               "lv12_15_cnt": 17, "total_shares": 1, "total_cnt": 1}
                              for d, p in ((4, 44.0), (11, 44.9304))])
    con.close()
    uni = tmp_path / "emerging_universe.csv"
    se.write_universe([("4573", "高明鐵"), ("7881", "科明"), ("9999", "沒成交過")], uni)
    out = tmp_path / "stocks"
    return dict(db_path=db, universe_path=uni, out_dir=out), days


def _read(p):
    return json.loads(p.read_text(encoding="utf-8"))


def test_publish_emerging_payload_index_and_skip(env):
    kw, days = env
    assert ed.publish(**kw) is True
    p = _read(kw["out_dir"] / "4573.json")
    assert (p["market"], p["exchange"], p["name"], p["sector"]) == ("emerging", "ESB", "高明鐵", "")
    cutoff = date(2025, 12, 17)
    assert p["avg"][0][0] >= cutoff.isoformat() and p["avg"][-1][0] == "2026-12-17"
    assert p["avg"][-1] == ["2026-12-17", *[float(x) for x in (p["avg"][-1][1:4])], 1000]
    last, prev = p["avg"][-1][3], p["avg"][-2][3]
    assert p["close"] == last and p["change_pct"] == round((last / prev - 1) * 100, 2)
    first_wk = date.fromisoformat(p["wk"][0][0])
    assert first_wk - timedelta(days=first_wk.weekday()) >= cutoff                 # 第一根是整週
    assert len(p["wk_warm"]) > 40 and len(p["mo_warm"]) > 8                        # 2 年資料：前一年給暖機
    assert p["holder"]["weeks"][-1]["pct"] == 44.9304 and p["holder"]["weeks"][-1]["chg"] == 0.93
    assert p["asof"] == {"price": "2026-12-17", "holder": "2026-12-11"}
    for missing in ("inst", "margin", "insider", "branch", "ohlcv"):
        assert missing not in p
    assert _read(kw["out_dir"] / "_emerging.json") == [
        {"stock_id": "4573", "name": "高明鐵"}, {"stock_id": "7881", "name": "科明"},
        {"stock_id": "9999", "name": "沒成交過"}]                                   # 名單全收，搜尋得到
    assert not (kw["out_dir"] / "9999.json").exists()                              # 沒行情就不產 json
    assert ed.publish(**kw) is False                                               # 資料沒變不重寫


def test_publish_does_not_touch_listed_files(env):
    """跟上市櫃同一個資料夾：只動興櫃的檔，_sectors.json、上市櫃個股 json 不碰。"""
    kw, _ = env
    out = kw["out_dir"]
    out.mkdir()
    (out / "_sectors.json").write_text("{}", encoding="utf-8")
    (out / "2330.json").write_text("{}", encoding="utf-8")
    (out / "1234.json").write_text('{"market":"emerging"}', encoding="utf-8")     # 已轉上市櫃或下櫃的舊興櫃 json
    assert ed.publish(**kw)
    assert (out / "_sectors.json").read_text(encoding="utf-8") == "{}"
    assert (out / "2330.json").read_text(encoding="utf-8") == "{}"
    assert not (out / "1234.json").exists()


def test_watchlist_rows(env):
    kw, _ = env
    con = duckdb.connect(str(kw["db_path"]), read_only=True)
    rows = ed.watchlist_rows(con, [("4573", "高明鐵"), ("9999", "沒成交過")])
    con.close()
    r = rows["4573"]
    assert (r["stock_name"], r["meta_sector"], r["market"], r["date"]) == ("高明鐵", "興櫃", "emerging", "2026-12-17")
    assert r["close"] is not None and r["change_pct"] is not None and r["roll5"] is not None
    assert "9999" not in rows


def test_publish_does_not_overwrite_listed_json_of_same_code(env):
    """轉上櫃那幾天兩邊名單都有同一檔：以上市櫃的 json 為準，興櫃不蓋過去。"""
    kw, _ = env
    out = kw["out_dir"]
    out.mkdir()
    (out / "4573.json").write_text('{"stock_id":"4573","exchange":"TPEx"}', encoding="utf-8")
    assert ed.publish(**kw)
    assert _read(out / "4573.json") == {"stock_id": "4573", "exchange": "TPEx"}
    assert (out / "7881.json").exists()


def test_week_month_warmup_is_average_price_not_volume(env):
    """暖機要放均價（bar[3]），不是量（bar[4]）（12-18 Debugger 🔴：週 MACD −36299 vs 正確 −9.88）。
    暖機＋顯示的均價接起來＝全部週 K 的均價。"""
    from processors.emerging_periods import period_bars
    kw, _ = env
    ed.publish(**kw)
    p = _read(kw["out_dir"] / "4573.json")
    with duckdb.connect(str(kw["db_path"]), read_only=True) as con:
        wk, mo = period_bars(se.load(con, date(2020, 1, 1))["4573"])
    for name, full in (("wk", wk), ("mo", mo)):
        assert p[f"{name}_warm"] + [b[3] for b in p[name]] == [round(b[3], 4) for b in full][-len(p[f"{name}_warm"]) - len(p[name]):]
        assert max(p[f"{name}_warm"]) < 200                                          # 均價約 100，量是 1000 起跳
