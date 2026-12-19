"""12-18 圖牆事前登記。僅用合成行情，不讀正式資料。"""
import numpy as np
import pandas as pd
import pytest

from research.wall_backtests import engine
from research.wall_backtests import rules_kell as kell
from research.wall_backtests import rules_nifeng as nf


def frame(closes):
    prices = np.array(closes, dtype=float)
    return pd.DataFrame(dict(date=pd.bdate_range('2022-01-03', periods=len(prices)),
                             open=prices, high=prices, low=prices, close=prices, volume=2000))


def breakout(tail=()):
    df = frame([94]*101 + [96]*9 + [98]*5 + [100]*5 + [103] + list(tail))
    df.loc[120, ['volume', 'low']] = [4000, 99]
    return df


def test_n0_inclusive_daily_gain_and_volume_exclude_signal_day():
    df = breakout()
    assert nf.signals(df, nf.N0) == {120: ('E1+E2+E3',)}
    df.loc[120, 'volume'] = 3999
    assert not nf.signals(df, nf.N0)
    df.loc[120, 'volume'] = 4000
    df.loc[120, 'close'] = 102.99
    assert not nf.signals(df, nf.N0)


def test_preregistered_one_change_at_a_time():
    assert (engine.START, engine.COST, engine.HORIZON, engine.MAX_DAYS,
            engine.LIQUIDITY, engine.TURNOVER_DAYS) == ('2020-07-01', .00585, 20, 60, 100_000_000, 20)
    assert nf.N0 == dict(volume=2, width=.15, high_days=120, gain=.03, drop=.04,
                         platform_days=20, averages=(5, 10, 20), omit=None)
    assert kell.K0 == dict(reversal=.10, lookback=30, touch=.01, base_days=10, width=.08,
                           pivot_days=3, stop_days=3, exit_ema=20, fast=10, slow=20)

    def differences(groups, key):
        base = groups[key]
        changes = []
        for name, option in groups.items():
            if name != key:
                assert option.keys() == base.keys()
                (one,) = option.items() - base.items()
                changes.append(one)
        assert len(changes) == len(set(changes))
        return set(changes)

    assert differences(nf.GROUPS, 'N0') == {
        ('volume', 1.5), ('volume', 3), ('width', .1), ('width', .2), ('high_days', 60),
        ('high_days', 240), ('drop', .03), ('drop', .05), ('omit', 'platform'), ('omit', 'E2')}
    assert differences(kell.GROUPS, 'K0') == {
        ('reversal', .05), ('reversal', .15), ('exit_ema', 10), ('width', .05),
        ('width', .12), ('pivot_days', 1), ('pivot_days', 5)}


def test_n0_previous_windows_strict_breakout_ma_and_raw_liquidity():
    df = breakout()
    df['raw_close'] = 50.
    assert nf.signals(df, nf.N0)
    df.loc[100, 'raw_close'] = 49
    assert not nf.signals(df, nf.N0)   # excludes today
    df.loc[100, 'raw_close'] = 50
    df.loc[0, 'high'] = 103
    assert not nf.signals(df, nf.N0)
    assert nf.signals(df, nf.GROUPS['N-E1E3'])
    df.loc[119, 'high'] = 103
    assert not nf.signals(df, nf.GROUPS['N-E1E3'])
    df = breakout()
    df.loc[115, 'close'] = 104   # MA5 slopes down
    assert not nf.signals(df, nf.GROUPS['N-E1E3'])
    df = breakout()
    df.loc[100, 'close'] = 86
    assert not nf.signals(df, nf.N0)
    df.loc[100, 'close'] = np.nan
    assert not nf.signals(df, nf.N0)


def test_k0_first_events_and_expiry_do_not_repeat():
    df = frame([100]*40+[80, 101, 102, 102, 102])
    df.loc[42:44, 'low'] = 98
    assert kell.signals(df, kell.K0) == {41: ('wedge',), 42: ('retest',)}
    assert not kell.signals(frame([100]*40+[91, 101]), kell.K0)
    assert 'wedge' in kell.signals(frame([100]*40+[80]+[87]*29+[102]), kell.K0)[70]
    assert 'wedge' not in kell.signals(frame([100]*40+[80]+[87]*30+[102]), kell.K0).get(71, ())


def test_k0_base_inclusive_width_and_strict_breakout():
    df = frame([90]*31 + [100]*10 + [109])
    df.loc[31, 'high'] = 108
    assert kell.signals(df, kell.K0) == {41: ('base',)}
    df.loc[31, 'high'] = 108.01
    assert not kell.signals(df, kell.K0)
    df.loc[31, 'high'] = 108
    df.loc[41, 'close'] = 108
    assert not kell.signals(df, kell.K0)


def test_n0_stop_gap_exit_and_no_second_position():
    df = breakout([109, 96, 102])
    df.loc[121, ['open','low','volume']] = [105, 104, 5000]
    df.loc[122, 'low'] = 95
    result = nf.backtest(df, nf.N0)
    assert result.signals == {120: ('E1+E2+E3',), 121: ('E1+E2+E3',)}
    trade, = result.trades
    assert (trade.entry, trade.price, trade.exit, trade.fill, trade.reason) == (121, 105, 122, 96, 'stop')
    assert trade.stop == 99
    assert trade.r == -1.5
    assert trade.net == pytest.approx(96/105 - 1 - .00585)


def test_n0_black_candle_all_three_on_one_close_and_exit_next_open():
    df = breakout([110]*6 + [105.6, 102])
    df.loc[127, ['high','open']] = [110, 110]
    df.loc[120, 'low'] = 90
    trade, = nf.backtest(df, nf.N0).trades
    assert (trade.exit, trade.fill, trade.reason) == (128, 102, 'three')
    df.loc[127, 'open'] = 105.6
    assert nf.backtest(df, nf.N0).trades[0].exit is None
    df.loc[127, ['open', 'close']] = [110, 105.61]
    assert nf.backtest(df, nf.N0).trades[0].exit is None


def test_n0_exact_holding_cap_and_incomplete_tail():
    df = breakout([104]*60+[97])
    trade, = nf.backtest(df, nf.N0).trades
    assert (trade.exit, trade.fill, trade.days, trade.reason) == (180, 104, 60, 'time')
    assert nf.backtest(df.iloc[:-2], nf.N0).trades[0].exit is None


@pytest.mark.parametrize("last,expected_exit", [
    (20.75, 128), (20.80, None), (np.nextafter(20.80, 0), None), (20.85, None),
])
def test_n0_ma5_requires_an_actual_decline(last, expected_exit):
    # 末日跌逾 4% 且收在 MA5 下。換入和移出同為 20.80 時兩日均線同為 21.74。
    d = frame([19.] * 120 + [20., 20.1, 20.8, 21.7, 21.4, 21.9, 22.9, last, 21.15])
    d["volume"] = 8000
    d.loc[120, ["open", "low", "volume"]] = [19.3, 19.1, 16000]
    d.loc[127, ["open", "high"]] = [22.9, 23.2]
    t, = nf.backtest(d, nf.N0).trades
    assert t.exit == expected_exit
    if expected_exit is not None:
        assert (t.fill, t.reason) == (21.15, "three")


def test_locked_buy_cancel_and_sell_postpone_even_after_recovery():
    df = breakout([113, 106, 93, 96, 102])
    df['locked_up'] = df['locked_down'] = False
    df.loc[121, 'locked_up'] = True
    result = nf.backtest(df, nf.N0)
    assert result.locked_buys == 1 and not result.trades
    df.loc[121, 'locked_up'] = False
    df.loc[123:124, 'locked_down'] = True
    trade, = nf.backtest(df, nf.N0).trades
    assert (trade.exit, trade.fill, trade.delayed, trade.reason) == (125, 102, 2, 'stop')


def wedge(tail):
    return frame([100]*40 + [80, 101] + list(tail))


def test_k0_pivot_expiry_stop_raised_on_second_day():
    df = wedge([100, 100, 103, 99])
    df.loc[44, ['open', 'low']] = [100, 98]
    df.loc[45, 'low'] = 97
    trade, = kell.backtest(df, kell.K0).trades
    assert (trade.signal, trade.entry, trade.price, trade.stop) == (41, 44, 101, 80)
    assert (trade.exit, trade.fill, trade.reason) == (45, 98, 'stop')
    assert not kell.backtest(df, kell.GROUPS['K-pivot1']).trades
    df = wedge([100,100,100,105])
    assert not kell.backtest(df, kell.K0).trades
    assert kell.backtest(df, kell.GROUPS['K-pivot5']).trades[0].price == 105


def test_k0_ema_only_from_third_day_and_target_is_observation():
    df = wedge([102, 96, 96, 97])
    df.loc[42, 'low'] = 88
    df.loc[43, 'high'] = 170
    trade, = kell.backtest(df, kell.K0).trades
    assert trade.hit3r
    assert (trade.exit, trade.fill, trade.reason) == (45, 97, 'ema')
    df.loc[43, 'high'] = 167.99
    assert not kell.backtest(df, kell.K0).trades[0].hit3r


@pytest.mark.parametrize("high,expected", [
    (21.50, False), (21.55 - 1e-9, False), (21.55, True), (21.60, True),
])
def test_k0_high_exactly_at_3r_counts(high, expected):
    # 樞紐 20.50，初停 20.15，3R 應為 21.55，當天高點不影響隔天停損。
    d = frame([19.5] * 40 + [20.15] * 10 + [20.45, 21., 20.40])
    d["volume"] = 9000
    d.loc[50, "high"] = 20.50
    d.loc[51, ["open", "high", "low"]] = [20.50, high, 20.35]
    d.loc[52, "low"] = 20.25
    t, = kell.backtest(d, kell.K0).trades
    assert (t.exit, t.fill, t.reason) == (52, 20.35, "stop")
    assert t.hit3r is expected


@pytest.mark.parametrize("opening,expected", [(21.50, None), (21.55, True)])
def test_open_at_3r_precedes_intraday_stop(opening, expected):
    d = frame([19.5] * 40 + [20.15] * 10 + [20.45, 20.50, 20.25])
    d["volume"] = 9000
    d.loc[50, "high"] = 20.50
    d.loc[51, "low"] = 20.35
    d.loc[52, ["open", "high"]] = [opening, 21.60]
    t, = kell.backtest(d, kell.K0).trades
    assert (t.exit, t.fill) == (52, 20.35)
    assert t.hit3r is expected


def test_panel_correct_prices_events_and_raw_limits():
    from research.wall_backtests.bt_wall import prepare_panel

    a = frame([100, 100, 55, 49.5, 55])
    a['stock_id'] = '0010'
    # 首筆事件 50 的官方漲停用 55。第二筆基準與參考不同，官方價優先。
    ev = pd.DataFrame(dict(stock_id=['0010','0010'], date=[a.date[2], a.date[4]],
                           pre_close=[100, 49.5], ref=[49, 49], base=[50, 49.5],
                           limit_up=[55, 55]))
    a.loc[4, ['open','high','low','close']] = 55
    p = prepare_panel(a, ev)
    assert list(p.close) == [50, 50, 55, 49.5, 55]
    assert list(p.raw_close) == [100, 100, 55, 49.5, 55]
    assert list(p.volume) == [2000]*5
    assert list(p.locked_up) == [False, False, True, False, True]
    assert list(p.locked_down) == [False, False, False, True, False]
    assert p.limit_up.iloc[2]
    assert list(a.close) == [100, 100, 55, 49.5, 55]


def test_pool_uses_same_entry_horizon_raw_liquidity_and_sector_rank():
    from research.wall_backtests.bt_wall import prepare_panel

    a = frame([100]*121 + [105]*20)
    b = frame([100]*121 + [99]*20)
    c = frame([100]*121 + [200]*20)
    c['volume'] = 1  # 不能列入指標母體，族群排行則包含它
    panel = pd.concat([a.assign(stock_id='A'), b.assign(stock_id='B'),
                       c.assign(stock_id='C')], ignore_index=True)
    panel['meta_sector'] = '同族群'
    panel.loc[panel.date == a.date[121], 'open'] = 100
    panel.loc[panel.date == a.date[121], "high"] = 200
    panel.loc[panel.date == a.date[121], "low"] = 99
    f = prepare_panel(panel, None)
    aa = f.loc[f.stock_id=='A'].reset_index(drop=True)
    assert aa.pool20[121] == pytest.approx(.02)
    assert aa.end20[121] == 105
    assert pd.isna(aa.pool20[122])
    assert not aa.leader[121]
    assert aa.leader[120]   # 並列
    assert aa.regime[121] == '未知'


def test_reader_smoke_is_readonly_and_missing_inputs_block_formal(tmp_path):
    import duckdb
    from research.wall_backtests.bt_wall import load_market

    db = tmp_path / 'screener.db'
    prices = breakout([104]*25).assign(stock_id='0010')
    with duckdb.connect(str(db)) as con:
        con.execute('create table daily_prices as select * from prices')
    pd.DataFrame([{'stock_id':'0010','meta_sector':'AB'}]).to_csv(
        tmp_path/'stock_universe.csv', index=False)
    before = db.read_bytes()
    panel, notes = load_market(tmp_path, None, formal=False)
    assert panel.stock_id.iloc[0] == '0010'
    assert '未還原' in notes and '加權' in notes
    assert db.read_bytes() == before
    with pytest.raises((ValueError, FileNotFoundError)):
        load_market(tmp_path, None, formal=True)
    assert db.read_bytes() == before


def test_missing_db_does_not_create_file(tmp_path):
    from research.wall_backtests.bt_wall import load_market
    with pytest.raises(Exception, match='screener.db'):
        load_market(tmp_path, None, formal=False)
    assert not (tmp_path/'screener.db').exists()


def test_sector_first_excludes_unknowns_and_regime_includes_today():
    from research.wall_backtests.bt_wall import prepare_panel

    d = frame([99]*60+[100]).assign(stock_id='AAA')
    p = prepare_panel(d, None, d[['date','close']])
    assert p.leader.isna().all()
    assert list(p.regime.tail(3)) == ['未知','季線下','季線上']


def test_separate_reports_include_open_trades_and_no_invented_future(tmp_path):
    from research.wall_backtests.bt_wall import prepare_panel, run
    p = prepare_panel(breakout([104]*60).assign(stock_id='0010', meta_sector='A'), None)
    run(p, tmp_path, '測試行情', formal=False)
    for name, group, count in [('nifeng','N0',11), ('kell','K0',8)]:
        md = (tmp_path/f'wall_{name}.md').read_text()
        assert '筆電試跑，非結論' in md and f'共試 {count} 組參數' in md
        assert '樣本太少' in md and '倖存者' in md and '手算' in md
        table = pd.read_csv(tmp_path/f'wall_{name}.csv', dtype={'stock_id':str})
        assert set(table['mode']) == {'筆電試跑，非結論'}
        assert len(table.loc[table.kind=='summary']) == count
        assert set(table.group.str[0]) == {group[0]}
        if name=='nifeng':
            row, = table.loc[(table.kind=='trade') & (table.group==group)].itertuples()
            assert row.exit_reason == 'time'
            assert row.holding_days == 60
            assert row.net == pytest.approx(-.00585)
            assert row.excess20 == pytest.approx(0)
            assert row.stock_id == '0010'
    # 以截短資料重建未來欄位，不能從完整行情取尾段評分
    short = prepare_panel(breakout([104]*7).assign(stock_id='0010'), None)
    run(short, tmp_path, '測試行情', formal=False)
    table = pd.read_csv(tmp_path/'wall_nifeng.csv')
    rows = table.loc[table.group=='N0']
    assert rows.loc[rows.kind=='trade', ['exit_date','excess20','net']].isna().all().all()
    assert rows.loc[rows.kind=='summary','n'].iloc[0] == 0


def test_n_e2e3_removes_only_platform_keeps_gain_and_volume():
    df = breakout()
    df.loc[100, ['open','low','close']] = 85
    assert not nf.signals(df, nf.N0)
    for vol, close, expected in [(4000,103,True), (3999,103,False), (4000,102.99,False)]:
        df.loc[120, ['volume','close']] = [vol,close]
        assert bool(nf.signals(df, nf.GROUPS['N-E2E3'])) == expected


def test_no_red_body_required_no_upper_wick_exclusion():
    df = breakout()
    df.loc[120, ['open','high']] = [105,109]
    assert nf.signals(df, nf.N0)


def test_kell_pivot_exact_delayed_ema_and_gap_cancel():
    df = wedge([101,102,103,104])
    result = kell.backtest(df, kell.K0)
    assert result.trades[0].entry == 42
    df['locked_up'] = df.index == 42
    blocked = kell.backtest(df, kell.K0)
    assert blocked.locked_buys == 1
    assert all(t.signal != 41 for t in blocked.trades)


def test_each_signal_depends_only_on_its_prefix():
    for df, rules, group in ((wedge([107,106,105,108,110,105]), kell, kell.K0),
                             (breakout([104,105,104,98,99]), nf, nf.N0)):
        for n in range(len(df)-6, len(df)):
            original = rules.signals(df.iloc[:n], group)
            assert {i:s for i,s in rules.signals(df,group).items() if i<n} == original


def test_kell_touches_3r_and_stop_intraday_needs_unknown_order():
    df = wedge([102, 98])
    df.loc[42, 'low'] = 90
    df.loc[43, ['low','high']] = [86, 172]
    t, = kell.backtest(df, kell.K0).trades
    assert t.hit3r is None
    assert t.fill == 90


def test_kell_same_bar_ambiguity_not_counted_on_gap_open():
    df = wedge([102])
    df.loc[42, ['open','low']] = [99,79]
    t, = kell.backtest(df, kell.K0).trades
    assert t.ambiguous
    df.loc[42, 'open'] = 102
    t, = kell.backtest(df, kell.K0).trades
    assert not t.ambiguous


@pytest.mark.parametrize("opening,high,expected", [
    (98., 103., None), (99., 103., None), (99.5, 103., None), (98., 102.5, False),
])
def test_kell_intraday_entry_stop_and_3r_order_in_report(tmp_path, opening, high, expected):
    from research.wall_backtests.bt_wall import prepare_panel, run

    d = frame([96.] * 40 + [99.] * 10 + [100., 101.]).assign(stock_id="0001")
    d.loc[51, ["open", "high", "low"]] = [opening, high, 98.]
    panel = prepare_panel(d, None)
    t, = kell.backtest(panel, kell.K0).trades
    assert t.ambiguous and t.price == 100 and t.stop == 99
    assert (t.entry, t.exit, t.reason, t.fill) == (51, 51, "stop", min(opening, 99))
    assert t.hit3r is expected
    run(panel, tmp_path, "合成行情", formal=False)
    report = pd.read_csv(tmp_path / "wall_kell.csv", dtype={"hit3r": str}, keep_default_na=False)
    main = report[report.group == "K0"]
    assert main.loc[main.kind == "trade", "hit3r"].item() == ("" if expected is None else "False")
    summary = main[main.kind == "summary"].iloc[0]
    assert float(summary.unknown3r) == int(expected is None)
    assert float(summary.hits3r) == 0


@pytest.mark.parametrize("opening", [98., 99.5])
def test_kell_overnight_position_stops_at_open_before_3r(opening):
    d = frame([96.] * 40 + [99.] * 10 + [100., 100., 101.])
    d.loc[51, "low"] = 99.5
    d.loc[52, ["open", "high", "low"]] = [opening, 103., 98.]
    t, = kell.backtest(d, kell.K0).trades
    assert (t.entry, t.exit, t.reason, t.fill) == (51, 52, "stop", opening)
    assert not t.ambiguous and t.hit3r is False


def test_n0_volume_average_uses_prior_twenty_raw_values_not_fractional_window():
    df = breakout()
    df.loc[100, 'volume'] = 0
    df.loc[120, 'volume'] = 3800
    assert nf.signals(df, nf.N0)   # (19 × 2000 + 0) / 20 × 2
    df.loc[120, 'volume'] = 3799
    assert not nf.signals(df, nf.N0)


def test_trigger_and_delayed_exit_during_one_price_sessions():
    from research.wall_backtests.bt_wall import prepare_panel

    d = breakout([110, 99, 89.1, 94])
    d['stock_id'] = '0010'
    p = prepare_panel(d, None)
    t, = nf.backtest(p, nf.N0).trades
    assert t.exit==124 and t.fill==94 and t.delayed==2
    # 昨收 103 的漲停價為 113，不能直接把 113.3 當成漲停
    d.loc[121,['open','high','low','close']]=113
    assert nf.backtest(prepare_panel(d,None), nf.N0).locked_buys==1


def test_no_exit_on_ema_early_or_exit_day_high_after_exit():
    df = wedge([102, 96, 96, 97])
    df.loc[42, 'low'] = 88
    df.loc[45, 'high'] = 190
    trade, = kell.backtest(df, kell.K0).trades
    assert (trade.exit, trade.reason, trade.hit3r) == (45,'ema',False)


def test_no_signal_volume_missing_start_boundary_or_stock_halted():
    df = breakout()
    df.date=pd.bdate_range(end='2020-07-01', periods=121)
    assert nf.signals(df,nf.N0)
    df.date-=pd.Timedelta(days=1)
    assert not nf.signals(df,nf.N0)
    df = breakout()
    df.loc[112,'volume']=np.nan
    assert not nf.signals(df,nf.N0)
    df = breakout([104])
    df.loc[121,'volume']=0
    assert not nf.backtest(df,nf.N0).trades


def test_kell_first_touch_not_second_after_first_fails_liquidity():
    d = wedge([102,102,103,105])
    d.loc[42:45,'low'] = 98
    assert 'retest' in kell.signals(d,kell.K0)[42]
    d.loc[42,'volume'] = 0
    assert not any("retest" in v for v in kell.signals(d,kell.K0).values())


def test_twenty_day_entry_price_is_not_signal_close():
    from research.wall_backtests.bt_wall import prepare_panel
    from research.wall_backtests.reports import Sample,collect

    d = frame([100]*130+[80,101,102]+[105]*19)
    d.loc[132,['open','low']] = [100,100]
    p = prepare_panel(d.assign(stock_id='0001'), None)
    s = Sample()
    collect(s,p,kell.backtest(p,kell.K0))
    assert s.rows[0]['entry_price']==101
    assert s.rows[0]['excess20']==pytest.approx(105/101-105/100)


def test_kell_retest_at_boundary_and_at_30th_day():
    d = wedge(list(np.arange(106,136,dtype=float)))
    fast = d.close.ewm(span=10,adjust=False).mean().iloc[-1]
    d.loc[71,'low'] = fast * 1.01
    assert 'retest' in kell.signals(d,kell.K0)[71]
    d.loc[71,'low'] += .0001
    assert 'retest' not in kell.signals(d,kell.K0).get(71,())


def test_n0_width_fifteen_percent_equality():
    d = frame([99]*100 + [100]*10 + [108]*5 + [115]*5 + [119])
    d.loc[120, 'volume']=4000
    assert nf.signals(d,nf.N0)
    d.loc[100, ['open','low','close']]=99
    assert not nf.signals(d,nf.N0)


def test_kell_incomplete_three_day_and_3r_entry_limit():
    d = wedge([100,100,100,100])
    assert not kell.backtest(d,kell.K0).trades
    d.loc[44,'high']=101
    t,=kell.backtest(d,kell.K0).trades
    assert (t.entry,t.price)==(44,101)


def test_open_tail_and_same_day_overlaps_do_not_inflate_subgroups(tmp_path):
    from research.wall_backtests.bt_wall import prepare_panel,run
    d=wedge([102,103,104,106,107,108,110,112])
    p=prepare_panel(d.assign(stock_id='0020',meta_sector='A'),None)
    run(p,tmp_path,'合成資料',formal=False)
    table=pd.read_csv(tmp_path/'wall_kell.csv')
    group=table.loc[table.group=='K0']
    assert group.loc[group.kind=='summary','entries'].item()==1
    for dimension in ('year','setup','regime','limit_up'):
        assert group.loc[group.dimension==dimension,'entries'].sum()==1


def test_missing_benchmark_coverage_is_visible():
    from research.wall_backtests.bt_wall import prepare_panel
    p=prepare_panel(breakout([106]*25).assign(stock_id='0010'),None)
    assert p.pool_n[121] == 1
    assert p.pool_n.iloc[-1] == 0


def test_locked_open_with_no_volume_is_counted_and_exit_is_queued():
    from research.wall_backtests.bt_wall import prepare_panel

    d = breakout([113, 104]).assign(stock_id="A")
    d.loc[121, "volume"] = 0
    result = nf.backtest(prepare_panel(d, None), nf.N0)
    assert (result.locked_buys, result.expired, result.trades) == (1, 0, [])

    d = breakout([110, 99, 104]).assign(stock_id="A")
    d.loc[122, "volume"] = 0
    t, = nf.backtest(prepare_panel(d, None), nf.N0).trades
    assert (t.exit, t.fill, t.delayed) == (123, 104, 1)


def test_limit_group_is_signal_close_not_fill_or_full_day_lock(tmp_path):
    from research.wall_backtests.bt_wall import prepare_panel, run

    d = breakout([111, 112]).assign(stock_id="0010")
    d.loc[120, ["open", "high", "close"]] = [101, 110, 110]
    panel = prepare_panel(d, None)
    assert panel.limit_up[120] and not panel.locked_up[120]
    assert not panel.limit_up[121]
    run(panel, tmp_path, "合成行情", formal=False)
    t = pd.read_csv(tmp_path / "wall_nifeng.csv")
    sub = t[(t.group == "N0") & (t.dimension == "limit_up")]
    assert dict(zip(sub.value, sub.entries)) == {"True": 1, "False": 0}
    report = (tmp_path / "wall_nifeng.md").read_text()
    assert "訊號日漲停" in report
