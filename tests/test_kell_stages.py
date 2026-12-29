import numpy as np
import pandas as pd
import pytest
from processors import kell_stages as ks


def bars(values):
    return [[str(d.date()),c,c,c,c,100] for c,d in zip(values,pd.bdate_range('2025-01-01',periods=len(values)))]


def test_full_history_ema_and_no_future():
    rows = bars([90]*90+[120]*20+[80,110,110,105,125,70]+[120]*20+[70]*6+[130]*3)
    full = ks.build(rows, [1]*len(rows), 35, [], [])
    for end in (111,112,113,114,115,116):
        partial = ks.build(rows[:end], [1]*end, 35, [], [])
        assert partial['stages']==[p for p in full['stages'] if p[0]<=rows[end-1][0]]
        assert partial['ema']==full['ema'][:end-35]
    assert {'反轉延伸','站回均線','衰竭延伸','楔形回落'} <= {p[1] for p in full['stages']}


def test_adjusted_ema_plotted_in_actual_prices():
    rows=bars([100]*100+[50]*21)
    result=ks.build(rows,[.5]*100+[1]*21,90,[],[])
    assert result['ema'][9]==[100,100] and result['ema'][10]==[50,50]
    assert not result['stages']
    assert result['liquid'] is False


@pytest.mark.parametrize('latest,want',[(106,False),(109,True)])
def test_week_warmup(latest,want):
    w=ks.weekly([100]*90,bars([latest]))
    assert bool(w['count']) == want
    assert w['distance']==pytest.approx((latest/(100+(latest-100)*2/11)-1)*100,abs=.01)
    assert ks.weekly([], bars([100])) is None


def frame(closes, spread=.01, volume=100.):
    """收盤序列 → 高低各差 spread／2 的 K 棒（單日振幅約 spread）。"""
    c = pd.Series(closes, dtype=float)
    return pd.DataFrame(dict(open=c, high=c*(1+spread/2), low=c*(1-spread/2), close=c, volume=volume))


def raw(df, **lines):
    fast, slow = ks.averages(df)
    return ks._stages(df, lines.get("fast", fast), lines.get("slow", slow))[0]


def stages(df, **lines):
    return [(i, label) for i, label, _ in raw(df, **lines) if "延伸" not in label]


def why(df):
    return {i: reason for i, _, reason in raw(df) if reason}


UP = [100*1.004**k for k in range(60)]                       # 緩漲，收在兩條 EMA 上
DOWN = [UP[-1]*.975**k for k in range(1, 9)]                 # 回檔，離 10 日 EMA 超過 5%
TIGHT = [DOWN[-1]*(1+.002*(k % 2)) for k in range(12)]       # 窄幅整理，兩條 EMA 靠攏


def test_wedge_needs_a_tight_base_below_the_averages():
    good = frame([*UP, *DOWN, *TIGHT, UP[-1]])
    assert [s for _, s in stages(good)] == ["楔形回落", "楔形突破"]
    # 沒有整理、急跌後直接彈上去：只是站回
    spike = frame([*UP, *DOWN, UP[-1]*.95, UP[-1]*1.02])
    assert [s for _, s in stages(spike)] == ["楔形回落", "站回均線"]
    assert "沒有先窄幅整理" in next(iter(why(spike).values()))


def test_shallow_pullback_is_not_a_wedge():
    shallow = frame([*UP, *[UP[-1]*.955]*12, UP[-1]*1.02])
    assert [s for _, s in stages(shallow)] == ["楔形回落", "站回均線"]
    assert "回檔不夠深" in next(iter(why(shallow).values()))


def flat_lines(closes, spread=.01):
    """EMA 固定 100，單獨測界線。"""
    df = frame(closes, spread)
    line = pd.Series([100.]*len(df))
    return df, dict(fast=line, slow=line)


def test_reclaim_must_break_the_five_day_high():
    closes = [101]*30 + [94]*3 + [98, 99.8, 99.8, 99.8, 99.8]
    df, f = flat_lines([*closes, 100.2])                     # 站上均線但沒過前 5 日最高 100.299
    assert "站回均線" not in [s for _, s in stages(df, **f)] and "楔形突破" not in [s for _, s in stages(df, **f)]
    df, f = flat_lines([*closes, 100.4])
    assert stages(df, **f)[-1][1] in ("站回均線", "楔形突破")


@pytest.mark.parametrize("days,label", [(4, "站回均線"), (5, "楔形突破")])
def test_wedge_needs_five_days_after_the_drop(days, label):
    # 跌破那天算第 0 天；前 5 日含跌破當天，所以振幅都放在允許範圍內
    df, f = flat_lines([101]*30 + [94.8]*days + [104], .04)
    assert stages(df, **f) == [(30, "楔形回落"), (30+days, label)]
    assert ("離跌破不到 5 個交易日" in raw(df, **f)[-1][2]) is (days < 5)


@pytest.mark.parametrize("low,label", [(95, "楔形突破"), (95.01, "站回均線")])
def test_wedge_depth_boundary(low, label):
    df, f = flat_lines([101]*30 + [low]*8 + [101], .04)
    assert stages(df, **f)[-1] == (38, label)


@pytest.mark.parametrize("high,typical,label", [
    (1.08, .06, "楔形突破"), (1.0801, .06, "站回均線"),        # 上限 8%
    (1.06, .04, "楔形突破"), (1.0601, .04, "站回均線"),        # 平常振幅 1.5 倍
])
def test_wedge_width_boundaries(high, typical, label):
    df, f = flat_lines([101]*30 + [92]*8 + [101])
    df.loc[:32, "low"] = 100.                                 # 整理前的平常振幅
    df.loc[:32, "high"] = 100*(1+typical)
    df.loc[30, ["low"]] = 90.
    df.loc[30:32, "high"] = df.loc[30:32, "low"]*(1+typical)
    df.loc[33:37, "low"], df.loc[33:37, "high"] = 90., 90*high
    assert stages(df, **f)[-1] == (38, label)


def test_wedge_blocked_while_averages_spread_apart():
    df, _ = flat_lines([101]*30 + [92]*8 + [101], .04)
    slow = pd.Series([100.]*len(df))
    wide = pd.Series([100.]*30 + [100-.4*k for k in range(1, 10)])
    assert stages(df, fast=wide, slow=slow)[-1][1] == "站回均線"
    assert "兩條均線還在拉開" in raw(df, fast=wide, slow=slow)[-1][2]
    narrowing = pd.Series([100.]*30 + [98, 98.2, 98.4, 98.5, 98.6, 98.7, 98.8, 98.9, 99.])
    assert stages(df, fast=narrowing, slow=slow)[-1][1] == "楔形突破"


@pytest.mark.parametrize("close,drops", [(98, True), (99.8, False), (100, False)])
def test_drop_needs_both_lines_and_the_five_day_low(close, drops):
    df, f = flat_lines([101]*30 + [close])
    df.loc[25:29, "low"] = 99.
    assert stages(df, **f) == ([(30, "楔形回落")] if drops else [])


def test_quiet_breakdown_resets_the_base_count():
    """2330：沒有先漲太遠，平緩跌破也要歸零（以前一路數到第 9 次）。"""
    base = [101, 101.5]*6
    df, f = flat_lines([*base*3, 104, 104, 101, *base, 105, 98, *[98]*5, 103, 101, *base, 106])
    got = stages(df, **f)
    assert [s for _, s in got if s.startswith("底部")] == ["底部突破 1", "底部突破 2", "底部突破 1"]
    assert [s for _, s in got if not s.startswith("底部")][0] == "楔形回落"


def test_base_count_needs_a_new_base():
    df, f = flat_lines([*[101, 101.5]*10, *[102+k for k in range(9)]])   # 一路往上，不能每幾天加一次
    assert [s for _, s in stages(df, **f)] == ["底部突破 1"]


WEDGE = [101]*30 + [94.8]*6 + [101]


def test_retest_must_leave_the_averages_first():
    df, f = flat_lines([*WEDGE, 101, 101], .04)              # 隔天還貼著均線，不是回抽
    assert stages(df, **f)[-1][1] == "楔形突破"
    df, f = flat_lines([*WEDGE, 105, 101, 105, 101], .04)     # 離開後第一次回來才算，第二次不算
    assert [s for _, s in stages(df, **f)][-2:] == ["楔形突破", "EMA 回抽站回"]
    assert stages(df, **f)[-1][0] == len(WEDGE)+1
    df, f = flat_lines([*WEDGE, 105, 99.5, 105, 101], .04)    # 第一次沒守住就用掉
    assert stages(df, **f)[-1][1] == "楔形突破"


def test_no_retest_after_a_plain_reclaim():
    df, f = flat_lines([101]*30 + [94.8]*2 + [104, 108, 101], .04)
    assert [s for _, s in stages(df, **f)] == ["楔形回落", "站回均線"]


@pytest.mark.parametrize("spread,close,label", [
    (.01, 95, "反轉延伸"), (.01, 95.01, None), (.01, 105, "衰竭延伸"), (.01, 104.99, None),   # 至少 5%
    (.04, 108, "衰竭延伸"), (.04, 107.9, None), (.04, 92, "反轉延伸"), (.04, 92.1, None),      # 振幅 2 倍
])
def test_extension_follows_each_stock(spread, close, label):
    df = frame([100]*30 + [close, close])
    df["high"], df["low"] = 100*(1+spread), 100.
    line = pd.Series([100.]*len(df))
    marks = raw(df, fast=line, slow=line)
    assert [m[:2] for m in marks if "延伸" in m[1]] == ([(30, label)] if label else [])


def test_short_history_has_no_stage_or_limit():
    df = frame([100]*15)
    assert ks._stages(df, *ks.averages(df)) == ([], 0)
    assert pd.isna(ks.far_limit(df).iloc[-1])


def test_marks_never_use_future_days():
    rng = np.random.default_rng(7)
    for _ in range(12):
        df = frame(100*np.cumprod(1+rng.normal(0, .02, 220)), .025)
        full = raw(df)
        assert full
        for n in range(30, 220, 3):
            cut = df.iloc[:n]
            assert raw(cut) == [m for m in full if m[0] < n]


def test_reason_goes_to_the_page_only_for_plain_reclaims():
    rows = [[str(d.date()), c, c*1.005, c*.995, c, 100] for c, d in
            zip([*UP, *DOWN, UP[-1]*.95, UP[-1]*1.02], pd.bdate_range("2025-01-01", periods=70))]
    out = ks.build(rows, [1]*len(rows), 0, [], [])["stages"]
    assert [len(m) for m in out if m[1] == "站回均線"] == [3]
    assert all(len(m) == 2 for m in out if m[1] != "站回均線")


@pytest.mark.parametrize("label,last,ok", [
    ("內縮 K 棒", (103,105,102,104,99), True),
    ("內縮 K 棒", (103,105,102.01,104,99), False),
    ("內縮 K 棒", (103,105,102,104,100), False),
    ("內縮 K 棒", (103,105,102,104,None), False),
])
def test_inside_bar_boundaries(label,last,ok):
    df = pd.DataFrame([(100,106,98,105,100)]*20 + [last],
                      columns=['open','high','low','close','volume'])
    fast = pd.Series([100.]*len(df))
    assert bool(ks.candles(df,fast,fast-1)[label].iloc[-1]) is ok
    assert not ks.candles(df,fast,fast)[label].iloc[-1]


@pytest.mark.parametrize("age,last,ok", [
    (2, (100,102,97,98.5,100), True),      # 跌破昨低後收回昨低上，不必收過昨高
    (5, (100,102,97,98.5,100), True),
    (1, (100,102,97,98.5,100), False),     # 高點就在昨天，還沒回檔
    (6, (100,102,97,98.5,100), False),
    (3, (100,102,98,98.5,100), False),     # 沒跌破昨低
    (3, (100,102,97,98,100), False),       # 只收平昨低
])
def test_outside_reversal_buys_a_short_pullback(age,last,ok):
    df = pd.DataFrame([(100,103,98,100,100)]*20 + [last], columns=['open','high','low','close','volume'], dtype=float)
    df.loc[20-age, "high"] = 106.
    fast = pd.Series([99.]*21)
    assert bool(ks.candles(df,fast,fast-1)["外側反轉"].iloc[-1]) is ok
    assert not ks.candles(df,fast,fast)["外側反轉"].iloc[-1]                   # 不是上升趨勢
    assert not ks.candles(df,fast,fast-.4)["外側反轉"].iloc[-1]                # 收在 20 日 EMA 下
    df.loc[19, "high"] = 106.                                                  # 昨天又到同一個高點，還沒回檔
    assert not ks.candles(df,fast,fast-1)["外側反轉"].iloc[-1]


@pytest.mark.parametrize("last,ok", [((107,108,107,107,150), True), ((107,108,107,107,149), False), ((107,108,106,107,150), False)])
def test_gap_boundaries(last,ok):
    df = pd.DataFrame([(100,106,98,105,100)]*60 + [last], columns=['open','high','low','close','volume'], dtype=float)
    fast = pd.Series([100.]*61)
    assert bool(ks.candles(df,fast,fast)["突破缺口"].iloc[-1]) is ok
    assert not ks.candles(df.iloc[1:],fast.iloc[1:],fast.iloc[1:])["突破缺口"].iloc[-1]      # 不滿 60 日不判斷
    older = df.copy(); older.loc[0, "high"] = 110.                               # 60 日內有更高的
    assert not ks.candles(older,fast,fast)["突破缺口"].iloc[-1]


def test_only_the_first_gap_in_sixty_days():
    day, gap = (100,106,98,105,100), lambda p: (p+1,p+2,p+1,p+1,400)
    df = pd.DataFrame([day]*60 + [gap(106)] + [(107,108,106,107,100)]*21 + [gap(108)],
                      columns=['open','high','low','close','volume'], dtype=float)
    fast = pd.Series([105.]*len(df))
    assert np.flatnonzero(ks.candles(df,fast,fast)["突破缺口"]).tolist() == [60]


def test_weekly_first_second_reset_and_priority():
    price = 100*1.07*9 / (11-2*1.07)
    for delta, n in [(-.00001,0),(0,1),(.00001,1)]:
        assert ks.weekly([100]*60,bars([price+delta]))["count"] == n
    w = ks.weekly([100]*60,bars([115,118,107,130]))
    assert w["count"] == 2
    assert ks.combined(w, "衰竭延伸", False, True) == "週線第 2 次延伸，日線突破較容易失敗"
    assert ks.weekly([100]*60,bars([115,118,107,130,80,140]))["count"] == 1
    assert ks.combined(dict(count=0,below=True),"底部突破 2", False, False) == "日線轉強，週線還在 10 週線下"
    assert ks.combined(dict(count=0,below=False),"楔形突破", False, False) == "日線、週線同向"
    assert ks.combined(dict(count=0,below=False),"衰竭延伸", False, True) == "日線已延伸，週線還沒"
    assert ks.combined(dict(count=0,below=False),"", False, False) == "週線在 10 週線上，日線還沒轉強"
    # 看今天的收盤，不看最後標記：已在兩條均線下不能說轉強，沒有漲太遠不能說已延伸
    assert ks.combined(dict(count=0,below=True),"EMA 回抽站回", True, False) == "週線在 10 週線下"
    assert ks.combined(dict(count=0,below=False),"楔形突破", True, False) == "週線在 10 週線上，日線還沒轉強"
    assert ks.combined(dict(count=0,below=False),"衰竭延伸", False, False) == "週線在 10 週線上，日線漲多後拉回"
    assert ks.combined(dict(count=0,below=False),"衰竭延伸", True, False) == "週線在 10 週線上，日線還沒轉強"


@pytest.mark.parametrize("v,liquid",[(1000,True),(999,False),(None,None)])
def test_previous_turnover_not_signal_day(v,liquid):
    rows = bars([100]*20+[80])
    for row in rows[:-1]:
        row[5]=v
    result=ks.build(rows,[1]*21,0,[],[])
    assert result['liquid'] is liquid
    assert result['stages'][-1][1] == '反轉延伸'


@pytest.mark.parametrize("day,partial", [("2026-12-23", True), ("2026-12-24", False),
                                         ("2026-12-17", True), ("2026-12-18", False)])
def test_week_close_uses_trading_calendar(day, partial):
    rows = bars([100]*30)
    rows[-1][0] = day
    assert ks.build(rows, [1]*len(rows), 0, [], [])["partial"] is partial
