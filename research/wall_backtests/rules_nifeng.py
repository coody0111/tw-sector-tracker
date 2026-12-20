"""事前登記 §2。輸入單一股票依市場日升序的還原 OHLC 與原始張數。"""
from __future__ import annotations

import numpy as np

from .engine import PRICE_RTOL, eligible, simulate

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


def _above(left, right):
    """價格嚴格大於，任一缺值或僅有浮點尾差均不成立。"""
    return left - right > abs(right) * PRICE_RTOL


def indicators(df, params):
    c = df.close
    n = params["platform_days"]
    prev = c.shift()
    window = prev.rolling(n)
    periods = params["averages"]
    fast, mid, slow = (c.rolling(k).mean() for k in periods)
    # 完整的相鄰 N 日均線差 = (今日收盤 − N 日前收盤) / N。
    # 直接比較換入、移出價，避免兩次滾動平均的尾差把持平算成上升或下降。
    old_fast, old_mid, old_slow = (c.shift(k) for k in periods)
    return dict(
        liquid=eligible(df),
        uptrend=(_above(fast, mid) & _above(mid, slow) & _above(c, old_fast)
                 & _above(c, old_mid) & _above(c, old_slow)),
        fast_falling=_above(old_fast, c) & fast.notna(),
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


def _three(df, f, params):
    fast = f["fast"]
    return (_above(fast, df.close) & f["fast_falling"] & (df.close < df.open)
            & (f["change"] <= -params["drop"] + 1e-12)).to_numpy()


def backtest(df, params, features=None):
    f = indicators(df, params) if features is None else features
    return simulate(df, signals(df, params, f), df.low.to_numpy(), _three(df, f, params))


# §6 成對對照，與 §2 的單參數敏感度分開登記。
CONTROLS = ("N0-X12", "NG-X3", "NG-X12")


def control(df, group, features=None):
    if group not in CONTROLS:
        raise ValueError(group)
    f = indicators(df, N0) if features is None else features
    site = group.startswith("NG-")
    if site:
        if "ng_candidate" not in df:
            raise ValueError("缺逆轟頁 ng_candidate，不能以 N0 替代")
        selected = df.ng_candidate.eq(True) & f["liquid"]
        entries = {i: ("進場候選",) for i in np.flatnonzero(selected.fillna(False))}
    else:
        entries = signals(df, N0, f)
    x12 = group.endswith("-X12")
    return simulate(df, entries, df.low.to_numpy(), None if x12 else _three(df, f, N0),
                    x12=x12, site_entry=site)
