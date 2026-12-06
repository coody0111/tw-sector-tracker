import pandas as pd
import pytest

from recommend.sector_heat import sector_heat

DAYS = pd.bdate_range("2026-08-03", periods=40)


def _stock(sid, sector, closes, net=0.0, liq=True):
    return pd.DataFrame({
        "stock_id": sid, "stock_name": sid, "meta_sector": sector, "date": DAYS, "close": closes, "aclose": closes,
        "foreign_net": net, "trust_net": 0.0, "total_shares": 1_000_000.0, "fpct5": 0.1, "big1w": 0.2,
        "liq": liq, "limit_up": False,
        # 熱度成分股看前 20 日平均成交值 ≥ 3,000 萬（v2）：1,000 張 × 1,000 股 × 100 元 ＝ 1 億
        "volume": [1000.0 if x else 0.0 for x in liq] if isinstance(liq, list) else (1000.0 if liq else 0.0),
    })


def _panel(hot_net=50_000.0):
    rows = []
    # 熱族群：最後 21 天每天 +1%，法人每天買 5 萬股（5 日 25 萬股 × 價格 ÷ 市值 100 萬股 × 價格 ＝ 25%）
    hot = [100.0] * 18 + [100 * 1.01 ** k for k in range(1, 23)]
    for i in range(5):
        rows.append(_stock(f"H{i}", "熱族群", hot, net=hot_net))
    # 冷族群：平盤、沒有法人
    for i in range(5):
        rows.append(_stock(f"C{i}", "冷族群", [100.0] * 40))
    # 前段熱、最近冷：前 5 天前很熱，之後下跌
    cool = [100 * 1.02 ** k for k in range(1, 36)] + [100 * 1.02 ** 35 * 0.97 ** k for k in range(1, 6)]
    for i in range(5):
        rows.append(_stock(f"W{i}", "退燒族群", cool))
    # 只有 4 檔 → 不排
    for i in range(4):
        rows.append(_stock(f"S{i}", "小族群", hot, net=hot_net))
    return pd.concat(rows, ignore_index=True)


def test_score_ranks_hot_sector_first_and_skips_small_sector():
    h = sector_heat(_panel(), DAYS[-1])
    assert [s["sector"] for s in h["sectors"]][0] == "熱族群"
    assert "小族群" not in {s["sector"] for s in h["sectors"]}
    hot = h["sectors"][0]
    # v2：中位數第 1、法人第 1，上漲家數比例跟退燒族群並列（都是 100%）→ 25×1 ＋ 25×(2.5/3) ＋ 50×1
    assert hot["n"] == 5 and hot["score"] == pytest.approx(95.8, abs=0.05) and hot["up_ratio21"] == 100.0
    assert hot["ret21"] == pytest.approx((1.01 ** 21 - 1) * 100, abs=0.01)
    assert hot["inst_ratio"] == pytest.approx(25.0)               # 25 萬股 ÷ 100 萬股
    assert hot["inst_breadth"] == 100.0 and hot["above_ma20"] == 100.0
    assert hot["foreign_chg"] == pytest.approx(0.1) and hot["big_chg"] == pytest.approx(0.2)   # 只顯示
    assert [m["stock_id"] for m in hot["leaders"]] == ["H0", "H1", "H2"] and len(hot["members"]) == 5


def test_day_table_reports_all_members():
    from recommend.sector_heat import _day_table, _prepare

    panel = _panel()
    extra = [_stock(f"L{index}", "熱族群", [10.0] * 40, liq=False) for index in range(3)]
    with_extra = pd.concat([panel, *extra], ignore_index=True)
    original = _day_table(_prepare(panel), list(DAYS), len(DAYS) - 1)
    table = _day_table(_prepare(with_extra), list(DAYS), len(DAYS) - 1)
    hot = table[table["sector"] == "熱族群"].iloc[0]
    assert hot["n"] == 5 and hot["n_all"] == 8
    pd.testing.assert_frame_equal(original.drop(columns="n_all"), table.drop(columns="n_all"))
    payload = sector_heat(with_extra, DAYS[-1])
    assert payload["top"][0]["n_all"] == 8
    assert payload["member_counts"]["小族群"] == 4


def test_heating_and_cooling_compare_with_five_days_ago():
    h = sector_heat(_panel(), DAYS[-1])
    assert h["compare_date"] == DAYS[-6].date().isoformat()
    by = {s["sector"]: s for s in h["sectors"]}
    assert by["退燒族群"]["status"] == "拉回中"
    assert all(s["sector"] in {x["sector"] for x in h["top"]} for s in h["heating"])


def test_missing_chip_columns_or_short_history_returns_empty():
    p = _panel()
    assert sector_heat(p.drop(columns=["foreign_net"]), DAYS[-1])["sectors"] == []
    assert sector_heat(p, DAYS[15])["top"] == []


def test_member_with_liquidity_only_today_uses_full_22_day_window():
    """Debugger 2026-10-27：成員＝今天有流動性；21 日漲幅用整段價格，不逐日看流動性（6925 意藍曾被漏掉）。"""
    p = _panel()
    late = _stock("H9", "熱族群", [100.0] * 18 + [100.0 * 2 ** (k / 21) for k in range(1, 23)])
    late["liq"] = [False] * 39 + [True]                       # 今天才有流動性（舊 1 億旗標）
    late["volume"] = [0.0] * 19 + [1000.0] * 21               # v2 看前 20 日平均成交值，今天以前就要有量
    h = sector_heat(pd.concat([p, late], ignore_index=True), DAYS[-1])
    hot = next(s for s in h["sectors"] if s["sector"] == "熱族群")
    top = hot["members"][0]
    assert top["stock_id"] == "H9" and top["ret21"] == pytest.approx(100.0, abs=0.1)   # 21 日前 → 今天剛好翻倍
