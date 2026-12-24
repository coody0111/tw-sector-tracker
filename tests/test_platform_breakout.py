from pathlib import Path

import pandas as pd

from screener.platform_breakout import platform_keys


def fixture():
    days = pd.bdate_range("2026-01-02", periods=200)
    tx = pd.DataFrame({"date": days, "close": range(100, 300)})
    parts = []
    for sid in ("ok", "thin", "narrow", "ran", "no_high", "under", "small", "flat"):
        p = pd.DataFrame({"stock_id": sid, "date": days, "close": 100., "high": 101.,
                          "volume": 2000., "adj": 1.})
        p.loc[118, "close"] = 80
        p.loc[120, ["close","high","volume"]] = [105, 106, 4000]
        p.loc[122, ["close","high","volume"]] = [111, 112, 5000]
        if sid == "thin":
            p.loc[:119, "volume"] = 500
        if sid == "narrow":
            p.loc[118, "close"] = 100
        if sid == "ran":
            p.loc[59, "close"] = 70
        if sid == "no_high":
            p.loc[102, "high"] = 105
        if sid == "small":
            p.loc[120, "volume"] = 3999
        if sid == "flat":
            p.loc[120, "close"] = 103
        if sid == "under":
            p.loc[121, "close"] = 88
            p.loc[120, "high"] = 115
        # 還原後高點才被突破，原始成交值照舊用原始價。
        p.loc[:109, ["high","close"]] *= 2
        p.loc[:109, "adj"] = .5
        parts.append(p)
    return pd.concat(parts, ignore_index=True), tx


def test_compare_actual_b2_script_without_io():
    px, tx = fixture()
    ref = px.assign(aclose=px.close*px.adj, ahigh=px.high*px.adj, aopen=px.close*px.adj,
                    alow=px.close*px.adj, low=px.close)
    source = Path("research/chips_backtests/bt_platform_vs_high.py").read_text(encoding="utf8")
    # 執行原腳本的特徵、遮罩與去重定義，不開 DB、pickle 或執行研究報表。
    code = source[source.index("g = px.groupby"):source.index("tx = pd.read_pickle")]
    code += source[source.index('tx["above"]'):source.index("pool_mean =")]
    env = {"px": ref, "tx": tx.copy()}
    exec(code, env)
    mask = next(v for k, v in env["groups"].items() if k.startswith("B2 "))
    sample = env["dedup"](env["px"][mask])
    expected = set(sample.loc[sample.above, ["stock_id", "date"]].itertuples(index=False, name=None))
    assert ("ok", tx.date[120]) in expected and ("ok", tx.date[122]) not in expected
    assert platform_keys(px.sample(frac=1, random_state=3), tx) == expected
    # 即時訊號不能以未來報酬完整為條件。
    assert platform_keys(px[px.date<=tx.date[120]], tx) == {k for k in expected if k[1]<=tx.date[120]}


def test_dedup_before_regime_missing_today():
    px, tx = fixture()
    tx.loc[120, "close"] = 50
    assert not {d for sid,d in platform_keys(px, tx) if sid=="ok"}
    assert not platform_keys(px, tx.iloc[:120])
    assert not platform_keys(px, tx.iloc[120:140])


def test_card_markup_only_when_qualified():
    from export.recommend_generator import _card
    from export.patterns_generator import _stock_row
    r = dict(stock_id="1234", stock_name="甲", meta_sector="乙", close=106, close_price=106, patterns=["雙底"],
             change_pct=5, vol_ratio=2, inst_streak_foreign=0, inst_streak_trust=0)
    for render in [_card, _stock_row]:
        assert "創波段高帶量" not in render(r)
        html = render(dict(r, platform_breakout=True))
        assert "平台突破" not in html
        assert "創波段高帶量" in html.split("</summary>", 1)[1].split("</details>", 1)[0]
        for item in ("創波段高帶量（可信，回測 20 日）", "t 2.69", "2020", "2026", "28", "120", "15%", "1 億"):
            assert item in html


def test_load_asof_and_enrich_after_sort(tmp_path, monkeypatch):
    import duckdb
    from recommend import data
    from recommend.cards import mark_platform_cards
    from screener.platform_breakout import today_ids
    px, tx = fixture()
    day = tx.date[120]
    db = str(tmp_path / "tmp.db")
    with duckdb.connect(db) as con:
        con.execute("create table daily_prices as select * exclude (adj) from px")
    path = tmp_path / "events.csv"
    monkeypatch.setattr(data, "DB_PATH", db)
    monkeypatch.setattr(data, "EVENTS_PATH", str(path))
    history = tx.to_dict("records")
    assert today_ids({"ok"}, day, history) == set()
    path.write_text("stock_id,date,pre_close,ref\nok," + str(tx.date[110].date()) + ",200,100\n", encoding="utf-8")
    assert today_ids({"ok"}, day, history) == {"ok"}
    assert not today_ids({"ok"}, day, history[:120])
    cards = [{"stock_id":"thin", "alerts":[]}, {"stock_id":"ok", "alerts":["原有"]}]
    mark_platform_cards([{"cards": cards}], day, history)
    assert cards == [{"stock_id":"thin", "alerts":[], "platform_breakout":False},
                     {"stock_id":"ok", "alerts":["原有"], "platform_breakout":True}]


def test_dedup_start_independent_of_market_window():
    days = pd.bdate_range(end="2026-09-04", periods=240)
    px = pd.DataFrame({"date":days, "stock_id":"2330", "close":100., "volume":2000, "adj":1.})
    tx = pd.DataFrame({"date":days, "close":range(100,340)})
    # 相隔 21 曆日的六次突破，保留第 1、3、5 次。第 1 次在形態的加權視窗之前。
    for n, i in enumerate(range(len(days)-76, len(days), 15)):
        px.loc[i-5, "close"] = 80.
        px.loc[i, ["close","volume"]] = [105+n, 6000]
    px["high"] = px.close
    full = platform_keys(px, tx)
    assert full == {("2330", days[i]) for i in (-76, -46, -16)}
    for start in ["2026-05-01","2026-06-01"]:
        keys = platform_keys(px, tx[tx.date>=start])
        assert ("2330", days[-1]) not in keys


def test_event_schema_errors_skip_badge_and_preserve_cards(tmp_path, caplog, monkeypatch):
    from recommend import data
    from recommend.cards import mark_platform_cards
    _, tx = fixture()
    path = tmp_path / "e.csv"
    monkeypatch.setattr(data, "EVENTS_PATH", path)
    monkeypatch.setattr(data, "DB_PATH", str(tmp_path / "absent.db"))
    for missing in ("stock_id","date","pre_close","ref"):
        caplog.clear()
        fields = ["stock_id","date","pre_close","ref"]
        fields.remove(missing)
        path.write_text(",".join(fields)+"\n", encoding="utf-8")
        cards = [{"stock_id":"ok","alerts":["原有"]}]
        mark_platform_cards([{"cards":cards}],tx.date[120],tx.to_dict("records"))
        assert cards == [{"stock_id":"ok","alerts":["原有"],"platform_breakout":False}]
        assert "創波段高帶量" in caplog.text and missing in caplog.text
