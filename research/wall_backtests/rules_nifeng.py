"""事前登記 §2。輸入單一股票依市場日升序的還原 OHLC 與原始張數。"""
from __future__ import annotations

import numpy as np

from .engine import eligible, simulate

# 12-18 §2 N0。當日變動用昨收，與圖牆草稿的紅實體分開。
N0 = dict(volume=2, width=.15, high_days=120, gain=.03, drop=.04,
          platform_days=20, averages=(5, 10, 20), omit=None)
GROUPS = {
    "N0": N0,
    "N-vol1.5": dict(N0, volume=1.5), "N-vol3": dict(N0, volume=3),
    "N-width10": dict(N0, width=.10), "N-width20": dict(N0, width=.20),
    "N-high60": dict(N0, high_days=60), "N-high240": dict(N0, high_days=240),
    "N-drop3": dict(N0, drop=.03), "N-drop5": dict(N0, drop=.05),
    "N-E2E3": dict(N0, omit="platform"), "N-E1E3": dict(N0, omit="E2"),
}


def indicators(df, params):
    c = df.close
    n = params["platform_days"]
    prev = c.shift()
    window = prev.rolling(n)
    fast, mid, slow = (c.rolling(k).mean() for k in params["averages"])
    return dict(
        liquid=eligible(df),
        uptrend=((fast > mid) & (mid > slow) & (fast > fast.shift())
                 & (mid > mid.shift()) & (slow > slow.shift())),
        fast=fast,
        width=window.max() / window.min() - 1,
        top=df.high.shift().rolling(n).max(),
        volume=df.volume.shift().rolling(n).mean(),
        change=c / prev - 1,
    )


def signals(df, params, features=None):
    f = features if features is not None else indicators(df, params)
    ok = (f["liquid"] & f["uptrend"]
          & (f["change"] >= params["gain"] - 1e-12)
          & (df.volume >= params["volume"] * f["volume"]))
    # 12-19 釐清：N-E2E3 僅移除兩項平台條件。
    if params["omit"] != "platform":
        ok &= (f["width"] <= params["width"] + 1e-12) & (df.close > f["top"])
    if params["omit"] != "E2":
        ok &= df.close > df.high.shift().rolling(params["high_days"]).max()
    label = {None: "E1+E2+E3", "platform": "E2+E3+量與漲幅", "E2": "E1+E3"}[params["omit"]]
    return {i: (label,) for i in np.flatnonzero(ok.fillna(False))}


def backtest(df, params, features=None):
    f = indicators(df, params) if features is None else features
    fast = f["fast"]
    sell = ((df.close < fast) & (fast < fast.shift()) & (df.close < df.open)
            & (f["change"] <= -params["drop"] + 1e-12))
    return simulate(df, signals(df, params, f), df.low.to_numpy(), sell.to_numpy())
