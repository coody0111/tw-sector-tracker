"""圖牆研究共用的成交、持有及出場模擬。只操作單一股票，不存取檔案。"""
from __future__ import annotations

from dataclasses import dataclass, field
from math import isclose

import numpy as np
import pandas as pd

from recommend import nigong_track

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
    missing_days: int = 0

    @property
    def days(self):
        return None if self.exit is None else self.exit - self.entry + 1 - self.missing_days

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
    limit_mismatches: list[tuple[int, int]] = field(default_factory=list)


def simulate(df, signals, stops, sell, pivot_days=None, *, x12=False, site_entry=False):
    """訊號在收盤後才可用。每天先處理舊單，再接收今天的新訊號。"""
    result = Result(signals.copy() if site_entry else signals)
    if not signals:
        return result
    o, h, l, c, v = (df[k].to_numpy() for k in ("open", "high", "low", "close", "volume"))
    tradable = np.isfinite(o+h+l+c+v) & (np.minimum(o, l) > 0) & (v > 0)
    up = df.locked_up.to_numpy() if "locked_up" in df else np.zeros(len(df), bool)
    down = df.locked_down.to_numpy() if "locked_down" in df else np.zeros(len(df), bool)
    is_kell = pivot_days is not None
    site_up = df.site_locked_up.to_numpy() if not is_kell and "site_locked_up" in df else None
    expiry = pivot_days if is_kell else 1
    horizon = nigong_track.MAX_HOLD if x12 else MAX_DAYS
    pending = []
    trade = None
    due = None
    for i in range(min(signals), len(df)):
        if trade is None and pending:
            waiting = []
            for s in pending:
                triggered = not is_kell or h[i] >= h[s]
                # 只記實際輪到試買的訊號，包含研究端取消的鎖漲停單。
                if site_up is not None and up[i] != site_up[i]:
                    result.limit_mismatches.append((s, i))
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
                initial = price * (1 - nigong_track.STOP) if x12 else stops[s]
                trade = Trade(s, signals[s], i, price, initial)
                peak = price
                result.trades.append(trade)
                if price <= trade.stop:
                    trade.hit3r = None
                waiting = []
                break  # 同一日多筆符合，先成立的候選優先
            pending = waiting

        if trade is not None:
            # X12 以個股實際收盤列計數。補齊市場日曆時插入的空列不占 60 天。
            if x12 and not np.isfinite(c[i]):
                trade.missing_days += 1
            age = i - trade.entry + 1 - trade.missing_days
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
                if age >= horizon:
                    due = "time"
                    trade.delayed += 1
            elif x12:
                # 同 nigong_track._status，入場當天算第 1 天，收盤才觸發。
                # 3R 若盤中碰到，一定早於收盤出場。鎖跌停仍遵守 §1。
                peak = max(peak, c[i])
                if _reached(h[i], target):
                    trade.hit3r = True
                reason = ("stop" if nigong_track.at_or_below(c[i], stop) else
                          "trail" if nigong_track.at_or_below(c[i], peak * (1 - nigong_track.TRAIL)) else
                          "time" if age >= horizon else None)
                if reason and down[i]:
                    due = reason
                    trade.delayed += 1
                elif reason:
                    trade.exit, trade.fill, trade.reason = i, c[i], reason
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
                if site_entry:
                    # 逆轟頁當天的「出場條件命中」優先於「進場候選」。
                    result.signals.pop(i, None)
                    continue
        if trade is None and i in signals:
            pending.append(i)
    return result
