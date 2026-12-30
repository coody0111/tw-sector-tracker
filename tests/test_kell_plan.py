"""Kell 交易計畫 N1：關鍵價、停損、條件核對（規格 2026-12-24-kell-trade-plan.md §11、§12）。"""
from datetime import date, timedelta

import pandas as pd
import pytest

from processors import kell_plan as kp
from processors import kell_stages as ks
from recommend.ticks import round_tick, tick_down


@pytest.mark.parametrize("price,want", [(50, 49.95), (50.1, 50.0), (10, 9.99), (100, 99.9), (500, 499.5),
                                        (1000, 999), (1005, 1000), (29.15, 29.1), (30.63, 30.6), (0.01, None)])
def test_tick_down_crosses_tiers(price, want):
    assert tick_down(price) == want


def test_round_tick_directions():
    assert round_tick(30.61, up=True) == 30.65 and round_tick(30.64, up=False) == 30.6
    assert round_tick(30.6, up=True) == round_tick(30.6, up=False) == 30.6
    assert round_tick(49.97, up=True) == 50


DAYS = [d.date() for d in pd.bdate_range("2026-11-02", periods=30)]
# 第 11 根是內縮棒：高 30.6、低 29.5，前一根低 29.15 → 停損 29.1
BASE = [(30, 30.6, 29.4, 30, 400)] * 10 + [(29.3, 30.6, 29.15, 30.15, 412), (30.35, 30.6, 29.5, 29.5, 297)]


def pivot(after=(), adj=None, calendar=None):
    rows = [(d, *b) for d, b in zip(DAYS, [*BASE, *after])]
    inside = [False] * len(rows)
    inside[11] = True
    return kp.pivot(rows, adj or [1.] * len(rows), inside, calendar or [r[0] for r in rows])


def test_formed_day():
    p = pivot()
    assert (p["key"], p["stop"], p["state"], p["age"]) == (30.6, 29.1, "wait", 0)
    assert p["price"] == p["key"]                             # 未突破：預計成交價用關鍵價
    assert p["day"] == DAYS[11].isoformat() and p["distance"] == pytest.approx(1.5 / 30.6)


def test_no_inside_bar():
    rows = [(d, *b) for d, b in zip(DAYS, BASE)]
    assert kp.pivot(rows, [1.] * 12, [False] * 12, DAYS[:12]) is None


FLAT = (30, 30.5, 29.5, 30, 300)


def test_five_market_days_then_expired():
    assert pivot([FLAT] * 5)["state"] == "wait"
    assert pivot([FLAT] * 6)["state"] == "expired"
    # 停牌：市場交易日照算
    rows = [(d, *b) for d, b in zip(DAYS, [*BASE, FLAT])]
    rows[-1] = (DAYS[17], *FLAT)
    inside = [i == 11 for i in range(13)]
    assert kp.pivot(rows, [1.] * 13, inside, DAYS[:18])["state"] == "expired"


def test_break_needs_close_above_and_raises_stop_after_close():
    assert pivot([(30, 31, 29.5, 30.6, 300)])["state"] == "wait"
    p = pivot([(30, 31, 29.8, 30.65, 300)])
    assert (p["state"], p["break_day"], p["stop"], p["raised"]) == ("broken", DAYS[12].isoformat(), 29.8, True)
    # R1：突破後預計成交價用最新收盤，停損距離也用它當分母
    later = pivot([(30, 31, 29.8, 30.65, 300), (30.7, 31.5, 30.2, 31.2, 300)])
    assert later["price"] == 31.2 and later["distance"] == pytest.approx((31.2 - 29.8) / 31.2)
    # 突破當天低點比原停損低一點點以上才碰停損；只上移不下移
    assert pivot([(30, 31, 29.15, 30.65, 300)])["stop"] == 29.15
    # 上移之後隔天碰到新停損
    p = pivot([(30, 31, 29.8, 30.65, 300), (30.5, 31, 29.8, 30.9, 300)])
    assert p["state"] == "stopped" and p["stop_day"] == DAYS[13].isoformat()
    assert pivot([(30, 31, 29.8, 30.65, 300)] + [FLAT[:2] + (29.85,) + FLAT[3:]] * 5)["state"] == "expired"


def test_touch_stop_uses_intraday_low_not_close():
    assert pivot([(30, 30.4, 29.1, 30.2, 300)])["state"] == "stopped"
    assert pivot([(30, 30.4, 29.15, 30.2, 300)])["state"] == "wait"
    # 同一天碰停損又收上去，仍算碰停損
    assert pivot([(30, 31, 29.05, 30.9, 300)])["state"] == "stopped"


def test_event_after_formed_day_converts_prices():
    adj = [.9] * 12 + [1.]
    p = pivot([(27, 27.4, 26.5, 27, 300)], adj)
    assert (p["key"], p["stop"]) == (27.55, 26.15)            # 27.54 往上、26.19 往下取到 0.05
    assert (p["raw_key"], p["raw_stop"], p["converted"]) == (30.6, 29.1, True)
    assert p["state"] == "wait"
    assert pivot([(27, 27.4, 26.15, 27, 300)], adj)["state"] == "stopped"
    # 內縮棒當天除權息：前一根低點先換到同一個價位
    p = pivot(adj=[.9] * 11 + [1.])
    assert p["stop"] == tick_down(29.15 * .9) and p["converted"] is False


def check(items, name):
    return next(i for i in items if i[0] == name)


def items_for(p, close=29.5, **kw):
    base = dict(close=close, stage=("EMA 回抽站回", DAYS[8], 3), daily=0.01, limit=.1, under=False,
                week=dict(distance=-5.7, below=True, count=0), pivot=p)
    base.update(kw)
    if base["stage"] and len(base["stage"]) == 3:
        base["stage"] = (*base["stage"], "")
    return kp.checks(**base)


def test_stage_row_fails_once_price_is_under_both_averages():
    """2026-12-28：403 檔顯示符合，236 檔收盤已在兩條 EMA 下。"""
    assert check(items_for(pivot())[0], "階段")[1] == "符合"
    row = check(items_for(pivot(), under=True)[0], "階段")
    assert row[1] == "不符合" and row[2].endswith("目前收在兩條均線下")


def test_short_history_shows_a_dash_not_a_fail():
    items, block = items_for(pivot(), stage=None, daily=None, limit=None)
    assert check(items, "階段")[1:] == ["—", "日線資料不足"] and "階段資料不足" in block
    assert check(items_for(pivot(), stage=None)[0], "階段")[1] == "不符合"        # 資料夠、只是還沒走到任何階段


def test_plain_reclaim_is_not_ready_and_says_why():
    row = check(items_for(pivot(), stage=("站回均線", DAYS[8], 3, "沒有先窄幅整理"))[0], "階段")
    assert row[1] == "不符合" and row[2].startswith("站回均線，但沒整理好（") and row[2].endswith("，沒有先窄幅整理")


@pytest.mark.parametrize("daily,limit,want", [(.05, .05, "不符合"), (.0499, .05, "符合"), (.08, .09, "符合"), (.01, None, "—")])
def test_daily_extension_uses_each_stocks_limit(daily, limit, want):
    assert check(items_for(pivot(), daily=daily, limit=limit)[0], "延伸")[1] == want


def with_distance(d):
    return dict(pivot(), key=100., price=100., stop=100 * (1 - d), distance=d)


@pytest.mark.parametrize("d,status,note,blocked", [
    (.05, "符合", False, False), (.0501, "符合", True, False), (.08, "符合", True, False), (.0801, "不符合", True, True)])
def test_distance_edges(d, status, note, blocked):
    items, block = items_for(with_distance(d), close=99)
    row = check(items, "停損距離")
    assert row[1] == status and ("超過 Kell 常用上限" in row[2]) is note and bool(block) is blocked
    assert "正常" not in row[2]
    if blocked:
        assert "太寬，先等" in row[2]


def test_broken_distance_row_uses_latest_close():
    p = pivot([(30, 31, 29.8, 30.65, 300), (30.7, 31.5, 30.2, 31.2, 300)])
    row = check(items_for(p, close=31.2)[0], "停損距離")
    assert row[2].startswith("4.5%") and "以最新收盤 31.2 計算" in row[2]
    assert "最新收盤" not in check(items_for(pivot())[0], "停損距離")[2]


@pytest.mark.parametrize("close,blocked", [(104.99, False), (105, True)])
def test_too_far_from_key(close, blocked):
    items, block = items_for(dict(with_distance(.04), state="broken", break_day="2026-11-18"), close=close)
    assert ("已離開關鍵價，不追" in check(items, "型態與關鍵價")[2]) is blocked and bool(block) is blocked


@pytest.mark.parametrize("stage,status", [
    (("楔形突破", DAYS[0], 30), "符合"), (("EMA 回抽站回", DAYS[0], 31), "不符合"), (("底部突破 1", DAYS[0], 2), "符合"),
    (("底部突破 2", DAYS[0], 2), "不符合"), (("衰竭延伸", DAYS[0], 2), "不符合"), (("楔形回落", DAYS[0], 2), "不符合"),
    (None, "不符合")])
def test_stage(stage, status):
    items, block = items_for(pivot(), stage=stage)
    assert check(items, "階段")[1] == status and bool(block) is (status != "符合")


@pytest.mark.parametrize("daily,week,status", [
    (.0999, dict(distance=1, below=False, count=0), "符合"), (.1, dict(distance=1, below=False, count=0), "不符合"),
    (.01, dict(distance=7.2, below=False, count=1), "不符合"), (.01, None, "—"), (None, None, "—")])
def test_extension(daily, week, status):
    items, block = items_for(pivot(), daily=daily, week=week)
    assert check(items, "延伸")[1] == status and bool(block) is (status != "符合")


def test_invalid_pivot_text_and_order():
    items, block = items_for(None)
    assert [i[0] for i in items] == ["階段", "延伸", "型態與關鍵價", "停損距離"]
    assert check(items, "型態與關鍵價")[1:] == ["—", "內縮關鍵價 —，先看圖"] and block
    assert check(items, "停損距離")[1] == "—" and block == ["沒有有效的關鍵價"]
    assert "已碰停損" in check(items_for(pivot([(30, 30.4, 29.1, 30.2, 300)]))[0], "型態與關鍵價")[2]


# --- 大盤與領導股 ---
def taiex(closes, end=date(2026, 12, 23)):
    days = pd.bdate_range(end=end, periods=len(closes))
    return [dict(date=d.date(), close=float(c)) for d, c in zip(days, closes)]


def test_market_red_formula_and_missing():
    up = kp.market(taiex(range(1000, 1300)), date(2026, 12, 23))
    assert up["red"] is False and up["cap"] == 100 and up["ma30"] == [True, True]
    down = kp.market(taiex(range(1300, 1000, -1)), date(2026, 12, 23))
    assert down["red"] is True and down["cap"] == 30 and down["ma30"] == [False, False]
    # 只跌破 10 週 EMA：不是紅燈
    dip = kp.market(taiex([*[1000] * 250, *[1100] * 20, 1050]), date(2026, 12, 23))
    assert dip["below10"] and not dip["red"]
    assert kp.market(None, date(2026, 12, 23)) is None
    assert kp.market(taiex(range(1000, 1300), date(2026, 12, 22)), date(2026, 12, 23)) is None     # 沒有當天
    assert kp.market(taiex(range(1000, 1170)), date(2026, 12, 23)) is None                         # 不足 35 週


@pytest.mark.parametrize("month", ["2026-08", "2026-11", "2025-12"])
def test_market_with_a_missing_month_is_missing(month):
    rows = taiex(range(1000, 1300))
    day = date(2026, 12, 23)
    assert kp.market(rows, day) and kp.market([r for r in rows if str(r["date"])[:7] != month], day) is None


def test_market_ignores_future_rows():
    rows = taiex([*range(1000, 1300), 1, 1, 1], date(2026, 12, 28))
    assert kp.market(rows, date(2026, 12, 23)) == kp.market(rows[:-3], date(2026, 12, 23))


def test_market_item():
    assert kp.market_item(None)[1] == "—"
    row = kp.market_item(kp.market(taiex(range(1300, 1000, -1)), date(2026, 12, 23)))
    assert row[1] == "不符合" and "紅燈" in row[2] and "30%" in row[2]


def test_leader_rank_literal_third():
    returns = dict(a=.3, b=.2, c=.1, d=.05, e=.04, f=-.1, g=None)
    assert kp.leader_item(returns, "b", .1, None)[1] == "符合"            # 第 2／6
    assert kp.leader_item(returns, "c", .05, None)[1] == "不符合"         # 第 3／6
    assert kp.leader_item(returns, "a", .3, None)[1] == "不符合"          # 沒有勝過大盤
    assert kp.leader_item(returns, "a", None, None)[1] == "—"
    assert kp.leader_item(returns, "g", .1, None)[1] == "—"
    assert kp.leader_item({"a": .3}, "a", .1, None)[1] == "—"             # 不到 3 檔
    text = kp.leader_item(returns, "a", .1, ("2026-11", 40.0))[2]
    assert "營收年增 40.0%" in text and "符合 Kell 偏好" in text
    assert "符合 Kell 偏好" not in kp.leader_item(returns, "a", .1, ("2026-11", 39.9))[2]
    assert "月營收年增 —" in kp.leader_item(returns, "a", .1, None)[2]


def test_return_needs_both_days():
    rows = [(d, 1, 1, 1, 100 + i, 1) for i, d in enumerate(DAYS)]
    assert kp.return20(rows, [1.] * 30, DAYS) == pytest.approx(129 / 109 - 1)
    assert kp.return20(rows, [.5] * 15 + [1.] * 15, DAYS) == pytest.approx(129 / 54.5 - 1)
    assert kp.return20(rows[:9] + rows[10:], [1.] * 29, DAYS) is None
    assert kp.return20(rows[:-1], [1.] * 29, DAYS) is None


# --- 接到 kell_stages.build ---
def series(n=140):
    out, price = [], 100.
    for i in range(n):
        price *= .97 if 60 <= i < 75 else 1.02 if 75 <= i < 95 else (1.004 if i % 3 else .995)
        width = .004 if i % 7 == 0 else .012
        out.append((date(2026, 1, 1) + timedelta(days=i), price * .999, price * (1 + width), price * (1 - width), price,
                    200 if i % 7 == 0 else 900 + i))
    return out


def test_truncated_equals_full_prefix():
    rows = series()
    seen = set()
    df = pd.DataFrame(rows, columns=["date", "open", "high", "low", "close", "volume"]).astype({"volume": float})
    fast, slow = (df.close.ewm(span=k, adjust=False, min_periods=k).mean() for k in (10, 20))
    inside = ks.candles(df, fast, slow)["內縮 K 棒"].tolist()        # 用全歷史算出的旗標，切到第 n 日
    full = ks.build(rows, [1.] * len(rows), 0, [], [])["stages"]
    for n in range(80, len(rows) + 1):
        cut = rows[:n]
        cal = [r[0] for r in rows]
        got = ks.build(cut, [1.] * n, 0, [], [], calendar=cal[:n])["plan"]
        assert got["pivot"] == kp.pivot(cut, [1.] * n, inside[:n], cal[:n])
        past = [m for m in full if m[0] <= cut[-1][0].isoformat()]
        assert not past or kp._plain(past[-1][1]) in got["items"][0][2]
        seen.add((got["pivot"] or {}).get("state"))
    assert {"wait", "expired"} <= seen


def test_inside_bar_taken_before_the_eight_mark_cut():
    rows = series()
    result = ks.build(rows, [1.] * len(rows), len(rows) - 1, [], [], calendar=[r[0] for r in rows])
    assert result["plan"]["pivot"] and len(result["candles"]) <= 1


def test_cap_by_average_range():
    assert kp.single_cap(.05) == 7.5 and kp.single_cap(.0499) == 15 and kp.single_cap(None) is None


# --- 整理區的關鍵價（規格 2026-12-30-pattern-page-kell.md §1）---
ZONE = [(30, 30.6, 29.4, 30, 400)] * 5 + [(29.5, 30.2, 29.3, 29.8, 300)] * 4 + [(29.6, 30.4, 29.0, 30, 300), (30.1, 31, 29.9, 30.9, 600)]
POP = 10                                                       # 突破日；前 5 天最高 30.4、最低 29.0


def zone(after=(), adj=None, inside=(), pop=POP):
    rows = [(d, *b) for d, b in zip(DAYS, [*ZONE, *after])]
    return kp.pivot(rows, adj or [1.] * len(rows), [i in inside for i in range(len(rows))], [r[0] for r in rows], pop)


def test_zone_key_is_prior_five_day_range():
    assert kp.BASE_DAYS == ks.PIVOT_DAYS
    p = zone()
    assert (p["kind"], p["key"], p["stop"], p["state"], p["age"]) == ("base", 30.4, 28.95, "broken", 0)
    assert (p["since"], p["day"], p["break_day"]) == (DAYS[5].isoformat(), DAYS[10].isoformat(), DAYS[10].isoformat())
    assert p["price"] == 30.9 and p["distance"] == pytest.approx((30.9 - 28.95) / 30.9) and not p["raised"]
    rows = [(d, *b) for d, b in zip(DAYS, [*ZONE[:-1], (30.1, 31, 28.5, 30.9, 600)])]
    assert kp.pivot(rows, [1.] * 11, [False] * 11, DAYS[:11], POP)["stop"] == 28.95      # 突破當天的低點不算整理區
    assert zone(pop=None) is None and zone(pop=4) is None      # 沒有楔形突破、前面不滿 5 天就沒有


def test_zone_stop_and_expiry():
    ok = (31, 31.5, 29, 31, 300)
    assert zone([ok])["state"] == "broken"                     # 突破當天低點 29.9 不是停損，不上移
    assert zone([(31, 31.5, 28.95, 31, 300)])["state"] == "stopped"      # 盤中碰到就算
    assert zone([ok] * 5)["state"] == "broken" and zone([ok] * 6)["state"] == "expired"
    items, block = items_for(zone([ok] * 6))
    assert check(items, "型態與關鍵價")[2] == f"內縮關鍵價 —，先看圖（{kp._md(DAYS[10])} 突破整理區已逾 5 個交易日）" and block


def test_inside_bar_goes_before_zone_unless_dead_before_the_pop():
    quiet = (30.5, 30.8, 30.2, 30.6, 200)
    assert zone(inside={9})["kind"] == "inside"                # 整理中的內縮棒還有效
    assert zone([quiet], inside={11})["kind"] == "inside"
    p = zone([quiet, (30.5, 30.6, 29.5, 30, 300)], inside={11})
    assert (p["kind"], p["state"]) == ("inside", "stopped")    # 突破後的內縮棒失敗，不拿整理區蓋掉
    assert zone(inside={3})["kind"] == zone(inside={8})["kind"] == "base"        # 突破前就過期、已碰停損的不算

    rows = [(d, 30, 30.5, 29.5, 30, 300) for d in DAYS[:10]] + [(DAYS[10], 30.1, 31, 29.9, 30.9, 600)]
    for i, kind in ((4, "base"), (5, "inside")):               # 都沒碰過停損：到突破那天滿 6 天算過期，5 天還有效
        assert kp.pivot(rows, [1.] * 11, [k == i for k in range(11)], DAYS[:11], POP)["kind"] == kind
    # 突破那天還有效的內縮棒，之後碰停損或過期都不換成停損較低的整理區（2026-12-30 Debugger：3711、5309、6257、4931）
    assert zone(inside={9})["stop"] == 29.9
    assert (zone([(30.5, 30.8, 29.9, 30.5, 300)], inside={9})["kind"], zone([(30.5, 30.8, 29.9, 30.5, 300)], inside={9})["state"]) == ("inside", "stopped")
    for n in range(1, 8):
        for low in (29.9, 30.2):
            p = zone([(30.5, 30.8, low, 30.5, 300)] + [(30.5, 30.8, 30.2, 30.5, 300)] * (n - 1), inside={9})
            assert p["kind"] == "inside" and p["state"] == ("expired" if n > 4 else "stopped" if low == 29.9 else "broken")


def test_broken_then_back_under_the_key_says_so():
    p = zone([(30.8, 30.9, 30, 30.2, 300)])
    assert check(items_for(p, close=30.2)[0], "型態與關鍵價")[2].endswith("30.4，目前又跌回它下面")
    assert "又跌回" not in check(items_for(p, close=30.4)[0], "型態與關鍵價")[2]


def test_zone_text_and_event_conversion():
    items, _ = items_for(zone(), close=30.9)
    assert check(items, "型態與關鍵價")[2] == f"{kp._md(DAYS[10])} 收盤已突破整理區最高價 30.4"
    # 整理期間除權息：之前的高低點先換到突破日的價位
    p = zone(adj=[.9] * 7 + [1.] * 4)
    assert p["key"] == 30.4 and p["stop"] == tick_down(29.3 * .9)
    # 突破後除權息：換到最新價位，留原價
    p = zone([(27.8, 28, 27.5, 27.9, 300)], adj=[.9] * 11 + [1.])
    assert (p["key"], p["stop"], p["raw_key"], p["converted"], p["state"]) == (27.4, 26.05, 30.4, True, "broken")
