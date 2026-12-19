"""圖牆研究共用的成交、持有及出場模擬。只操作單一股票，不存取檔案。"""
from __future__ import annotations

from dataclasses import dataclass, field
from math import isclose

import numpy as np
import pandas as pd

START = "2020-07-01"
COST = .00585
MAX_DAYS = 60
HORIZON = 20
LIQUIDITY = 100_000_000
TURNOVER_DAYS = 20
# 僅吸收還原價及浮點運算的尾差，隨價格等比例縮放，不用報價跳動單位。
PRICE_RTOL = 8 * np.finfo(float).eps


def _reached(price, target):
    return price >= target or isclose(price, target, rel_tol=PRICE_RTOL)


def eligible(df):
    # 成交值用原始價，不能隨未來除權息的還原因子變化。
    turn = df.get("raw_close", df.close) * df.volume * 1000
    return ((df.date >= pd.Timestamp(START))
            & (turn.shift().rolling(TURNOVER_DAYS).mean() >= LIQUIDITY)
            & df[["open", "high", "low", "close", "volume"]].gt(0).all(axis=1))


@dataclass
class Trade:
    signal: int
    setup: tuple[str, ...]
    entry: int
    price: float
    stop: float
    exit: int | None = None
    fill: float | None = None
    reason: str = "open"
    delayed: int = 0
    hit3r: bool | None = False
    ambiguous: bool = False

    @property
    def days(self):
        return None if self.exit is None else self.exit - self.entry + 1

    @property
    def gross(self):
        return None if self.fill is None else self.fill / self.price - 1

    @property
    def net(self):
        return None if self.fill is None else self.gross - COST

    @property
    def r(self):
        if self.fill is None or self.price <= self.stop:
            return None
        return (self.fill - self.price) / (self.price - self.stop)


@dataclass
class Result:
    signals: dict[int, tuple[str, ...]]
    trades: list[Trade] = field(default_factory=list)
    locked_buys: int = 0
    expired: int = 0


def simulate(df, signals, stops, sell, pivot_days=None):
    """訊號在收盤後才可用。每天先處理舊單，再接收今天的新訊號。"""
    result = Result(signals)
    if not signals:
        return result
    o, h, l, c, v = (df[k].to_numpy() for k in ("open", "high", "low", "close", "volume"))
    tradable = np.isfinite(o+h+l+c+v) & (np.minimum(o, l) > 0) & (v > 0)
    up = df.locked_up.to_numpy() if "locked_up" in df else np.zeros(len(df), bool)
    down = df.locked_down.to_numpy() if "locked_down" in df else np.zeros(len(df), bool)
    is_kell = pivot_days is not None
    expiry = pivot_days if is_kell else 1
    pending = []
    trade = None
    due = None
    for i in range(min(signals), len(df)):
        if trade is None and pending:
            waiting = []
            for s in pending:
                triggered = not is_kell or h[i] >= h[s]
                # 鎖住可能零成交。先認定鎖住的報價，再處理缺行情和逾期。
                if triggered and up[i]:
                    result.locked_buys += 1
                    continue
                if not tradable[i] or not triggered:
                    if i - s < expiry:
                        waiting.append(s)
                    else:
                        result.expired += 1
                    continue
                price = max(o[i], h[s]) if is_kell else o[i]
                trade = Trade(s, signals[s], i, price, stops[s])
                result.trades.append(trade)
                if price <= trade.stop:
                    trade.hit3r = None
                waiting = []
                break  # 同一日多筆符合，先成立的候選優先
            pending = waiting

        if trade is not None:
            age = i - trade.entry + 1
            stop = trade.stop
            if is_kell and age >= 2:
                stop = max(stop, l[trade.entry])
            target = trade.price + 3 * (trade.price - trade.stop)
            # 開盤應出場時不再讀當天高低判斷 3R。
            if due is not None:
                if tradable[i] and not down[i]:
                    trade.exit, trade.fill, trade.reason = i, o[i], due
                    due = None
                else:
                    trade.delayed += 1
            elif not tradable[i] and not down[i]:
                if age >= MAX_DAYS:
                    due = "time"
                    trade.delayed += 1
            else:
                stopped = l[i] <= stop
                if stopped and age == 1 and is_kell and o[i] < trade.price:
                    # 日線無法得知觸發與停損的先後，保留歧義筆數。
                    trade.ambiguous = True
                if trade.hit3r is False and _reached(h[i], target):
                    if _reached(o[i], target) or not stopped:
                        trade.hit3r = True
                    elif trade.ambiguous or o[i] > stop:
                        # 盤中才買入時，當日開盤價不能證明先停損。
                        # 已持有且開盤即停損則維持 False，不採用後來的高點。
                        trade.hit3r = None
                if stopped or age >= MAX_DAYS:
                    reason = "stop" if stopped else "time"
                    if down[i]:
                        due = reason
                        trade.delayed += 1
                    else:
                        trade.exit, trade.reason = i, reason
                        trade.fill = min(o[i], stop) if stopped else c[i]
                elif sell[i] and (not is_kell or age >= 3):
                    due = "ema" if is_kell else "three"
            if trade.exit is not None:
                trade = None
        if trade is None and i in signals:
            pending.append(i)
    return result
