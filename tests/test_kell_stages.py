import numpy as np
import pandas as pd
import pytest
from processors import kell_stages as ks


def bars(values):
    return [[str(d.date()),c,c,c,c,100] for c,d in zip(values,pd.bdate_range('2025-01-01',periods=len(values)))]


def test_full_history_ema_and_no_future():
    rows = bars([90]*90+[120]*20+[80,110,110,105,125,70]+[120]*20)
    full = ks.build(rows, [1]*len(rows), 35, [], [])
    for end in (111,112,113,114,115,116):
        partial = ks.build(rows[:end], [1]*end, 35, [], [])
        assert partial['stages']==[p for p in full['stages'] if p[0]<=rows[end-1][0]]
        assert partial['ema']==full['ema'][:end-35]
    assert {'反轉延伸','楔形突破','衰竭延伸','楔形回落'} <= {p[1] for p in full['stages']}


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


@pytest.mark.parametrize("close,label", [
    (90, "反轉延伸"), (90.001, None), (110, "衰竭延伸"), (109.999, None)
])
def test_extension_boundaries_ignore_liquidity(close, label):
    df = pd.DataFrame({"close": [100., close, close]})
    f = dict(fast=pd.Series([100.]*3), slow=pd.Series([100.]*3),
             above=np.zeros(3, bool), touch=np.zeros(3, bool),
             base=pd.Series([False]*3), width=pd.Series([0.]*3))
    marks, _ = ks._stages(df, f)
    assert marks == ([(1, label)] if label else [])


@pytest.mark.parametrize("wait,close,drops", [(30,99,True), (31,99,False), (30,100,False)])
def test_first_drop_within_window(wait, close, drops):
    values = [110]+[100]*(wait-1)+[close,99]
    n = len(values)
    df = pd.DataFrame({"close": values})
    f = dict(fast=pd.Series([100.]*n), slow=pd.Series([100.]*n),
             above=np.zeros(n, bool), touch=np.zeros(n, bool),
             base=pd.Series([False]*n), width=pd.Series([0.]*n))
    marks, _ = ks._stages(df, f)
    assert [i for i,label in marks if label == "楔形回落"] == ([wait] if drops else [])


def test_retest_and_base_numbering_reset():
    values = [90,102,100]+[102]*12+[90,102]
    n = len(values)
    df = pd.DataFrame({"close":values})
    f = dict(fast=pd.Series([100.]*n), slow=pd.Series([100.]*n),
             above=df.close.gt(100).to_numpy(), touch=df.close.eq(100).to_numpy(),
             base=pd.Series([i in (3,8,9,16) for i in range(n)]), width=pd.Series([.08]*n))
    marks, start = ks._stages(df, f)
    assert marks == [(0,'反轉延伸'),(1,'楔形突破'),(2,'EMA 回抽站回'),
                     (3,'底部突破 1'),(9,'底部突破 2'),(15,'反轉延伸'),
                     (16,'楔形突破'),(16,'底部突破 1')]
    assert start == 15


@pytest.mark.parametrize("label,last,ok", [
    ("內縮 K 棒", (103,105,102,104,99), True),
    ("內縮 K 棒", (103,105,102.01,104,99), False),
    ("內縮 K 棒", (103,105,102,104,100), False),
    ("內縮 K 棒", (103,105,102,104,None), False),
    ("外側反轉", (100,107,97,106.01,100), True),
    ("外側反轉", (100,107,98,106.01,100), False),
    ("外側反轉", (100,107,97,106,100), False),
    ("突破缺口", (107,108,107,107,150), True),
    ("突破缺口", (107,108,107,107,149), False),
    ("突破缺口", (107,108,106,107,150), False),
])
def test_candle_boundaries(label,last,ok):
    df = pd.DataFrame([(100,106,98,105,100)]*20 + [last],
                      columns=['open','high','low','close','volume'])
    fast = pd.Series([100.]*len(df))
    assert bool(ks.candles(df,fast,fast-1)[label].iloc[-1]) is ok
    if label != "突破缺口":
        assert not ks.candles(df,fast,fast)[label].iloc[-1]


def test_weekly_first_second_reset_and_priority():
    price = 100*1.07*9 / (11-2*1.07)
    for delta, n in [(-.00001,0),(0,1),(.00001,1)]:
        assert ks.weekly([100]*60,bars([price+delta]))["count"] == n
    w = ks.weekly([100]*60,bars([115,118,107,130]))
    assert w["count"] == 2
    assert ks.combined(w, "衰竭延伸") == "週線第 2 次延伸，日線突破較容易失敗"
    assert ks.weekly([100]*60,bars([115,118,107,130,80,140]))["count"] == 1
    assert ks.combined(dict(count=0,below=True),"底部突破 2") == "日線轉強，週線還在 10 週線下"
    assert ks.combined(dict(count=0,below=False),"楔形突破") == "日線、週線同向"
    assert ks.combined(dict(count=0,below=False),"衰竭延伸") == "日線已延伸，週線還沒"
    assert ks.combined(dict(count=0,below=False),"") == "週線在 10 週線上，日線還沒轉強"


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
