import pandas as pd

from recommend.cards import build_cards, group_by_sector


def _feat(closes, sid="6672", sector="銅箔基板"):
    d = pd.bdate_range("2026-06-01", periods=len(closes))
    return pd.DataFrame({"stock_id": sid, "stock_name": "名稱", "meta_sector": sector, "date": d,
                         "close": closes, "change": [0.0] + [closes[i] - closes[i - 1] for i in range(1, len(closes))]})


def _sig(sid, day):
    return pd.DataFrame([{"stock_id": sid, "date": day, "strategy": "突破策略", "type": "整理",
                          "routes": "法人,外資", "n_routes": 2}])


def test_card_alerts_bias_and_below_ma60():
    closes = [200.0] * 60 + [100.0] * 9 + [140.0]           # MA10=104 → 乖離 34.6%；MA60=184 > 140
    f = _feat(closes)
    day = f["date"].iloc[-1]
    c = build_cards(f, _sig("6672", day), day)[0]
    assert c["alerts"] == ["乖離大", "季線下"]
    assert c["status"] == "有效" and c["since_signal_pct"] == 0.0


def test_card_status_invalid_after_six_percent_drop_and_no_rally_alert():
    f = _feat([100.0] * 70 + [110.0, 103.0])
    sig_day, today = f["date"].iloc[-2], f["date"].iloc[-1]
    c = build_cards(f, _sig("6672", sig_day), today)[0]
    assert c["status"] == "失效"                                   # 103 ≤ 110 × 0.94
    f2 = _feat([100.0] * 70 + [110.0, 125.0])
    c2 = build_cards(f2, _sig("6672", sig_day), today)[0]
    assert "已漲多" not in c2["alerts"] and c2["status"] == "有效"  # 13.13：漲多沒有變差，拿掉這個提醒


def test_group_by_sector_orders_by_count():
    cards = [{"meta_sector": "散熱"}, {"meta_sector": "銅箔基板"}, {"meta_sector": "銅箔基板"}]
    g = group_by_sector(cards)
    assert [(x["sector"], x["count"]) for x in g] == [("銅箔基板", 2), ("散熱", 1)]


def test_card_uses_adjusted_since_and_shows_adjusted_signal_close():
    """推薦後除息：原始價 110 → 100（除息 10），還原後沒跌 → 不失效；顯示推薦日收盤 110、除權息後 100（2026-10-27）。"""
    f = _feat([100.0] * 70 + [110.0, 100.0])
    f["adj"] = [100 / 110] * 71 + [1.0]
    f["aclose"] = f["close"] * f["adj"]
    sig_day, today = f["date"].iloc[-2], f["date"].iloc[-1]
    c = build_cards(f, _sig("6672", sig_day), today)[0]
    assert c["status"] == "有效" and c["signal_close"] == 110.0 and c["signal_close_adj"] == 100.0
    assert c["since_signal_pct"] == 0.0
    plain = build_cards(_feat([100.0] * 70 + [110.0, 100.0]), _sig("6672", sig_day), today)[0]
    assert plain["status"] == "失效" and plain["signal_close_adj"] is None


def test_group_by_sector_sorts_cards_by_routes_then_inst_percentile():
    """13.11：路線數→法人百分位兩段都贏隨機（2026-12-08 Cody「go」：照這個排）。"""
    cards = [{"meta_sector": "PCB", "stock_id": "a", "n_routes": 1, "inst5_pr": 0.99},
             {"meta_sector": "PCB", "stock_id": "b", "n_routes": 3, "inst5_pr": 0.91},
             {"meta_sector": "PCB", "stock_id": "c", "n_routes": 3, "inst5_pr": 0.97},
             {"meta_sector": "PCB", "stock_id": "d", "n_routes": 2, "inst5_pr": None}]
    assert [c["stock_id"] for c in group_by_sector(cards)[0]["cards"]] == ["c", "b", "d", "a"]


def test_card_carries_inst_percentile():
    f = _feat([100.0] * 72)
    f["inst5_pr"] = 0.955
    c = build_cards(f, _sig("6672", f["date"].iloc[-1]), f["date"].iloc[-1])[0]
    assert c["inst5_pr"] == 0.955
