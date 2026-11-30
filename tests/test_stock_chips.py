"""個股籌碼算法（docs/superpowers/specs/2026-11-27-stock-chips.md）。"""
import json

import pandas as pd

import processors.stock_chips as sc

_NONE = dict(p10=None, i10=None, p4w=None, w4=None, m10=None, margin_rank=None)


def _on(**kwargs) -> dict:
    return {s["key"]: s["on"] for s in sc.signals(**{**_NONE, **kwargs})}


def _px(closes, start="2026-11-02", volume=1000):
    d = pd.bdate_range(start, periods=len(closes))
    return pd.DataFrame({"date": d.date, "close": closes, "aclose": closes, "volume": volume, "change_pct": 0.0})


def test_streak():
    assert sc.streak([1, -2, 3, 4]) == 2
    assert sc.streak([5, -1, -2, -3]) == -3
    assert sc.streak([1, 0]) == 0 and sc.streak([]) == 0


def test_inst_ratio_converts_shares_to_lots():
    # 法人買賣超是股、成交量是張（2026-11-30 畫樣稿時發現沒換算會放大 1000 倍）
    px = _px([100] * 20, volume=1000)
    inst = pd.DataFrame({"date": px["date"], "foreign_net": 50_000, "trust_net": 50_000, "dealer_net": 0})
    # 近 10 日 100,000 股 × 10 = 1000 張；÷ 均量 1000 張 = 100%
    assert sc.inst_ratio(inst, px, px["date"].iloc[-1]) == 100.0


def test_inst_ratio_none_without_volume():
    px = _px([100] * 20, volume=0)
    inst = pd.DataFrame({"date": px["date"], "foreign_net": 1, "trust_net": 1, "dealer_net": 0})
    assert sc.inst_ratio(inst, px, px["date"].iloc[-1]) is None


def test_price_change_uses_end_date_not_later_rows():
    px = _px([100] * 11 + [200])                     # 最後一天（盤中）大漲，不該算進籌碼資料日的漲幅
    assert sc.price_change(px, px["date"].iloc[10], 10) == 0.0
    assert sc.price_change(px, px["date"].iloc[11], 10) == 100.0
    assert sc.price_change(px, px["date"].iloc[5], 10) is None   # 不足 10 日


def test_price_change_uses_adjusted_close():
    px = _px([100] * 11)
    px["aclose"] = [50] * 10 + [55]                   # 減資：原始價不動，還原價才看得出漲 10%
    assert sc.price_change(px, px["date"].iloc[-1], 10) == 10.0


def test_holder_accumulate_threshold_is_half_point():
    assert _on(w4=0.49)["holder_accumulate"] is False
    assert _on(w4=0.5)["holder_accumulate"] is True


def test_price_up_holder_down():
    assert _on(p4w=3.0, w4=-0.5)["price_up_holder_down"] is True
    assert _on(p4w=3.0, w4=-0.49)["price_up_holder_down"] is False
    assert _on(p4w=-1.0, w4=-2.0)["price_up_holder_down"] is False


def test_price_up_inst_sell():
    assert _on(p10=17.4, i10=-548)["price_up_inst_sell"] is True       # 智邦 2026-11-30
    assert _on(p10=17.4, i10=10)["price_up_inst_sell"] is False
    assert _on(p10=-1.0, i10=-548)["price_up_inst_sell"] is False


def test_margin_chase_two_ways():
    assert _on(p10=5.0, m10=10.1)["margin_chase"] is True
    assert _on(p10=5.0, m10=10.0)["margin_chase"] is False
    assert _on(margin_rank=0.8)["margin_chase"] is True
    assert _on(p10=17.4, m10=4.8, margin_rank=0.47)["margin_chase"] is False   # 智邦 2026-11-30


def test_signals_all_off_without_data():
    out = sc.signals(**_NONE)
    assert [s["key"] for s in out] == list(sc.SIGNAL_NAMES)
    assert not any(s["on"] for s in out)
    assert all(s["detail"] for s in out)


def _sh():
    return pd.DataFrame({
        "date": pd.to_datetime(["2026-10-30", "2026-11-06", "2026-11-13", "2026-11-20", "2026-11-27"]).date,
        "lv12_15_pct": [69.71, 70.28, 70.25, 70.46, 70.83],
        "lv15_pct": [None, 57.86, 57.86, 58.47, 58.33],
        "lv12_15_cnt": [210, 208, 208, 208, 212],
        "total_shares": [561117897] * 5,
    })


def test_holder_weeks_and_change():
    weeks = sc.holder_weeks(_sh())
    assert weeks[-1]["chg"] == 0.37 and weeks[0]["chg"] is None
    assert weeks[1]["chg1000"] is None               # 前一週沒有千張資料 → 不當 0
    assert weeks[-1]["cnt_chg"] == 4
    assert sc.holder_change(weeks, 4) == 1.12
    assert sc.holder_change(weeks, 5) is None


def test_holder_change_not_rounded_first():
    # 智邦 10/30 → 11/27 原始值：先各自四捨五入到 2 位再相減會得 1.12，實際是 1.13
    sh = _sh()
    sh["lv12_15_pct"] = [69.7086, 70.2779, 70.2532, 70.4569, 70.8347]
    assert sc.holder_change(sc.holder_weeks(sh), 4) == 1.13


def _inst(px, foreign, trust):
    return pd.DataFrame({"date": px["date"], "foreign_net": foreign, "trust_net": trust, "dealer_net": 0})


def test_build_stock_without_margin_or_holder():
    px = _px([100 + i for i in range(30)])
    empty = pd.DataFrame()
    p = sc.build_stock("9999", "測試", "TPEx", "網通設備", px, _inst(px, 1000, -1000), empty, empty, empty, empty)
    assert p["holder"]["weeks"] == [] and p["margin"]["days"] == []
    assert p["summary"]["w4"] is None and p["margin"]["maintenance_est"] is None
    json.dumps(p, allow_nan=False)


def test_build_stock_full():
    px = _px([100.0] * 30 + [120.0], start="2026-10-01")
    inst = _inst(px, -2_000_000, 1_000_000)          # 外資每天賣 2000 張、投信買 1000 張
    margin = pd.DataFrame({"date": px["date"], "margin_balance": 1000, "margin_change": 0, "short_balance": 10})
    fh = pd.DataFrame({"date": px["date"], "foreign_pct": 50.0})
    insider = pd.DataFrame({"report_date": pd.to_datetime(["2026-09-01"]).date, "company_shares": 1,
                            "company_pledge_pct": 0.0, "major_holder_shares": 2, "major_holder_pledge_pct": 0.0})
    p = sc.build_stock("2345", "智邦", "TWSE", "網通設備", px, inst, margin, fh, _sh(), insider)
    assert p["inst"]["foreign_streak"] == -31 and p["inst"]["trust_streak"] == 31
    assert p["inst"]["foreign_20"] == -40000 and p["inst"]["days"][-1]["foreign"] == -2000
    assert len(p["inst"]["days"]) == 31                # 不足 60 日就給有的
    on = {s["key"]: s["on"] for s in p["signals"]}
    assert on["price_up_inst_sell"] and on["holder_accumulate"]
    assert p["summary"]["r10"] == 20.0 and p["summary"]["w4"] == 1.12
    assert p["margin"]["short_ratio"] == 1.0
    # 融資維持率(估)＝收盤 ÷ 20 日均價 ÷ 0.6（上市）
    assert p["margin"]["maintenance_est"] == round(120 / 101 / 0.6 * 100, 1)
    assert p["asof"]["inst"] == str(px["date"].iloc[-1])
    json.dumps(p, allow_nan=False)


def test_sector_rows_sorted_by_inst_ratio():
    a = {"stock_id": "1", "name": "a", "exchange": "TWSE", "summary": {"inst_ratio": 5.0}, "signals": []}
    b = {"stock_id": "2", "name": "b", "exchange": "TWSE", "summary": {"inst_ratio": None}, "signals": []}
    c = {"stock_id": "3", "name": "c", "exchange": "TPEx", "summary": {"inst_ratio": 9.0},
         "signals": [{"key": "x", "on": True}, {"key": "y", "on": False}]}
    rows = sc.sector_rows([a, b, c])
    assert [r["stock_id"] for r in rows] == ["3", "1", "2"]
    assert rows[0]["signals"] == ["x"] and rows[0]["inst_ratio"] == 9.0


def test_low_volume_sorted_after_normal():
    """20 日均量 < 300 張＝量少：量比再高也排在一般股票後面（2026-12-01 Cody；網通設備前五名均量只有 100～250 張）。"""
    small = {"stock_id": "8059", "name": "凱碩", "exchange": "TPEx", "summary": {"inst_ratio": 160.0, "avg_vol20": 150}, "signals": []}
    big = {"stock_id": "2345", "name": "智邦", "exchange": "TWSE", "summary": {"inst_ratio": -10.1, "avg_vol20": 5435}, "signals": []}
    edge = {"stock_id": "1", "name": "x", "exchange": "TWSE", "summary": {"inst_ratio": 5.0, "avg_vol20": 300}, "signals": []}
    none = {"stock_id": "2", "name": "y", "exchange": "TWSE", "summary": {"inst_ratio": None, "avg_vol20": 10}, "signals": []}
    rows = sc.sector_rows([small, big, edge, none])
    assert [r["stock_id"] for r in rows] == ["1", "2345", "8059", "2"]
    assert rows[2]["low_volume"] is True and rows[0]["low_volume"] is False      # 剛好 300 張不算量少


def test_build_stock_has_avg_volume():
    px = _px([100] * 30, volume=250)
    p = sc.build_stock("8059", "凱碩", "TPEx", "網通設備", px, _inst(px, 1000, 0), pd.DataFrame(), pd.DataFrame(),
                       pd.DataFrame(), pd.DataFrame())
    assert p["summary"]["avg_vol20"] == 250 and sc.is_low_volume(p["summary"]["avg_vol20"])


def test_low_volume_uses_unrounded_average():
    """299.95 張取整會變 300（不算量少），要用取整前的值判斷（Debugger 2026-12-01：鼎天 3306）。"""
    px = _px([100] * 20, volume=300)
    px.loc[px.index[-1], "volume"] = 299                # 20 日均量 299.95
    p = sc.build_stock("3306", "鼎天", "TPEx", "網通設備", px, _inst(px, 1000, 0), pd.DataFrame(), pd.DataFrame(),
                       pd.DataFrame(), pd.DataFrame())
    assert p["summary"]["avg_vol20"] == 300 and p["summary"]["low_volume"] is True
    assert sc.sector_rows([p])[0]["low_volume"] is True
