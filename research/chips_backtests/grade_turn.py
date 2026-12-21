"""④ 剛轉強研究分級。只讀行情，不發布標記。"""

from __future__ import annotations

import json
import sys
from datetime import date
from math import isfinite
from pathlib import Path
from tempfile import NamedTemporaryFile

import duckdb
import pandas as pd

if __name__ == "__main__":
    if __package__:
        from ._paths import DATA, ROOT
    else:
        from _paths import DATA, ROOT
        sys.path.insert(0, str(ROOT))

from recommend.sector_heat_v2 import MIN_TURNOVER_CANDIDATES, _ignition_mask, ignition_flags
from research.verdict import grade
from scripts.bt_sector_heat_v2 import (
    HORIZONS, IGNITION_RULES, SPIKE_EXCLUSION, _daily_sector_returns, _forward_returns, _load_features,
)


COOLDOWN = 10
START = pd.Timestamp("2025-01-02")
VOL_BOOST = .30
Rule = tuple[int, float, int]  # 名次進步、上漲家數比例、最低成交值（元）
PRIMARY: Rule = (10, .60, 100_000_000)
PRIMARY_HORIZON = 10


def _eligible(days: list) -> range:
    # t-5 的流動性還需往前 20 日，尾端比照 bt_sector_heat_v2 統一留 20 日。
    return range(max(25, pd.DatetimeIndex(days).searchsorted(START)), len(days) - max(HORIZONS))


def trigger_rows(features: pd.DataFrame) -> dict[Rule, pd.DataFrame]:
    """同熱度 v2 的共同可評估區間，保留原交易日序號供逐族群去重。"""
    chron = features.sort_values("date", kind="stable")
    days = list(pd.DatetimeIndex(chron["date"].unique()))
    bounds = chron["date"].searchsorted(days).tolist() + [len(chron)]
    daily = _daily_sector_returns(chron, days)
    excess = {}
    for h in HORIZONS:
        forward = _forward_returns(daily, h)
        excess[h] = forward.sub(forward.mean(axis=1), axis=0)

    rows = {(n, b, int(t)): [] for t in MIN_TURNOVER_CANDIDATES for n, b in IGNITION_RULES}
    for i in _eligible(days):
        day = days[i]
        window = chron.iloc[bounds[i - 25]:bounds[i + 1]]
        for threshold in MIN_TURNOVER_CANDIDATES:
            flags = ignition_flags(window, days, i, threshold)
            for n, b in IGNITION_RULES:
                fired = _ignition_mask(flags, n, b, VOL_BOOST)
                for sector in flags.loc[fired, "sector"]:
                    rows[n, b, int(threshold)].append({
                        "date": day, "session": i, "sector": sector,
                        **{h: excess[h].at[day, sector] for h in HORIZONS},
                    })
    columns = ["date", "session", "sector", *HORIZONS]
    return {key: pd.DataFrame(values, columns=columns) for key, values in rows.items()}


def deduplicate(events: pd.DataFrame) -> pd.DataFrame:
    """依市場交易日序號去重，同族群保留日 t 的下一次最早是 t+11。"""
    last = {}
    keep = []
    ordered = events.sort_values("session", kind="stable")
    for session, sector in zip(ordered["session"], ordered["sector"]):
        accept = sector not in last or session - last[sector] > COOLDOWN
        keep.append(accept)
        if accept:
            last[sector] = session
    return ordered.loc[keep]


def summarize(events: pd.DataFrame) -> dict:
    """逐期送進 verdict，JSON 中報酬保留小數，無法計算的數值用 null。"""
    result = {"triggers": len(events)}
    for h in HORIZONS:
        stats = grade(events[h], events["date"])
        result[f"{h}d"] = {k: None if isinstance(v, float) and not isfinite(v) else v
                           for k, v in stats.items()}
    return result


def build_report(groups: dict[Rule, pd.DataFrame], days: list) -> dict:
    """先限制訊號日，每個組合各自去重。排除區間不挖掉報酬窗中的行情。"""
    anchor, radius = SPIKE_EXCLUSION
    center = days.index(anchor)
    excluded = range(center - radius, center + radius + 1)
    eligible = _eligible(days)
    if not eligible:
        raise ValueError("交易日不足，沒有暖機與前瞻完整的訊號日")
    combinations = {}
    for (n, b, t), raw in groups.items():
        outside = raw.loc[(raw["session"] - center).abs() > radius]
        combinations[n, b, t] = {
            "parameters": {"rank_jump": n, "up_ratio": b, "min_turnover": t},
            "deduplicated": summarize(deduplicate(raw)),
            "raw": summarize(raw),
            "excluded_deduplicated": summarize(deduplicate(outside)),
            "excluded_raw": summarize(outside),
        }
    primary = combinations[PRIMARY]
    return {
        "tried": len(combinations), "generated": date.today().isoformat(),
        "data_start": days[0].date().isoformat(), "data_end": days[-1].date().isoformat(),
        "start": days[eligible[0]].date().isoformat(), "end": days[eligible[-1]].date().isoformat(),
        "return_unit": "fraction", "cooldown": COOLDOWN, "vol_boost": VOL_BOOST,
        "exclusion": {"date": anchor.date().isoformat(), "radius": radius,
                      "eligible_days": len(set(eligible).intersection(excluded))},
        "primary": {"parameters": primary["parameters"], "horizon": PRIMARY_HORIZON,
                    "grade": primary["deduplicated"][f"{PRIMARY_HORIZON}d"]},
        "combinations": list(combinations.values()),
    }


def evaluate(data_dir: Path) -> dict:
    """沿用 v2 的唯讀 load_panel 路徑，缺事件表不能以原始價代算訊號。"""
    events = data_dir / "corporate_events.csv"
    if not events.is_file():
        raise FileNotFoundError(f"缺少還原價所需的 {events}")
    features = _load_features(data_dir, require_events=True)
    days = list(pd.DatetimeIndex(sorted(features["date"].unique())))
    anchor, _ = SPIKE_EXCLUSION
    if anchor not in days:
        raise ValueError(f"交易日曆不含 {anchor.date()}，無法建立排除對照")
    return build_report(trigger_rows(features), days)


def _number(value, fmt=".2%") -> str:
    return "—" if value is None else format(value, fmt)


def render_markdown(report: dict) -> str:
    primary = report["primary"]
    p, g = primary["parameters"], primary["grade"]
    exclusion = report["exclusion"]
    lines = [
        f"# 剛轉強分級｜共試 {report['tried']} 組（含主設定）",
        "",
        f"行情 {report['data_start']} 至 {report['data_end']}，可評估訊號日 {report['start']} 至 "
        f"{report['end']}，產生於 {report['generated']}。",
        "",
        f"**主設定**　名次進步 ≥ {p['rank_jump']}、上漲家數 ≥ {p['up_ratio']:.0%}、"
        f"流動性 ≥ {p['min_turnover']:,} 元、成交值增幅 ≥ {report['vol_boost']:.0%}。"
        f"同族群觸發後 {report['cooldown']} 個交易日內不重計。",
        "",
        f"**{primary['horizon']} 日超額分級　{g['label']}**　n={g['n']}，平均 {_number(g['mean'])}，"
        f"按月群集 t={_number(g['t'], '.2f')}，前半 {_number(g['first_half_mean'])}，"
        f"後半 {_number(g['second_half_mean'])}。",
        "",
        "超額為觸發後族群等權報酬減同日全族群平均。各期依有效樣本分級。"
        "其餘設定、期間及排除版本只供對照，不另選參數。",
        "",
        f"排除對照先移除 {exclusion['date']} 當日及前後各 {exclusion['radius']} 個交易日的訊號，"
        f"共排除 {exclusion['eligible_days']} 個可評估訊號日，報酬窗仍用完整交易日曆。",
    ]
    for key, title in (("deduplicated", "完整期間，去重"), ("raw", "完整期間，不去重"),
                       ("excluded_deduplicated", "排除後，去重"), ("excluded_raw", "排除後，不去重")):
        lines.extend(["", f"## {title}", "",
                      "| 名次進步 | 上漲家數 | 流動性（萬元） | 觸發數 | 5 日 | 10 日 | 20 日 |",
                      "|---:|---:|---:|---:|---|---|---|"])
        for row in report["combinations"]:
            rule, summary = row["parameters"], row[key]
            cells = []
            for h in HORIZONS:
                grade_h = summary[f"{h}d"]
                cells.append(f"{_number(grade_h['mean'])} {grade_h['label']} (n={grade_h['n']})")
            lines.append(f"| {rule['rank_jump']} | {rule['up_ratio']:.0%} | {rule['min_turnover'] // 10000:,} "
                         f"| {summary['triggers']} | " + " | ".join(cells) + " |")
    return "\n".join(lines)


def main(data_dir: Path, root: Path) -> None:
    report = evaluate(data_dir)
    markdown = render_markdown(report)
    text = json.dumps(report, ensure_ascii=False, allow_nan=False, indent=2) + "\n"
    output = root / "research" / "results" / "turn_strong_grade.json"
    output.parent.mkdir(parents=True, exist_ok=True)
    staging = NamedTemporaryFile(dir=output.parent, delete=False, mode="w", encoding="utf-8")
    tmp = Path(staging.name)
    try:
        with staging:
            staging.write(text)
        tmp.replace(output)
    finally:
        tmp.unlink(missing_ok=True)
    print(markdown)


if __name__ == "__main__":
    try:
        main(DATA, ROOT)
    except (duckdb.Error, OSError, ValueError, KeyError, TypeError) as exc:
        sys.exit(f"無法完成剛轉強分級：{exc}")
