"""推薦卡片欄位與提醒（規格 C16、C18）：提醒只顯示、不擋訊號。"""
import pandas as pd

from recommend.exits import STOP
from recommend.features import adjusted

BIAS_HOT = 0.30   # MA10 乖離 ≥ 30% 顯示「乖離大」（13.10：當規則會變差，只提醒）


def build_cards(features: pd.DataFrame, signals: pd.DataFrame, day: pd.Timestamp) -> list:
    """每筆訊號一張卡：現價、推薦後漲跌、乖離、季線、提醒、是否失效（現價 ≤ 推薦日收盤 × 0.94）。
    顯示用原始價；推薦後漲跌、失效、乖離、季線用還原價（2026-10-27 Cody：顯示原始價，除權息後停損價自動調）。
    推薦日到今天之間有除權息時，signal_close_adj＝推薦日收盤換算成今天的價位，停損線跟著它走。"""
    f = features.sort_values(["stock_id", "date"]).assign(_ac=lambda x: adjusted(x))
    g = f.groupby("stock_id")["_ac"]
    f = f.assign(ma10=g.transform(lambda s: s.rolling(10).mean()), ma60=g.transform(lambda s: s.rolling(60).mean()))
    today = f[f["date"] == day].set_index("stock_id")
    closes = f.set_index(["stock_id", "date"])["close"]
    acloses = f.set_index(["stock_id", "date"])["_ac"]
    cards = []
    for s in signals.itertuples(index=False):
        if s.stock_id not in today.index:
            continue
        t = today.loc[s.stock_id]
        sig_close = float(closes.loc[(s.stock_id, s.date)])
        sig_adj = float(acloses.loc[(s.stock_id, s.date)]) / float(t["_ac"]) * float(t["close"])   # 換算成今天價位
        close = float(t["close"])
        since = close / sig_adj - 1
        bias10 = float(t["_ac"]) / t["ma10"] - 1 if pd.notna(t["ma10"]) else None
        below60 = bool(pd.notna(t["ma60"]) and float(t["_ac"]) < t["ma60"])
        alerts = []
        if bias10 is not None and bias10 >= BIAS_HOT:
            alerts.append("乖離大")
        if below60:
            alerts.append("季線下")
        prev = close - (t["change"] if pd.notna(t["change"]) else 0)
        cards.append({
            "stock_id": s.stock_id, "stock_name": t["stock_name"], "meta_sector": t["meta_sector"],
            "strategy": s.strategy, "type": s.type, "routes": s.routes, "n_routes": int(s.n_routes),
            "signal_date": pd.Timestamp(s.date).date().isoformat(), "signal_close": sig_close,
            "signal_close_adj": None if abs(sig_adj - sig_close) < 1e-6 else round(sig_adj, 2),
            "close": close, "change_pct": round((close / prev - 1) * 100, 2) if prev else None,
            "since_signal_pct": round(since * 100, 2), "bias10": None if bias10 is None else round(bias10 * 100, 1),
            "below_ma60": below60, "alerts": alerts,
            "vr": _round(t.get("vr"), 2), "rng20": _round(t.get("rng20"), 3, 100),
            "ret20_prev": _round(t.get("ret20_prev"), 3, 100),
            "inst5_pr": _round(_at(f, s.stock_id, s.date, "inst5_pr"), 3),
            "status": "失效" if close <= sig_adj * (1 - STOP) else "有效",
        })
    return cards


def _round(v, nd: int, scale: float = 1):
    """卡片上的量比、前 20 日區間／漲幅（%）；缺值給 None。"""
    return None if v is None or pd.isna(v) else round(float(v) * scale, nd)


def _at(f: pd.DataFrame, sid, day, col: str):
    """訊號日當天的欄位值（法人百分位排序用）；沒有這欄回 None。"""
    if col not in f.columns:
        return None
    v = f.loc[(f["stock_id"] == sid) & (f["date"] == day), col]
    return None if v.empty else v.iloc[0]


def _rank_key(c: dict):
    """13.11：路線數多的在前，同數看法人 5 日百分位（兩段都贏隨機；2026-12-08 Cody「go」）。"""
    pr = c.get("inst5_pr")
    return (-(c.get("n_routes") or 0), -(pr if pr is not None else -1), str(c.get("stock_id", "")))


def group_by_sector(cards: list) -> list:
    """依族群分組，檔數多的在前，同數依族群名稱；組內依路線數→法人百分位排。"""
    groups: dict = {}
    for c in cards:
        groups.setdefault(c["meta_sector"], []).append(c)
    ordered = sorted(groups.items(), key=lambda kv: (-len(kv[1]), kv[0]))
    return [{"sector": k, "count": len(v), "cards": sorted(v, key=_rank_key)} for k, v in ordered]


def mark_platform_cards(groups, day, history):
    """只加在當日推薦卡，排序完成後才標註，不加入 alerts 或交易訊號。"""
    from screener.platform_breakout import today_ids
    cards = [c for group in groups for c in group["cards"]]
    hits = today_ids({c["stock_id"] for c in cards}, day, history)
    for card in cards:
        card["platform_breakout"] = card["stock_id"] in hits
