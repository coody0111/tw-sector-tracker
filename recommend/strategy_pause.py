"""突破策略暫停／恢復（2026-12-22 Cody 選 A）。

實盤 58 筆勝率 2%、每筆 −1.63R；同一批訊號的回測在同幾天也是 −1.60R，回測自 2026-06 起 7 個月有 6 個月負。
規則：最近 RECOVER_MONTHS 個「已過完」的月份，回測每個月每筆平均 R 都 > 0 才推薦，否則暫停（不推薦、不記成績單）。
回測＝同一策略的全部訊號照出場規則模擬（不套加權季線濾網，跟 Cody 看到的按月表同口徑），持有中不算。
這條規則沒有回測證明能分出好壞月份（暫停前 20 筆虧就停的試算分不出），只是 Cody 決定的保守做法。
"""
import pandas as pd

from recommend.backtest import _core

RECOVER_MONTHS = 3
_OPEN = ("持有中",)


def _closed(trades: pd.DataFrame) -> pd.DataFrame:
    if trades is None or trades.empty:
        return pd.DataFrame(columns=["date", "r_multiple", "exit_reason", "ret"])
    t = trades[~trades["exit_reason"].isin(_OPEN)]
    return t.assign(date=pd.to_datetime(t["date"]))


def month_stats(trades: pd.DataFrame, day: pd.Timestamp, months: int = RECOVER_MONTHS) -> list:
    """day 所在月份之前、最近 months 個月：[{month, n, mean_r}]，由舊到新。"""
    t = _closed(trades)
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


def same_period(trades: pd.DataFrame, start) -> dict | None:
    """回測同期：訊號日 ≥ 實盤第一筆推薦日的已出場回測交易，跟成績單比較用。"""
    if start is None:
        return None
    t = _closed(trades)
    t = t[t["date"] >= pd.Timestamp(start)]
    return {**{k: (None if pd.isna(v) else float(v)) for k, v in _core(t).items()},
            "start": pd.Timestamp(start).date().isoformat()}


def _month_label(m: dict) -> str:
    mon = f'{int(m["month"][5:7])} 月'
    if not m["n"] or m["mean_r"] is None:
        return f"{mon} 沒有交易"
    r = m["mean_r"]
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
