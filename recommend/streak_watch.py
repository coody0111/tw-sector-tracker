"""族群連漲觀察名單（2026-12-09 Cody：「族群連續收漲、漲一天量能有上去就要觀察」）。

族群連續收漲 ≥ STREAK_MIN 天，而且成員今天收漲、量 ≥ 前 20 日均量 × VR_MIN 的股票。
只是觀察清單，不是策略訊號，不記成績單。族群報酬只算流動性夠的成員（20 日均成交值 ≥ 1 億，跟推薦同一個
股票池），用還原價。research/factors.py 的 streak3_up_volume 是研究口徑（全部成員、原始價），天數可能不同，頁面不引用。
回測（用這支模組同一口徑，2025-01～2026-11，加權在季線上的日子）：之後 20 日平均 +5.8%，
股票池平均 +3.2%、只看帶量上漲 +4.6%；季線下沒有穩定優勢（2026-12-09 Debugger 🟡1 重算）。"""
import pandas as pd

STREAK_MIN = 3
VR_MIN = 1.5
MIN_MEMBERS = 5


def _sector_streaks(f: pd.DataFrame) -> pd.DataFrame:
    """f 已含 chg；回傳每個族群每天的等權報酬與連漲天數（成員 < MIN_MEMBERS 的那天不算、連漲歸零）。"""
    sec = (f[f["liq"]].groupby(["meta_sector", "date"])["chg"].agg(r="mean", n="count").reset_index()
           .sort_values(["meta_sector", "date"]))
    up = (sec["r"] > 0) & (sec["n"] >= MIN_MEMBERS)
    block = (~up).groupby(sec["meta_sector"]).cumsum()
    sec["streak"] = up.astype(int).groupby([sec["meta_sector"], block]).cumsum()
    return sec


def streak_watch(features: pd.DataFrame, day) -> list:
    """每檔一列：stock_id、名稱、族群、族群連漲天數、族群今天漲幅%、今天漲幅%、量比、收盤。
    排序：族群連漲天數多的在前，同族群量比大的在前。"""
    day = pd.Timestamp(day)
    f = features[(features["date"] <= day) & features["meta_sector"].notna()].sort_values(["stock_id", "date"]).copy()
    if f.empty:
        return []
    price = f["aclose"] if "aclose" in f.columns else f["close"]
    f["chg"] = price.groupby(f["stock_id"]).pct_change()
    f["liq"] = f["liq"].fillna(False).astype(bool)
    sec = _sector_streaks(f)
    today = sec[(sec["date"] == day) & (sec["streak"] >= STREAK_MIN)].set_index("meta_sector")
    if today.empty:
        return []
    t = f[(f["date"] == day) & f["liq"] & f["meta_sector"].isin(today.index) & (f["chg"] > 0) & (f["vr"] >= VR_MIN)]
    rows = [{
        "stock_id": r.stock_id, "stock_name": r.stock_name, "meta_sector": r.meta_sector,
        "sector_streak": int(today.loc[r.meta_sector, "streak"]),
        "sector_chg": round(float(today.loc[r.meta_sector, "r"]) * 100, 2),
        "change_pct": round(float(r.chg) * 100, 2), "vr": round(float(r.vr), 2), "close": float(r.close),
    } for r in t.itertuples(index=False)]
    rows.sort(key=lambda r: (-r["sector_streak"], r["meta_sector"], -r["vr"]))
    return rows
