"""事前登記 §3。三類準備日共用當日高為樞紐。"""
from __future__ import annotations

import numpy as np

from .engine import eligible, simulate

K0 = dict(reversal=.10, lookback=30, touch=.01, base_days=10, width=.08,
          pivot_days=3, stop_days=3, exit_ema=20, fast=10, slow=20)
GROUPS = {
    "K0": K0,
    "K-rev5": dict(K0, reversal=.05), "K-rev15": dict(K0, reversal=.15),
    "K-ema10": dict(K0, exit_ema=10),
    "K-width5": dict(K0, width=.05), "K-width12": dict(K0, width=.12),
    "K-pivot1": dict(K0, pivot_days=1), "K-pivot5": dict(K0, pivot_days=5),
}


def indicators(df, params):
    c = df.close
    n = params["base_days"]

    def ema(span):
        return c.ewm(span=span, adjust=False, min_periods=span).mean()

    fast, slow = ema(params["fast"]), ema(params["slow"])
    top = df.high.shift().rolling(n).max()
    bottom = df.low.shift().rolling(n).min()
    return dict(liquid=eligible(df), fast=fast, slow=slow,
                stop=df.low.rolling(params["stop_days"]).min(),
                above=((c > fast) & (c > slow)).to_numpy(),
                touch=((df.low <= np.maximum(fast, slow) * (1 + params["touch"]))
                       & (c >= slow)).to_numpy(),
                width=top / bottom - 1,
                base=(c > top) & (c > slow).shift().rolling(n).min().eq(1))


def first_after(seed, condition, days):
    """只看之前的起點。若其後曾命中，必須先有新的起點才可再次觸發。"""
    index = np.arange(len(seed))

    def previous(flags):
        return np.maximum.accumulate(np.where(flags, index, -1))[:-1]

    last = previous(seed)
    first = (last >= 0) & (last >= previous(condition)) & (index[1:] - last <= days)
    return np.r_[False, first & condition[1:]] if len(index) else np.zeros(0, bool)


def stage_flags(df, params, features=None):
    f = features if features is not None else indicators(df, params)
    reversal = (df.close <= f["fast"] * (1 - params["reversal"])).to_numpy()
    wedge = first_after(reversal, f["above"], params["lookback"])
    retest = first_after(wedge, f["touch"], params["lookback"])
    base = (f["base"] & (f["width"] <= params["width"] + 1e-12)).to_numpy()
    return reversal, wedge, retest, base


def signals(df, params, features=None):
    f = features if features is not None else indicators(df, params)
    _, wedge, retest, base = stage_flags(df, params, f)
    paths = {"wedge": wedge, "retest": retest, "base": base}
    # 先找真正的第一次，再看當天流動性。不能把第二次收復升格為首次。
    ok = (wedge | retest | base) & f["liquid"].to_numpy() & f["stop"].notna().to_numpy()
    return {i: tuple(key for key, flags in paths.items() if flags[i])
            for i in np.flatnonzero(ok)}


def backtest(df, params, features=None):
    f = indicators(df, params) if features is None else features
    line = f["fast"] if params["exit_ema"] == params["fast"] else f["slow"]
    return simulate(df, signals(df, params, f), f["stop"].to_numpy(),
                    (df.close < line).to_numpy(), params["pivot_days"])
