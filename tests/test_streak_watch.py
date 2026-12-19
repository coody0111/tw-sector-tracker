"""族群連漲觀察名單（recommend/streak_watch.py）。"""
import pandas as pd

from recommend.streak_watch import streak_watch


def _features(days=25, up_days=3, vr_today=2.0, members=5, liq=True):
    """族群 A 有 members 檔；最後 up_days 天每天都漲 1%，之前每天跌 1%。第一檔今天量比 vr_today，其他 1.0。"""
    dates = pd.bdate_range("2026-11-02", periods=days)
    rows = []
    for k in range(members):
        p = 100.0
        for i, d in enumerate(dates):
            p *= 1.01 if i >= days - up_days else 0.99
            rows.append({"stock_id": f"S{k}", "stock_name": f"名{k}", "meta_sector": "A", "date": d, "close": p,
                         "aclose": p, "vr": vr_today if (k == 0 and i == days - 1) else 1.0, "liq": liq})
    return pd.DataFrame(rows), dates[-1]


def test_lists_volume_up_stock_in_streaking_sector():
    f, day = _features()
    rows = streak_watch(f, day)
    assert [r["stock_id"] for r in rows] == ["S0"]
    r = rows[0]
    assert r["sector_streak"] == 3 and r["vr"] == 2.0 and r["change_pct"] == 1.0 and r["meta_sector"] == "A"


def test_streak_below_three_not_listed():
    f, day = _features(up_days=2)
    assert streak_watch(f, day) == []


def test_volume_not_enough_not_listed():
    f, day = _features(vr_today=1.4)
    assert streak_watch(f, day) == []


def test_sector_needs_five_liquid_members():
    f, day = _features(members=4)
    assert streak_watch(f, day) == []
    f, day = _features(liq=False)
    assert streak_watch(f, day) == []


def test_no_future_rows_used():
    f, day = _features(days=26)
    prev = f["date"].sort_values().unique()[-2]
    assert streak_watch(f, prev) == streak_watch(f[f["date"] <= prev], prev)


def test_page_shows_streak_watch_table_and_empty_state():
    from export.recommend_generator import render
    from tests.test_recommend_page import _payload
    p = _payload()
    p["streak_watch"] = [{"stock_id": "2330", "stock_name": "台積電", "meta_sector": "半導體", "sector_streak": 4,
                          "sector_chg": 1.23, "change_pct": 2.5, "vr": 1.8, "close": 1050.0}]
    html = render(p)
    assert "+5.8%" in html and "族群連漲觀察" in html and "2330 台積電" in html and "4 天" in html and "1.80" in html
    p["streak_watch"] = []
    assert "今天（09/24）沒有族群連漲 3 天以上又帶量上漲的股票" in render(p)


def test_payload_has_streak_watch():
    import inspect
    from recommend import daily
    assert '"streak_watch": streak_watch(features, day)' in inspect.getsource(daily.build_payload)
