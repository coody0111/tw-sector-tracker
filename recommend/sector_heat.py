"""族群熱度（2026-12-06 Cody 改用 v2 主流分數，規格 docs/superpowers/specs/2026-12-05-site-redesign.md §5）。

熱度分數＝成分股 21 日漲幅**中位數**（25%）、21 日上漲家數比例（25%）、法人買超占比（50%），
各自在全族群取百分位後加權（0～100）。成分股＝前 20 日平均成交值 ≥ 3,000 萬、21 日報酬完整，族群至少 5 檔。
為什麼換：v1 用成分股等權平均的 21 日漲幅，會被一兩檔大漲股拉高（12/04 LED：v1 熱度 98 排第 1，
但成分股 21 日中位數 −14.2%、只有 27% 上漲）；v1 的 1 億門檻也讓 5 個族群根本沒有分數。
回測（scripts/bt_sector_heat_v2.py，v1 用同一份資料重算）：IC 0.082（v1 0.057），前 20% 族群之後 20 日 +3.8%（全部族群 +1.4%）。
2026-12-14 用 research.verdict 重算：法人買超占比要集保股本算市值，集保 2025-12-12 才有，實際樣本只有 2025-12～2026-11
（217 個交易日）；前 20% − 全部 平均 +2.4%、t 2.2，但前半 +5.7%、後半 −0.9% → 分級「沒有證據」（2026 下半年沒有優勢）。
v1 的算法留在 _day_table_v1 給回測對照。大戶週增、外資持股變化只顯示、不計分。
"""
import numpy as np
import pandas as pd

from recommend.features import adjusted
from recommend.leaders import SECTOR_RULE, _status

MIN_MEMBERS = 5          # 同推薦頁族群前 10
HEAT_MIN_TURNOVER = 3e7  # 熱度成分股：前 20 日平均成交值 ≥ 3,000 萬（v2 回測三個門檻裡 IC 最高）
DAILY_CLIP = 0.11        # 族群指數單日報酬上限（同 leaders）
COMPARE_DAYS = 5         # 跟 5 個交易日前比升溫／降溫（草案）
TOP_N = 10
LEADERS_PER_SECTOR = 3
REQUIRED = {"foreign_net", "trust_net", "total_shares", "fpct5", "big1w", "liq", "limit_up", "meta_sector", "volume"}


def _prepare(features: pd.DataFrame) -> pd.DataFrame:
    """個股層級的欄位：還原日報酬、MA20、5 日法人買超金額、市值。"""
    f = features.sort_values(["stock_id", "date"]).copy()
    f["_ac"] = adjusted(f)
    g = f.groupby("stock_id", sort=False)
    f["_dr"] = g["_ac"].pct_change().clip(-DAILY_CLIP, DAILY_CLIP)
    f["_ma20"] = g["_ac"].transform(lambda s: s.rolling(20).mean())
    net = f["foreign_net"].fillna(0) + f["trust_net"].fillna(0)
    f["_net5"] = net.groupby(f["stock_id"]).transform(lambda s: s.rolling(5).sum())
    f["_mcap"] = f["close"] * f["total_shares"]
    return f


def _wavg(x: pd.Series, w: pd.Series):
    ok = x.notna() & w.notna() & (w > 0)
    return float(np.average(x[ok], weights=w[ok])) if ok.any() else None


def _pct(x) -> float | None:
    return None if x is None or pd.isna(x) else round(float(x) * 100, 2)


def _member_counts(today: pd.DataFrame) -> dict[str, int]:
    counts = today[today["meta_sector"].fillna("") != ""].groupby("meta_sector")["stock_id"].nunique()
    return {sector: int(total) for sector, total in counts.items()}


def _day_table(f: pd.DataFrame, days: list, i: int) -> pd.DataFrame:
    """days[i] 這天每個族群的熱度（v2 主流分數）與顯示用指標。
    成員＝前 20 日平均成交值 ≥ HEAT_MIN_TURNOVER、21 日報酬完整；ret21 是成員 21 日漲幅中位數（跟分數同一個數字）。"""
    from recommend.sector_heat_v2 import DEFAULT_WEIGHTS, _member_returns, _weigh_scores
    day = days[i]
    counts = _member_counts(f[f["date"] == day])
    members = _member_returns(f, days, i, 21, HEAT_MIN_TURNOVER)
    window = f[f["date"].isin(days[max(0, i - 21):i + 1])]
    dr = window.pivot(index="date", columns="stock_id", values="_dr").sort_index()
    rows = []
    for sector, m in members.groupby("meta_sector"):
        if len(m) < MIN_MEMBERS:
            continue
        idx = (1 + dr[m["stock_id"]].iloc[1:].mean(axis=1).fillna(0)).cumprod().to_numpy()
        idx = np.concatenate([[1.0], idx])
        cap = m["_mcap"].where(m["_mcap"].gt(0) & np.isfinite(m["_mcap"])).sum(min_count=len(m))
        rows.append({
            "sector": sector, "n": int(len(m)), "n_all": counts.get(sector, int(len(m))),
            "ret5": idx[-1] / idx[-6] - 1 if len(idx) >= 6 else None,
            "ret21": float(m["period_return"].median()),
            "up_ratio21": float(m["period_return"].gt(0).mean()),
            "inst_ratio": float(m["_net5"].mul(m["close"]).sum() / cap * 100) if cap > 0 else None,
            "inst_breadth": float((m["_net5"] > 0).mean()),
            "above_ma20": float((m["_ac"] > m["_ma20"]).mean()),
            "limit_up": int(m["limit_up"].sum()),
            "foreign_chg": _wavg(m["fpct5"], m["_mcap"]),
            "big_chg": _wavg(m["big1w"], m["_mcap"]),
            "status": _status(idx[-1] / idx[-21:].max() - 1, idx[-5:].max() / idx[-5:].min() - 1, SECTOR_RULE),
        })
    t = pd.DataFrame(rows)
    if t.empty:
        return t
    # 法人占比缺（成員市值不完整）的族群不算分，跟回測一樣
    t = t[t["inst_ratio"].notna()].reset_index(drop=True)
    if t.empty:
        return t
    t["score"] = _weigh_scores(t.rename(columns={"ret21": "med21"}), DEFAULT_WEIGHTS)
    t["rank"] = t["score"].rank(ascending=False, method="first").astype(int)
    return t.sort_values("rank").reset_index(drop=True)


def _day_table_v1(f: pd.DataFrame, days: list, i: int) -> pd.DataFrame:
    """v1 熱度（2026-12-06 以前的線上版本），只留給 scripts/bt_sector_heat_v2.py 對照。
    成員＝當天有流動性（成交值 1 億）、族群 ≥ 5 檔；ret21 是等權連乘，會被一兩檔大漲股拉高。"""
    day = days[i]
    all_today = f[f["date"] == day]
    counts = _member_counts(all_today)
    today = all_today[all_today["liq"].fillna(False).astype(bool) & (all_today["meta_sector"].fillna("") != "")]
    window = f[f["date"].isin(days[max(0, i - 21):i + 1])]
    dr = window.pivot(index="date", columns="stock_id", values="_dr").sort_index()
    rows = []
    for sector, m in today.groupby("meta_sector"):
        if len(m) < MIN_MEMBERS:
            continue
        idx = (1 + dr[m["stock_id"]].iloc[1:].mean(axis=1).fillna(0)).cumprod().to_numpy()
        idx = np.concatenate([[1.0], idx])
        ret5 = idx[-1] / idx[-6] - 1 if len(idx) >= 6 else None
        ret21 = idx[-1] / idx[0] - 1 if len(idx) >= 22 else None
        from_high = idx[-1] / idx[-21:].max() - 1
        rng5 = idx[-5:].max() / idx[-5:].min() - 1
        rows.append({
            "sector": sector, "n": int(len(m)), "n_all": counts[sector],
            "ret5": ret5, "ret21": ret21,
            "inst_ratio": m["_net5"].mul(m["close"]).sum() / m["_mcap"].sum() * 100 if m["_mcap"].sum() > 0 else None,
            "inst_breadth": float((m["_net5"] > 0).mean()),
            "above_ma20": float((m["_ac"] > m["_ma20"]).mean()),
            "limit_up": int(m["limit_up"].sum()),
            "foreign_chg": _wavg(m["fpct5"], m["_mcap"]),
            "big_chg": _wavg(m["big1w"], m["_mcap"]),
            "status": _status(from_high, rng5, SECTOR_RULE),
        })
    t = pd.DataFrame(rows)
    if t.empty:
        return t
    t["score"] = (t["ret21"].rank(pct=True) + t["inst_ratio"].rank(pct=True)) / 2 * 100
    t["rank"] = t["score"].rank(ascending=False, method="first").astype(int)
    return t.sort_values("rank").reset_index(drop=True)


def _members(f: pd.DataFrame, days: list, sector: str) -> list:
    """成員依近 21 日（還原）漲幅排行，給展開與「帶頭 3 檔」。
    成員＝今天有流動性的族群股；價格用整段 22 個交易日（不逐日看流動性，同 leaders._window；
    Debugger 2026-10-27：逐日過濾會取錯基準日、漏掉近期才有量的股，6925 意藍 +92.9% 沒出現）。"""
    from recommend.sector_heat_v2 import liquid_members
    day, window = days[-1], days[-22:]
    liquid = liquid_members(f, day, HEAT_MIN_TURNOVER)     # 跟熱度成分股同一個門檻
    ids = liquid.loc[liquid["meta_sector"] == sector, "stock_id"]
    out = []
    for sid, s in f[f["stock_id"].isin(set(ids)) & f["date"].isin(window)].groupby("stock_id"):
        s = s.sort_values("date")
        if len(s) < 22:
            continue
        c = s["_ac"].to_numpy()
        out.append({"stock_id": sid, "stock_name": s["stock_name"].iloc[-1], "close": float(s["close"].iloc[-1]),
                    "ret21": round((c[-1] / c[-22] - 1) * 100, 1), "net5_lots": int(s["_net5"].iloc[-1] // 1000)})
    out.sort(key=lambda r: -r["ret21"])
    return [{"rank": i + 1, **r} for i, r in enumerate(out)]


def sector_heat(features: pd.DataFrame, day) -> dict:
    """{"date", "compare_date", "sectors": 全部族群（含 members）, "top": 前 10, "heating": 剛轉熱, "cooling": 退燒中}。"""
    day = pd.Timestamp(day)
    empty = {"date": day.date().isoformat(), "compare_date": None, "sectors": [], "top": [], "heating": [], "cooling": []}
    if not REQUIRED <= set(features.columns):
        return empty                                   # 沒有籌碼欄位（測試用的精簡資料）
    f = _prepare(features[features["date"] <= day])
    days = sorted(f["date"].unique())
    counts = _member_counts(f[f["date"] == days[-1]]) if days else {}
    if len(days) < 22 + COMPARE_DAYS:
        return {**empty, "member_counts": counts}
    now = _day_table(f, days, len(days) - 1)
    before = _day_table(f, days, len(days) - 1 - COMPARE_DAYS)
    prev_rank = dict(zip(before["sector"], before["rank"])) if not before.empty else {}
    sectors = []
    for r in now.to_dict("records"):
        members = _members(f, days, r["sector"])
        sectors.append({
            "sector": r["sector"], "rank": int(r["rank"]), "prev_rank": prev_rank.get(r["sector"]),
            "score": round(float(r["score"]), 1), "n": r["n"], "n_all": r["n_all"],
            "ret5": _pct(r["ret5"]), "ret21": _pct(r["ret21"]), "up_ratio21": _pct(r["up_ratio21"]),
            "inst_ratio": None if r["inst_ratio"] is None else round(float(r["inst_ratio"]), 2),
            "inst_breadth": _pct(r["inst_breadth"]), "above_ma20": _pct(r["above_ma20"]),
            "limit_up": r["limit_up"],
            "foreign_chg": None if r["foreign_chg"] is None else round(r["foreign_chg"], 2),
            "big_chg": None if r["big_chg"] is None else round(r["big_chg"], 2),
            "status": r["status"], "leaders": members[:LEADERS_PER_SECTOR], "members": members,
        })
    top = [s for s in sectors if s["rank"] <= TOP_N]
    top_now = {s["sector"] for s in top}
    top_before = {s for s, r in prev_rank.items() if r <= TOP_N}
    return {
        "date": day.date().isoformat(), "compare_date": pd.Timestamp(days[-1 - COMPARE_DAYS]).date().isoformat(),
        "sectors": sectors, "top": top, "member_counts": counts,
        "heating": [s for s in top if s["sector"] not in top_before],
        "cooling": [{"sector": s, "prev_rank": r, "rank": next((x["rank"] for x in sectors if x["sector"] == s), None)}
                    for s, r in sorted(prev_rank.items(), key=lambda kv: kv[1]) if r <= TOP_N and s not in top_now],
    }
