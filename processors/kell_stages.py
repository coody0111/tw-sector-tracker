"""形態掃描與個股共用的 Kell 顯示資料。階段規則自成一份，research 的 rules_kell 是已登記的舊回測，不跟著改。"""
from __future__ import annotations

from datetime import timedelta

import numpy as np
import pandas as pd

from config import is_trading_day
from research.wall_backtests.engine import LIQUIDITY, TURNOVER_DAYS
from research.wall_backtests.rules_kell import K0

# 本專案定義，還沒回測；Kell 只給做法、沒有給這些數字
PIVOT_DAYS = 5            # 樞紐、窄幅整理看幾天
PULLBACK = .05            # 楔形突破前，回檔至少離 10 日 EMA 多遠
TIGHT = 1.5               # 整理寬度最多是平常單日振幅的幾倍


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


def combined(week, stage, under, far):
    """頁面最上面那句。under＝目前收在兩條 EMA 下，far＝目前日線漲太遠；都看今天，不看最後標記。"""
    if not week:
        return None
    n = week["count"]
    strong = not under and stage.startswith(("楔形突破", "EMA 回抽站回", "底部突破"))
    if n:
        return f"週線第 {n} 次延伸，" + ("日線突破較容易失敗" if n >= 2 else "離均線遠")
    if week["below"]:
        return "日線轉強，週線還在 10 週線下" if strong else "週線在 10 週線下"
    if far:
        return "日線已延伸，週線還沒"
    if stage == "衰竭延伸" and not under:
        return "週線在 10 週線上，日線漲多後拉回"
    return "日線、週線同向" if strong else "週線在 10 週線上，日線還沒轉強"


def candles(df, fast, slow):
    near = (df.low <= np.maximum(fast, slow)*1.02) & (df.close >= np.minimum(fast, slow)*.98)
    trend = (fast > slow) & near
    prev_low, prev_high = df.low.shift(), df.high.shift()
    inside = trend & (df.low >= prev_low) & (df.high <= prev_high) & (df.volume < df.volume.shift())
    # 回檔 2–5 天：前 10 日最高點落在 2–5 個交易日前（同高取最近一次）
    peak = df.high.shift(2).rolling(4).max()
    pullback = (peak >= prev_high.rolling(10).max()) & (prev_high < peak)
    outside = trend & pullback & (df.low < prev_low) & (df.close > prev_low) & (df.close >= slow)
    gap = ((df.low > prev_high) & (df.open > prev_high.rolling(20).max())
           & (df.volume >= df.volume.shift().rolling(20).mean()*1.5)
           & (df.close.shift() <= fast.shift()*1.05))
    earlier = gap.astype(float).shift().rolling(60, min_periods=1).max().eq(1)
    return {"內縮 K 棒": inside, "外側反轉": outside,
            "突破缺口": gap & (df.open > prev_high.rolling(60).max()) & ~earlier}


def swing(df):
    """平均單日振幅：前 20 日（最高 ÷ 最低 − 1）平均，不含今天。"""
    return (df.high / df.low - 1).shift().rolling(20).mean()


def far_limit(df):
    """離 10 日 EMA 多遠算延伸：至少 5%，波動大的股票用平均單日振幅的 2 倍。資料不足是 NaN。"""
    typical = swing(df) * 2
    return typical.clip(lower=.05)


def averages(df):
    """(10 日, 20 日 EMA)，不足天數是 NaN。"""
    return tuple(df.close.ewm(span=n, adjust=False, min_periods=n).mean() for n in (K0["fast"], K0["slow"]))


def _stages(df, fast, slow):
    """回傳 ([(位置, 階段, 只是站回的原因)], 這一輪起點)。規格 docs/design/specs/2026-12-29-kell-definitions.md §2。

    每檔只有線上、線下兩種狀態，跨過去才換，換的當天底部突破次數歸零。只用當天與之前的資料。"""
    close = df.close
    upper = np.maximum(fast, slow)
    distance, limit = close / fast - 1, far_limit(df)
    top, bottom = (getattr(s.shift().rolling(PIVOT_DAYS), how)() for s, how in ((df.high, "max"), (df.low, "min")))
    width = (top / bottom - 1).to_numpy()
    quiet = swing(df).shift(PIVOT_DAYS).to_numpy()          # 整理那 5 天之前的平常振幅
    spread = (fast / slow - 1).abs()
    closing = ((spread.shift() <= spread.shift(PIVOT_DAYS)) | (spread.shift() <= .01)).to_numpy()
    rise = ((close > upper) & (close > top)).to_numpy()
    fall = ((close < np.minimum(fast, slow)) & (close < bottom)).to_numpy()
    touch = (df.low <= upper * (1 + K0["touch"])).to_numpy()
    held = (close >= slow).to_numpy()
    base_top, base_bottom = (getattr(s.shift().rolling(K0["base_days"]), how)()
                             for s, how in ((df.high, "max"), (df.low, "min")))
    base = ((close > base_top) & (close > slow).shift().rolling(K0["base_days"]).min().eq(1)
            & (base_top / base_bottom - 1 <= K0["width"] + 1e-12)
            & pd.Series(touch, df.index).shift().rolling(K0["base_days"]).max().eq(1)).to_numpy()
    known = (slow.notna() & top.notna()).to_numpy()
    far = distance.to_numpy()

    marks, start = [], 0
    for flags, label in ((distance <= -limit + 1e-12, "反轉延伸"), (distance >= limit - 1e-12, "衰竭延伸")):
        marks += [(int(i), label, "") for i in np.flatnonzero(flags & ~flags.shift(fill_value=False))]
    above, dropped, number, last, pullback = None, None, 0, -K0["base_days"], None
    for i in np.flatnonzero(known):
        if above is None:                                    # 一開始不知道之前的事，只記狀態、不標
            above = True if close.iloc[i] > upper.iloc[i] else False if close.iloc[i] < min(fast.iloc[i], slow.iloc[i]) else None
        elif above and fall[i]:
            above, dropped, start = False, i, i
            marks.append((int(i), "楔形回落", ""))
        elif not above and rise[i]:
            why = []
            if dropped is None or i - dropped < PIVOT_DAYS:
                why.append(f"離跌破不到 {PIVOT_DAYS} 個交易日")
            if dropped is None or far[dropped:i].min() > -PULLBACK + 1e-12:
                why.append("回檔不夠深")
            if not (width[i] <= K0["width"] + 1e-12 and width[i] <= quiet[i] * TIGHT + 1e-12):
                why.append("沒有先窄幅整理")
            if not closing[i]:
                why.append("兩條均線還在拉開")
            above, number, last, start = True, 0, i, i
            pullback = None if why else "near"               # 只有楔形突破之後才等回抽
            marks.append((int(i), "站回均線" if why else "楔形突破", "、".join(why)))
        elif above:
            if pullback == "near" and not touch[i]:
                pullback = "left"
            elif pullback == "left" and touch[i]:
                pullback = None                              # 第一次沒守住就用掉
                if held[i]:
                    marks.append((int(i), "EMA 回抽站回", ""))
            if base[i] and i - last >= K0["base_days"]:
                number, last = number + 1, i
                marks.append((int(i), f"底部突破 {number}", ""))
    marks.sort(key=lambda m: m[0])                           # 同一天延伸排在前面（穩定排序）
    return marks, int(start)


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
    fast, slow = averages(df)
    marks, cycle = _stages(df, fast, slow)
    limit, close = far_limit(df).iloc[-1], df.close.iloc[-1]
    under, far = bool(close < min(fast.iloc[-1], slow.iloc[-1])), bool(close / fast.iloc[-1] - 1 >= limit - 1e-12)
    def day(i):
        return str(rows[i][0])[:10]

    types = candles(df, fast, slow)
    recent = sorted((i, k) for k, flags in types.items() for i in np.flatnonzero(flags) if i >= start)
    week = weekly(warm, weeks)
    turn = (df.raw_close * df.volume * 1000).shift().rolling(TURNOVER_DAYS).mean().iloc[-1]
    result = dict(date=day(-1), partial=week_in_progress(df.date.iloc[-1].date()), ema=_pair(fast.to_numpy()/adj, slow.to_numpy()/adj, start),
                stages=[[day(i), label, *([why] if why else [])] for i, label, why in marks if i >= start], cycle=day(cycle),
                candles=[[day(i), label] for i, label in recent[-8:]], week=week,
                summary=combined(week, marks[-1][1] if marks else "", under, far) if len(df) >= 20 else None,
                liquid=bool(turn >= LIQUIDITY) if np.isfinite(turn) else None)
    if scan_args:
        from processors.kell_scan import scan
        result["scan"] = scan(rows, df, fast, slow, types["內縮 K 棒"], week, *scan_args)
    if calendar:
        from processors.kell_plan import plan
        result["plan"] = plan(rows, df, fast, limit, under, types["內縮 K 棒"], marks, week,
                              [*warm, *(b[4] for b in weeks)], calendar)
    return result
