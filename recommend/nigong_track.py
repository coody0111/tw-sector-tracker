"""逆轟進場候選的持有追蹤（2026-12-09 Cody 同意「修逆轟出場」）。

回測（2025-01～2026-12，成交值 ≥ 1 億）：同樣的逆轟進場，出場用逆轟三原則平均每筆 +2.11%、PF 1.34；
改用突破策略的出場（收盤跌破進場價 6% 停損、從持有期最高收盤回落 20%、最多 60 個交易日）平均 +5.06%、PF 1.82。
所以逆轟頁的「出場條件命中」改用這套出場，三原則不再當出場依據。

收盤那輪把當天「進場候選」記進 recommendations（strategy＝逆轟），之後推薦收盤流程的 scorecard.refresh
會用還原價把它算到出場（成績單）。頁面這裡用原始價即時判斷今天有沒有碰到出場，除權息日可能差一點。"""
from datetime import datetime
from math import isclose
from sys import float_info

import pandas as pd

STRATEGY = "逆轟"
STOP = 0.06
TRAIL = 0.20
MAX_HOLD = 60


def at_or_below(price: float, threshold: float) -> bool:
    """收盤含等號，僅吸收乘法尾差（10 × 0.94 會略低於 9.40）。"""
    return price <= threshold or isclose(price, threshold, rel_tol=8 * float_info.epsilon)


def record_candidates(con, decision_table: list, day: str, held=frozenset()) -> int:
    """當天 final_label＝進場候選 的股票寫進 recommendations（已存在跳過）。held：還持有中／等進場的股票，
    不重複進場（跟回測一樣，持有中的訊號不算新的一筆）。回傳新增筆數。"""
    n = 0
    for r in decision_table:
        if r.get("final_label") != "進場候選" or r["stock_id"] in held:
            continue
        exists = con.execute("SELECT count(*) FROM recommendations WHERE strategy=? AND stock_id=? AND signal_date=?",
                             [STRATEGY, r["stock_id"], day]).fetchone()[0]
        if exists:
            continue
        con.execute("INSERT INTO recommendations (strategy, stock_id, signal_date, type, routes, n_routes, signal_close, "
                    "updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    [STRATEGY, r["stock_id"], day, STRATEGY, "", 1, float(r["close"]), datetime.now()])
        n += 1
    return n


def _status(path: pd.DataFrame, signal_date) -> dict | None:
    """path：單一股票 date/open/high/low/close（原始價，已排序、只到今天）。沒有隔天資料 → 等進場；一字漲停 → None。"""
    after = path[path["date"] > pd.Timestamp(signal_date)].reset_index(drop=True)
    if after.empty:
        return {"state": "等進場"}
    e = after.iloc[0]
    before = path[path["date"] <= pd.Timestamp(signal_date)]
    flat = e["open"] == e["high"] == e["low"] == e["close"]
    if flat and not before.empty and e["close"] > float(before["close"].iloc[-1]):
        return None                                                  # 隔天一字漲停買不到
    entry = float(e["open"])
    peak = entry
    for k, c in enumerate(after["close"].astype(float)):
        peak = max(peak, c)
        hold = k + 1
        reason = ("停損" if at_or_below(c, entry * (1 - STOP)) else
                  "回落" if at_or_below(c, peak * (1 - TRAIL))
                  else "到期" if hold >= MAX_HOLD else None)
        if reason:
            return {"state": "出場", "reason": reason, "entry_date": after["date"].iloc[0], "entry": entry,
                    "exit_date": after["date"].iloc[k], "close": c, "peak": peak, "hold": hold,
                    "stop": entry * (1 - STOP), "trail": peak * (1 - TRAIL)}
    return {"state": "持有中", "entry_date": after["date"].iloc[0], "entry": entry, "close": float(after["close"].iloc[-1]),
            "peak": peak, "hold": len(after), "stop": entry * (1 - STOP), "trail": peak * (1 - TRAIL)}


def positions(con, day: str) -> dict:
    """{stock_id: 狀態}：還沒出場的逆轟訊號，加上「今天」剛碰到出場的（hit＝停損／回落／到期）。
    之前就已經出場的不列；同一檔有多筆訊號只看最早還在場的那筆（持有中不重複進場）。"""
    sig = con.execute("SELECT stock_id, signal_date FROM recommendations WHERE strategy=? AND signal_date <= ? "
                      "AND (exit_reason IS NULL OR exit_reason = '持有中' OR exit_date >= ?) ORDER BY signal_date",
                      [STRATEGY, day, day]).df()
    if sig.empty:
        return {}
    start = (pd.Timestamp(sig["signal_date"].min()) - pd.Timedelta(days=7)).date().isoformat()
    px = con.execute("SELECT stock_id, date, open, high, low, close FROM daily_prices WHERE stock_id IN "
                     f"({','.join('?' * sig['stock_id'].nunique())}) AND date >= ? AND date <= ? ORDER BY stock_id, date",
                     [*sig["stock_id"].unique(), start, day]).df()
    px["date"] = pd.to_datetime(px["date"])
    today = pd.Timestamp(day)
    out, busy = {}, {}
    for r in sig.itertuples(index=False):
        if r.stock_id in out or pd.Timestamp(r.signal_date) <= busy.get(r.stock_id, pd.Timestamp.min):
            continue                                                  # 持有期間的訊號不算新的一筆
        s = _status(px[px["stock_id"] == r.stock_id], r.signal_date)
        if s is None:
            continue
        if s["state"] == "出場" and s["exit_date"] != today:
            busy[r.stock_id] = s["exit_date"]
            continue                                                  # 之前就出場了
        s["signal_date"] = pd.Timestamp(r.signal_date).date().isoformat()
        s["hit"] = s.get("reason") if s["state"] == "出場" else None
        out[r.stock_id] = s
    return out
