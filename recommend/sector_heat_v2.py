"""離線研究用的主流分數與剛轉強標記。"""

import numpy as np
import pandas as pd

from recommend.sector_heat import MIN_MEMBERS


MIN_TURNOVER_CANDIDATES = (1e8, 5e7, 3e7)
DEFAULT_WEIGHTS = (0.25, 0.25, 0.5)
_SCORE_METRICS = ("med21", "up_ratio21", "inst_ratio")
_MAINSTREAM_COLUMNS = ["sector", "n", "n_all", *_SCORE_METRICS, "score"]
_IGNITION_COLUMNS = ["sector", "rank5_now", "rank5_prev", "up_ratio5", "vol_ratio", "flag"]


def _turnover(rows: pd.DataFrame) -> pd.Series:
    values = rows["volume"] * 1000 * rows["close"]
    return values.where(np.isfinite(values) & (rows["volume"] >= 0) & (rows["close"] > 0))


def liquid_members(f: pd.DataFrame, day: pd.Timestamp, min_turnover: float) -> pd.DataFrame:
    """以排除當日的前 20 個市場交易日成交值篩選當日成員。"""
    day = pd.Timestamp(day)
    today = f.loc[(f["date"] == day) & f["meta_sector"].fillna("").ne("")]
    dates = sorted(f.loc[f["date"] < day, "date"].unique())[-20:]
    if len(dates) < 20 or today.empty:
        return today.iloc[:0]
    history = f.loc[f["date"].isin(dates) & f["stock_id"].isin(today["stock_id"])]
    turnovers = history.assign(turnover=_turnover(history)).pivot(index="date", columns="stock_id", values="turnover")
    averages = turnovers.reindex(dates).mean(skipna=False)
    return today[today["stock_id"].isin(averages.index[averages >= min_turnover])]


def _member_returns(f: pd.DataFrame, days: list, i: int, sessions: int, min_turnover: float) -> pd.DataFrame:
    if i < sessions:
        return f.iloc[:0].assign(period_return=np.nan)
    members = liquid_members(f, days[i], min_turnover)
    if members.empty:
        return members.assign(period_return=np.nan)
    window = f.loc[f["date"].isin(days[i - sessions:i + 1]) & f["stock_id"].isin(members["stock_id"])]
    returns = window["_dr"].where(window["_ac"].gt(0) & np.isfinite(window["_ac"]))
    adjusted = window.assign(period_return=returns).pivot(index="date", columns="stock_id", values="period_return")
    daily = adjusted.reindex(days[i - sessions + 1:i + 1])
    first = window.loc[(window["date"] == days[i - sessions]) & window["_ac"].gt(0) & np.isfinite(window["_ac"]), "stock_id"]
    complete = daily.columns.intersection(first)
    compounded = (1 + daily[complete]).prod(min_count=sessions) - 1
    return members.assign(period_return=members["stock_id"].map(compounded)).dropna(subset=["period_return"])


def _weigh_scores(table: pd.DataFrame, weights: tuple[float, float, float]) -> pd.Series:
    scores = [table[field].rank(pct=True) * weight for field, weight in zip(_SCORE_METRICS, weights) if weight]
    return sum(scores) * 100


def mainstream_scores(f: pd.DataFrame, days: list, i: int, min_turnover: float,
                      weights: tuple[float, float, float] = DEFAULT_WEIGHTS) -> pd.DataFrame:
    """使用當日流動且有完整報酬資料的成員，計算族群橫截面分數。"""
    members = _member_returns(f, days, i, 21, min_turnover)
    totals = f.loc[f["date"] == days[i]].groupby("meta_sector")["stock_id"].nunique()
    rows = []
    for sector, group in members.groupby("meta_sector"):
        if len(group) < MIN_MEMBERS:
            continue
        cap = group["_mcap"].where(group["_mcap"].gt(0) & np.isfinite(group["_mcap"])).sum(min_count=len(group))
        rows.append({"sector": sector, "n": len(group), "n_all": int(totals[sector]),
                     "med21": group["period_return"].median(), "up_ratio21": group["period_return"].gt(0).mean(),
                     "inst_ratio": group["_net5"].mul(group["close"]).sum() / cap * 100 if cap > 0 else np.nan})
    if not rows:
        return pd.DataFrame(columns=_MAINSTREAM_COLUMNS)
    table = pd.DataFrame(rows)
    return table.assign(score=_weigh_scores(table, weights))


def _sector_ranks(members: pd.DataFrame) -> pd.Series:
    groups = members.groupby("meta_sector")["period_return"]
    medians = groups.median().loc[lambda values: groups.size().reindex(values.index) >= MIN_MEMBERS]
    return medians.rank(ascending=False, method="min")


def _volume_growth(f: pd.DataFrame, days: list, members: pd.DataFrame) -> pd.Series:
    sectors = members.set_index("stock_id")["meta_sector"]
    window = f.loc[f["date"].isin(days) & f["stock_id"].isin(sectors.index)]
    by_day = _turnover(window).groupby([window["date"], window["stock_id"].map(sectors)])
    observed = by_day.count().unstack()
    expected = sectors.value_counts()
    daily = by_day.sum().unstack().where(observed.eq(expected, axis=1)).reindex(days)
    baseline = daily.iloc[:20].mean(skipna=False) * 5
    return daily.iloc[20:].sum(min_count=5) / baseline.where(baseline > 0) - 1


def _ignition_mask(table: pd.DataFrame, rank_jump: int, up_ratio: float, vol_boost: float) -> pd.Series:
    return ((table["rank5_prev"] - table["rank5_now"] >= rank_jump)
            & (table["up_ratio5"] >= up_ratio) & (table["vol_ratio"] >= vol_boost))


def ignition_flags(f: pd.DataFrame, days: list, i: int, min_turnover: float,
                   rank_jump: int = 10, up_ratio: float = 0.6, vol_boost: float = 0.3) -> pd.DataFrame:
    """最近五個交易日的漲幅名次、廣度和成交值必須同時達標。"""
    if i < 25:
        return pd.DataFrame(columns=_IGNITION_COLUMNS)
    current = _member_returns(f, days, i, 5, min_turnover)
    previous = _member_returns(f, days, i - 5, 5, min_turnover)
    ranks = _sector_ranks(current)
    older_ranks = _sector_ranks(previous)
    if ranks.empty:
        return pd.DataFrame(columns=_IGNITION_COLUMNS)
    volume = _volume_growth(f, days[i - 24:i + 1], current[current["meta_sector"].isin(ranks.index)])
    rows = [{"sector": sector, "rank5_now": ranks[sector], "rank5_prev": older_ranks.get(sector, np.nan),
             "up_ratio5": group["period_return"].gt(0).mean(), "vol_ratio": volume.get(sector, np.nan)}
            for sector, group in current.groupby("meta_sector") if sector in ranks.index]
    table = pd.DataFrame(rows)
    return table.assign(flag=_ignition_mask(table, rank_jump, up_ratio, vol_boost))
