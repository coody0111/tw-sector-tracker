"""突破策略暫停／恢復（2026-12-22 Cody 選 A）。

實盤 58 筆勝率 2%、每筆 −1.63R；同一批訊號的回測在同幾天也是 −1.60R，回測自 2026-06 起 7 個月有 6 個月負。
規則：最近 RECOVER_MONTHS 個「已過完」的月份，回測每個月每筆平均 R 都 > 0 才推薦，否則暫停（不推薦、不記成績單）。
回測＝同一策略的全部訊號照出場規則模擬（不套加權季線濾網，跟 Cody 看到的按月表同口徑），持有中不算。
這條規則沒有回測證明能分出好壞月份（暫停前 20 筆虧就停的試算分不出），只是 Cody 決定的保守做法。
"""
import pandas as pd

from recommend.backtest import _core

RECOVER_MONTHS = 3
PAUSE_START = "2026-12-22"   # 規則上線日：之前的訊號照當時規則已推薦／記錄，不回頭擋（Debugger 12/22 🔴2）
_OPEN = ("持有中",)


def _closed(trades: pd.DataFrame) -> pd.DataFrame:
    if trades is None or trades.empty:
        return pd.DataFrame(columns=["date", "r_multiple", "exit_reason", "ret"])
    t = trades[~trades["exit_reason"].isin(_OPEN)]
    return t.assign(date=pd.to_datetime(t["date"]))


def month_stats(trades: pd.DataFrame, day: pd.Timestamp, months: int = RECOVER_MONTHS) -> list:
    """day 所在月份之前、最近 months 個月：[{month, n, mean_r}]，由舊到新。
    只算 day 當天以前已出場的交易（有 exit_date 欄時），重產過去日子才不會偷看未來（Debugger 12/22 🟡1）。"""
    t = _closed(trades)
    if "exit_date" in t.columns and len(t):
        t = t[pd.to_datetime(t["exit_date"]) <= pd.Timestamp(day)]
    cur = pd.Timestamp(day).to_period("M")
    out = []
    for k in range(months, 0, -1):
        m = cur - k
        g = t[t["date"].dt.to_period("M") == m] if len(t) else t
        out.append({"month": str(m), "n": int(len(g)),
                    "mean_r": None if g.empty else round(float(g["r_multiple"].mean()), 2)})
    return out


def status(months: list) -> dict:
    """每個月都有交易且平均 R > 0 才恢復；其他一律暫停（沒交易＝沒證明恢復）。"""
    ok = bool(months) and all(m["n"] > 0 and m["mean_r"] is not None and m["mean_r"] > 0 for m in months)
    return {"paused": not ok, "months": months}


def paused_signal_dates(trades: pd.DataFrame, dates) -> set:
    """PAUSE_START 起、當天判斷為暫停的訊號日（Timestamp）。暫停只擋那幾天的新訊號，之前已推薦的照樣出卡片。"""
    out = set()
    for d in pd.to_datetime(pd.Series(list(dates))).drop_duplicates():
        if d >= pd.Timestamp(PAUSE_START) and status(month_stats(trades, d))["paused"]:
            out.add(d)
    return out


def same_period(trades: pd.DataFrame, keys) -> dict | None:
    """回測同期：只取實盤有記錄的 (stock_id, 訊號日 ISO) 那幾筆的回測交易（已出場），跟成績單比的是同一批訊號
    （Debugger 12/22 🔴1：用今天的季線濾網回頭濾會只剩 13 筆；暫停期間也不會一直累積實盤沒有的訊號）。"""
    keys = {(str(s), str(d)[:10]) for s, d in (keys or [])}
    if not keys:
        return None
    t = _closed(trades)
    if len(t):
        mine = [(str(s), d.date().isoformat()) in keys for s, d in zip(t["stock_id"], t["date"])]
        t = t[mine]
    return {**{k: (None if pd.isna(v) else float(v)) for k, v in _core(t).items()},
            "start": min(d for _, d in keys)}


def _month_label(m: dict) -> str:
    mon = f'{int(m["month"][5:7])} 月'
    if not m["n"] or m["mean_r"] is None:
        return f"{mon} 沒有交易"
    r = m["mean_r"]
    if abs(r) < 0.005:
        return f"{mon} 0.00R"
    return f"{mon} {'−' if r < 0 else '+'}{abs(r):.2f}R"


def pause_note(payload: dict) -> str | None:
    """暫停中的提醒文字（推薦頁、每日報告、Telegram 共用）；沒暫停或沒資料 → None。"""
    s = (payload or {}).get("strategy_pause") or {}
    if not s.get("paused"):
        return None
    months = "、".join(_month_label(m) for m in s.get("months") or [])
    n = payload.get("strategy_paused_n") or 0
    today = f"今天 {n} 檔符合條件，不推薦。" if n else ""
    return (f"突破策略暫停推薦：回測最近 {RECOVER_MONTHS} 個月每筆 {months}；"
            f"{RECOVER_MONTHS} 個月都轉正才恢復。{today}")
