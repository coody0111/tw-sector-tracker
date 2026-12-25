"""形態掃描與個股共用的 Kell 顯示資料。K0 判斷在流動性與成交篩選之前取得。"""
from __future__ import annotations

from datetime import timedelta

import numpy as np
import pandas as pd

from config import is_trading_day
from research.wall_backtests.engine import LIQUIDITY, TURNOVER_DAYS
from research.wall_backtests.rules_kell import K0, first_after, indicators, stage_flags


def week_in_progress(day):
    """收盤後，本週是否還有其他交易日（含補交易日）。"""
    return any(is_trading_day((day + timedelta(days=n)).isoformat())
               for n in range(1, 7 - day.weekday()))


def _pair(fast, slow, start=0):
    return [[round(float(x), 4) if np.isfinite(x) else None for x in pair]
            for pair in zip(fast[start:], slow[start:])]


def weekly(warm, bars):
    if not bars or len(warm) + len(bars) < 20:
        return None
    close = pd.Series([*warm, *(b[4] for b in bars)], dtype=float)
    fast, slow = (close.ewm(span=n, adjust=False, min_periods=n).mean() for n in (10, 20))
    distance = close / fast - 1
    count = 0
    previous = False
    for value, below in zip(distance, close < slow):
        if below:
            # 重置一輪時也要清除前週狀態，當週若仍延伸即為新一輪第一次。
            count, previous = 0, False
        extended = value >= .07 - 1e-12
        if extended and not previous:
            count += 1
        previous = extended
    return dict(distance=float(distance.iloc[-1]*100), below=bool(close.iloc[-1] < fast.iloc[-1]),
                count=count if previous else 0, ema=_pair(fast, slow, len(warm)))


def combined(week, stage):
    if not week:
        return None
    n = week["count"]
    strong = stage.startswith(("楔形突破", "EMA 回抽站回", "底部突破"))
    if n:
        return f"週線第 {n} 次延伸，" + ("日線突破較容易失敗" if n >= 2 else "離均線遠")
    if week["below"]:
        return "日線轉強，週線還在 10 週線下" if strong else "週線在 10 週線下"
    if stage == "衰竭延伸":
        return "日線已延伸，週線還沒"
    return "日線、週線同向" if strong else "週線在 10 週線上，日線還沒轉強"


def candles(df, fast, slow):
    near = (df.low <= np.maximum(fast, slow)*1.02) & (df.close >= np.minimum(fast, slow)*.98)
    trend = (fast > slow) & near
    prev_low, prev_high = df.low.shift(), df.high.shift()
    inside = trend & (df.low >= prev_low) & (df.high <= prev_high) & (df.volume < df.volume.shift())
    outside = trend & (df.low < prev_low) & (df.close > prev_high)
    gap = ((df.low > prev_high) & (df.open > prev_high.rolling(20).max())
           & (df.volume >= df.volume.shift().rolling(20).mean()*1.5)
           & (df.close.shift() <= fast.shift()*1.05))
    return {"內縮 K 棒": inside, "外側反轉": outside, "突破缺口": gap}


def _stages(df, f):
    rev, wedge, retest, base = stage_flags(df, K0, f)
    high = (df.close >= f["fast"]*1.1 - f["fast"]*1e-12).to_numpy()
    below = ((df.close < f["fast"]) & (df.close < f["slow"])).to_numpy()
    drop = first_after(high, below, K0["lookback"])
    marks = []
    run_start = {}
    cycle = 0
    number, last = 0, -6
    for i in np.flatnonzero(rev | high | wedge | drop | retest | base):
        for flags, label in [(rev, "反轉延伸"), (high, "衰竭延伸")]:
            if flags[i] and (not i or not flags[i-1]):
                run_start[label] = i
                marks.append((i, label))
        if wedge[i] or drop[i]:
            cycle = run_start["反轉延伸" if wedge[i] else "衰竭延伸"]
            number, last = 0, -6
            marks.append((i, "楔形突破" if wedge[i] else "楔形回落"))
        if retest[i]:
            marks.append((i, "EMA 回抽站回"))
        if base[i] and i-last > 5:
            number += 1
            last = i
            marks.append((i, f"底部突破 {number}"))
    return marks, cycle


def build(rows, factors, start, warm, weeks, *, scan_args=None, calendar=None):
    """rows 與 factors 為全部歷史。只在輸出時裁切，EMA 逐日除回當日還原乘數。"""
    if not rows or start >= len(rows):
        return None
    df = pd.DataFrame(rows, columns=["date","open","high","low","close","volume"])
    df["date"] = pd.to_datetime(df.date)
    df["volume"] = df.volume.astype(float)
    df["raw_close"] = df.close
    adj = np.asarray(factors, dtype=float)
    for key in ("open", "high", "low", "close"):
        df[key] = df[key] * adj
    f = indicators(df, K0)
    marks, cycle = _stages(df, f)
    def day(i):
        return str(rows[i][0])[:10]

    types = candles(df, f["fast"], f["slow"])
    recent = sorted((i, k) for k, flags in types.items() for i in np.flatnonzero(flags) if i >= start)
    week = weekly(warm, weeks)
    turn = (df.raw_close * df.volume * 1000).shift().rolling(TURNOVER_DAYS).mean().iloc[-1]
    result = dict(date=day(-1), partial=week_in_progress(df.date.iloc[-1].date()), ema=_pair(f["fast"].to_numpy()/adj, f["slow"].to_numpy()/adj, start),
                stages=[[day(i), label] for i, label in marks if i >= start], cycle=day(cycle),
                candles=[[day(i), label] for i, label in recent[-8:]], week=week,
                summary=combined(week, marks[-1][1] if marks else "") if len(df) >= 20 else None,
                liquid=bool(turn >= LIQUIDITY) if np.isfinite(turn) else None)
    if scan_args:
        from processors.kell_scan import scan
        result["scan"] = scan(rows, df, f["fast"], f["slow"], types["內縮 K 棒"], week, *scan_args)
    if calendar:
        from processors.kell_plan import plan
        result["plan"] = plan(rows, df, f["fast"], types["內縮 K 棒"], marks, week,
                              [*warm, *(b[4] for b in weeks)], calendar)
    return result
