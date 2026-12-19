"""離線比較熱度 v1、主流分數 v2 和剛轉強。CLI 只讀資料並輸出 Markdown。"""

import argparse
import sys
from datetime import date
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from recommend.data import load_panel
from recommend.features import add_chip_features, add_price_features
from recommend.sector_heat import _day_table_v1 as _day_table, _prepare
from recommend.sector_heat_v2 import (
    DEFAULT_WEIGHTS, MIN_TURNOVER_CANDIDATES, _ignition_mask, _weigh_scores, ignition_flags, mainstream_scores,
)


HORIZONS = (5, 10, 20)
SPIKE_EXCLUSION = (pd.Timestamp("2026-11-24"), 20)
WEIGHT_CONTROLS = {"equal": (1 / 3, 1 / 3, 1 / 3), "median_inst": (.5, 0, .5)}
IGNITION_RULES = ((5, .5), (5, .6), (10, .5), (10, .6))


def _daily_sector_returns(f: pd.DataFrame, days: list) -> pd.DataFrame:
    rows = f.loc[f["date"].isin(days), ["stock_id", "date", "meta_sector", "close"]].sort_values(["stock_id", "date"])
    positions = rows["date"].map({day: index for index, day in enumerate(days)})
    closes = rows["close"].where(rows["close"].gt(0) & np.isfinite(rows["close"]))
    previous = closes.groupby(rows["stock_id"]).shift()
    adjacent = positions.groupby(rows["stock_id"]).diff().eq(1)
    change = (closes / previous - 1).where(adjacent & rows["meta_sector"].fillna("").ne(""))
    return change.groupby([rows["date"], rows["meta_sector"]]).mean().unstack().reindex(days)


def _forward_returns(daily: pd.DataFrame, horizon: int) -> pd.DataFrame:
    growth = 1 + daily.iloc[::-1]
    return growth.rolling(horizon, min_periods=horizon).apply(np.prod, raw=True).iloc[::-1].shift(-1) - 1


def _v1_scores(window: pd.DataFrame, days: list, i: int) -> pd.DataFrame:
    if i < 21:
        return pd.DataFrame(columns=["sector", "score"])
    today = window["date"].eq(days[i])
    liquid = window.loc[today & window["liq"].fillna(False).astype(bool)]
    known_cap = liquid["_mcap"].gt(0) & np.isfinite(liquid["_mcap"])
    unscorable = liquid.loc[~known_cap, "meta_sector"].unique()
    if len(unscorable):
        window = window.copy()
        window.loc[today & window["meta_sector"].isin(unscorable), "liq"] = False
    result = _day_table(window, days, i)
    return result[["sector", "score"]] if not result.empty else pd.DataFrame(columns=["sector", "score"])


def _stat(values: pd.Series) -> float | None:
    average = values.mean()
    return float(average) if pd.notna(average) else None


def _daily_score_metrics(scores: pd.DataFrame, future: pd.Series) -> dict:
    pairs = scores.set_index("sector")[["score"]].join(future.rename("fwd20")).dropna()
    count = len(pairs)
    ranked = pairs.sort_values("score", ascending=False, kind="stable")["fwd20"]
    fifth = max(1, count // 5)
    top = _stat(ranked.head(fifth))
    enough = count > 1 and pairs["score"].nunique() > 1 and pairs["fwd20"].nunique() > 1
    return {"count": count, "ic": pairs["score"].rank().corr(pairs["fwd20"].rank()) if enough else None,
            "top20_fwd20": top, "all_fwd20": _stat(future) if count else None,
            "spread": top - ranked.tail(fifth).mean() if count > 1 else None}


def _score_summary(rows: list[dict]) -> dict:
    frame = pd.DataFrame(rows, columns=["date", "count", "ic", "top20_fwd20", "all_fwd20", "spread"])
    return {"count": int(frame["count"].sum()),
            **{field: _stat(frame[field]) for field in ("ic", "top20_fwd20", "all_fwd20", "spread")}}


def _ignition_summary(rows: list[dict]) -> dict:
    frame = pd.DataFrame(rows, columns=["date", *HORIZONS])
    return {"count": len(frame), **{f"excess_fwd{length}": _stat(frame[length]) for length in HORIZONS},
            "win_rate": {length: _stat(frame[length].dropna().gt(0)) for length in HORIZONS}}


def _with_years(rows, years, summarize):
    return {**summarize(rows), "by_year": {year: summarize([row for row in rows if row["date"].year == year])
                                         for year in years}}


def adoption_recommendation(baseline: dict, candidate: dict) -> str:
    tolerances = {"ic": .01, "top20_fwd20": .003}
    years = baseline["by_year"]
    comparisons = [(baseline, candidate)] + [(years[year], candidate["by_year"].get(year, {})) for year in years]
    if len(years) >= 2 and all(
        reference.get(metric) is not None and proposed.get(metric) is not None
        and proposed[metric] + tolerance >= reference[metric]
        for reference, proposed in comparisons for metric, tolerance in tolerances.items()
    ):
        return "建議採用"
    return "不建議"


def run_backtest(f: pd.DataFrame, days: list, start: pd.Timestamp,
                 exclude: tuple[pd.Timestamp, int] | None = None) -> dict:
    """f 為已經過 v1 _prepare 的行情特徵，排除僅作用於訊號日。"""
    dates = pd.DatetimeIndex(days)
    if dates.has_duplicates or not dates.is_monotonic_increasing:
        raise ValueError("交易日須唯一且遞增")
    days = list(dates)
    start = pd.Timestamp(start)
    excluded = set()
    if exclude and pd.Timestamp(exclude[0]) in dates:
        center = dates.get_loc(pd.Timestamp(exclude[0]))
        radius = exclude[1]
        excluded = set(range(max(0, center - radius), min(len(days), center + radius + 1)))
    signal_days = [(i, day) for i, day in enumerate(days[:-20]) if day >= start and i not in excluded]
    years = sorted({day.year for day in days if day >= start})
    daily = _daily_sector_returns(f, days)
    forward = {length: _forward_returns(daily, length) for length in HORIZONS}
    score_rows = {"v1": []}
    for turnover in MIN_TURNOVER_CANDIDATES:
        for label in ("default", *WEIGHT_CONTROLS):
            score_rows[f"v2_{int(turnover / 1e6)}m_{label}"] = []
    ignition_rows = {(int(turnover / 1e6), jump, breadth): [] for turnover in MIN_TURNOVER_CANDIDATES
                     for jump, breadth in IGNITION_RULES}
    chronological = f.sort_values("date", kind="stable")
    boundaries = chronological["date"].searchsorted(days).tolist() + [len(chronological)]
    sample_count = 0
    for i, day in signal_days:
        window = chronological.iloc[boundaries[max(0, i - 25)]:boundaries[i + 1]]
        future = {length: forward[length].loc[day] for length in HORIZONS}
        excess = {length: values - values.mean() for length, values in future.items()}
        sample_count += int(future[20].count())
        daily_scores = {"v1": _v1_scores(window, days, i)}
        for turnover in MIN_TURNOVER_CANDIDATES:
            millions = int(turnover / 1e6)
            scores = mainstream_scores(window, days, i, turnover)
            daily_scores[f"v2_{millions}m_default"] = scores
            for label, weights in WEIGHT_CONTROLS.items():
                daily_scores[f"v2_{millions}m_{label}"] = scores.assign(score=_weigh_scores(scores, weights))
            flags = ignition_flags(window, days, i, turnover)
            for jump, breadth in IGNITION_RULES:
                matched = flags.loc[_ignition_mask(flags, jump, breadth, .3), "sector"]
                for sector in matched:
                    ignition_rows[(millions, jump, breadth)].append({"date": day, **{
                        length: values.get(sector, np.nan) for length, values in excess.items()}})
        for label, scores in daily_scores.items():
            score_rows[label].append({"date": day, **_daily_score_metrics(scores, future[20])})

    mainstream = {label: _with_years(rows, years, _score_summary) for label, rows in score_rows.items()}
    for label, row in mainstream.items():
        if label != "v1":
            row["recommendation"] = adoption_recommendation(mainstream["v1"], row)
    ignition = {parameters: _with_years(rows, years, _ignition_summary) for parameters, rows in ignition_rows.items()}
    for row in ignition.values():
        passes = len(years) >= 2 and all(period["excess_fwd10"] is not None and period["excess_fwd10"] > 0
                                       for period in row["by_year"].values())
        row["recommendation"] = "建議採用" if passes else "觀察用"
    return {"start": start, "through": dates[-1] if len(dates) else None, "excluded": exclude,
            "days_excluded": sum(days[i] >= start and i < len(days) - 20 for i in excluded),
            "sample_count": sample_count, "years": years, "mainstream": mainstream, "ignition": ignition}


def render_markdown(result: dict) -> str:
    def display(value, fmt):
        return "—" if value is None else format(value, fmt)

    start = result["start"].date().isoformat()
    through = result["through"].date().isoformat() if result["through"] is not None else "—"
    excluded = result["excluded"]
    period = (f"排除 {pd.Timestamp(excluded[0]).date()} 前後各 {excluded[1]} 個交易日（含當日）。"
              f"實際排除 {result['days_excluded']} 個可評估訊號日。" if excluded else "含全部可評估訊號日。")
    lines = ["## 評估結果", "", f"行情期間 {start} 至 {through}。{period}可評估族群日 {result['sample_count']:,} 筆。",
             "", "### 主流分數", "",
             "| 模型 | 年度 | 樣本 | IC | 前 20% 後 20 日 | 全族群後 20 日 | 前後 20% 差 | 建議 |",
             "|---|---|---:|---:|---:|---:|---:|---|"]
    for label, summary in result["mainstream"].items():
        for year, metrics in [("全期", summary), *summary["by_year"].items()]:
            spread = metrics["spread"]
            lines.append(f"| {label} | {year} | {metrics['count']:,} | {display(metrics['ic'], '+.4f')} | "
                         f"{display(metrics['top20_fwd20'], '+.2%')} | {display(metrics['all_fwd20'], '+.2%')} | "
                         f"{f'{spread * 100:+.2f} pp' if spread is not None else '—'} | {metrics.get('recommendation', '—')} |")
    lines.extend(["", "### 剛轉強", "",
                  "| 前 20 日均成交值（百萬元） | 名次前進 | 上漲比例 | 年度 | 觸發 | 超額 5 日 | 超額 10 日 | 超額 20 日 | 勝率 5 日 | 勝率 10 日 | 勝率 20 日 | 建議 |",
                  "|---:|---:|---:|---|---:|---:|---:|---:|---:|---:|---:|---|"])
    for (millions, jump, breadth), summary in result["ignition"].items():
        for year, metrics in [("全期", summary), *summary["by_year"].items()]:
            excess = " | ".join(display(metrics[f"excess_fwd{length}"], "+.2%") for length in HORIZONS)
            wins = " | ".join(display(metrics["win_rate"][length], ".1%") for length in HORIZONS)
            lines.append(f"| {millions} | {jump} | {breadth:.0%} | {year} | {metrics['count']:,} | {excess} | "
                         f"{wins} | {metrics.get('recommendation', '—')} |")
    return "\n".join(["# 熱度 v2 回測", "", "最後由 Cody 決定是否採用。",
                      "報酬以原始收盤價的族群等權日報酬連乘，自次一交易日起算。超額為扣除同日訊號起算的全族群平均。",
                      "勝率是同期間超額報酬大於零的比例。v2 的三種權重與三個流動性門檻全部交叉比較。",
                      "v2 權重名稱 default 為 25／25／50，equal 為三項等權，median_inst 為 50／0／50。",
                      "v1 與 v2 以同一股票池與當時已知的股數重算。v1 結果可能與舊回測的 IC 0.127 不同。",
                      "族群歸屬使用載入的 stock_universe.csv。法人占比需要完整成員市值，缺股數的族群當日不算分。",
                      "尾端未有完整 20 日前瞻的訊號日不計。缺資料以 — 標示。", "", *lines, ""])


def _load_features(data_dir: Path, *, require_events: bool = False) -> pd.DataFrame:
    panel = load_panel(db_path=str(data_dir / "screener.db"), universe_path=str(data_dir / "stock_universe.csv"),
                       events_path=str(data_dir / "corporate_events.csv"), allow_writable_fallback=False,
                       require_events=require_events)
    panel["total_shares"] = panel["total_shares"].where(panel["big_date"].notna())
    return _prepare(add_chip_features(add_price_features(panel)))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", required=True, type=Path)
    parser.add_argument("--start", type=date.fromisoformat, default=date(2025, 1, 2))
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args(argv)
    destination = args.out.expanduser()
    absolute = destination.resolve()
    if any(part.casefold() == "docs" for path in (destination, absolute) for part in path.parts[:-1]):
        parser.error("回測報告不可寫入 docs/")
    if absolute.suffix.lower() != ".md":
        parser.error("--out 必須是 Markdown 檔（.md）")
    try:
        features = _load_features(args.data_dir.expanduser())
    except (duckdb.Error, OSError) as error:
        parser.exit(2, f"無法唯讀載入指定資料：{error}\n")
    days = sorted(features["date"].unique())
    start = pd.Timestamp(args.start)
    reports = [render_markdown(run_backtest(features, days, start, exclude)) for exclude in (None, SPIKE_EXCLUSION)]
    first, second = reports
    # 共用方法說明留一份，後面兩組表分開列。
    report = first.replace("## 評估結果", "## 完整樣本", 1)
    report += "\n## 排除異常日視窗\n" + second.split("## 評估結果", 1)[1]
    absolute.write_text(report, encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
