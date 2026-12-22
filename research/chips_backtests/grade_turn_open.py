"""④ 剛轉強：隔日開盤進場重算（2026-12-22 Cody「用隔日開盤重算剛轉強」）。只讀行情，不發布標記。

grade_turn.py 假設訊號日 t 收盤買得到（族群等權日報酬從 t 收盤連乘到 t+h 收盤）。這裡改成實際做得到的：
- 訊號日 t 收盤後才知道觸發 → t+1 開盤買進族群內每一檔（等權），持有到 t+h 收盤（h＝5／10／20，持有 h 個交易日）。
- t+1 一字鎖漲停（開高低收同價且為漲停）買不到 → 那檔不進籃子。t+1 沒有行情的也不進。
- 價格用還原價（aopen／aclose），籃子買進後不再平衡（每檔報酬＝aclose[t+h] / aopen[t+1] − 1，族群＝籃子平均）。
- 超額＝該族群報酬 − 同一天所有族群（同樣算法、t+1 開盤到 t+h 收盤）的平均。
- 觸發、去重、樣本期間、12 組參數完全沿用 grade_turn.py（trigger_rows／deduplicate／_eligible），不另挑參數。
另列「t 收盤進場、同樣籃子算法」對照，分開「進場時點」跟「算法改變」各自的影響。
"""

from __future__ import annotations

import json
import sys
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd

if __name__ == "__main__":
    if __package__:
        from ._paths import DATA, ROOT
    else:
        from _paths import DATA, ROOT
        sys.path.insert(0, str(ROOT))
        sys.path.insert(0, str(Path(__file__).resolve().parent))

try:
    from research.chips_backtests import grade_turn as gt
except ImportError:                     # 直接執行腳本時
    import grade_turn as gt
from research.verdict import grade
from scripts.bt_sector_heat_v2 import HORIZONS, _load_features

ENTRIES = ("open_next", "close_t")


def _wide(features: pd.DataFrame, days: list, col: str) -> pd.DataFrame:
    return features.pivot_table(index="date", columns="stock_id", values=col, aggfunc="first").reindex(days)


def sector_returns(features: pd.DataFrame, days: list) -> dict:
    """{(進場, h): DataFrame[訊號日 × 族群]}：族群籃子報酬減同日全族群平均（超額）。"""
    aclose, aopen = _wide(features, days, "aclose"), _wide(features, days, "aopen")
    locked = _wide(features, days, "one_word").eq(True) & _wide(features, days, "limit_up").eq(True)   # 缺值＝沒鎖
    sector = features.drop_duplicates("stock_id").set_index("stock_id")["meta_sector"].reindex(aclose.columns)
    valid = lambda df: df.where(df.gt(0) & np.isfinite(df))
    aclose, aopen = valid(aclose), valid(aopen)
    out = {}
    for h in HORIZONS:
        exit_px = aclose.shift(-h)                                      # t+h 收盤
        stock = {
            "open_next": (exit_px / aopen.shift(-1) - 1).where(~locked.shift(-1, fill_value=False)),
            "close_t": exit_px / aclose - 1,
        }
        for entry, r in stock.items():
            sec = r.T.groupby(sector).mean().T                          # 族群籃子平均
            out[entry, h] = sec.sub(sec.mean(axis=1), axis=0)
    return out


def summarize(events: pd.DataFrame, table: pd.DataFrame) -> dict:
    vals = pd.Series([table.at[d, s] if s in table.columns else np.nan for d, s in zip(events["date"], events["sector"])],
                     index=events.index, dtype=float)
    g = grade(vals, events["date"])
    return {k: (None if isinstance(v, float) and not np.isfinite(v) else v) for k, v in g.items()}


def evaluate(data_dir: Path) -> dict:
    features = _load_features(data_dir, require_events=True)
    days = list(pd.DatetimeIndex(sorted(features["date"].unique())))
    groups = gt.trigger_rows(features)
    tables = sector_returns(features, days)
    combos = []
    for (n, b, t), raw in groups.items():
        dedup = gt.deduplicate(raw)
        combos.append({
            "parameters": {"rank_jump": n, "up_ratio": b, "min_turnover": t},
            "triggers": len(dedup),
            **{f"{entry}_{h}d": summarize(dedup, tables[entry, h]) for entry in ENTRIES for h in HORIZONS},
        })
    primary = next(c for c in combos if (c["parameters"]["rank_jump"], c["parameters"]["up_ratio"],
                                         c["parameters"]["min_turnover"]) == gt.PRIMARY)
    eligible = gt._eligible(days)
    return {
        "tried": len(combos), "generated": date.today().isoformat(),
        "start": days[eligible[0]].date().isoformat(), "end": days[eligible[-1]].date().isoformat(),
        "return_unit": "fraction", "entry": "t+1 開盤（一字鎖漲停不買），還原價，持有到 t+h 收盤",
        "primary": {"parameters": primary["parameters"], "horizon": gt.PRIMARY_HORIZON,
                    "open_next": primary[f"open_next_{gt.PRIMARY_HORIZON}d"],
                    "close_t": primary[f"close_t_{gt.PRIMARY_HORIZON}d"]},
        "combinations": combos,
    }


def _cell(g: dict) -> str:
    if not g or g.get("mean") is None:
        return "—"
    return f"{g['mean']:.2%} t={g['t']:.2f} {g['label']} (n={g['n']})"


def render(report: dict) -> str:
    p = report["primary"]
    lines = [f"# 剛轉強隔日開盤重算｜共試 {report['tried']} 組（同 grade_turn.py）", "",
             f"可評估訊號日 {report['start']} 至 {report['end']}，產生於 {report['generated']}。進場：{report['entry']}。", "",
             f"**主設定 10 日超額（隔日開盤）**　{_cell(p['open_next'])}，前半 {p['open_next']['first_half_mean']:.2%}，"
             f"後半 {p['open_next']['second_half_mean']:.2%}", "",
             f"對照（t 收盤進場、同樣籃子算法）：{_cell(p['close_t'])}", "",
             "| 名次進步 | 上漲家數 | 流動性（萬元） | 觸發數 | 隔日開盤 5 日 | 隔日開盤 10 日 | 隔日開盤 20 日 | t 收盤 10 日 |",
             "|---:|---:|---:|---:|---|---|---|---|"]
    for c in report["combinations"]:
        q = c["parameters"]
        lines.append(f"| {q['rank_jump']} | {q['up_ratio']:.0%} | {q['min_turnover'] // 10000:,} | {c['triggers']} | "
                     f"{_cell(c['open_next_5d'])} | {_cell(c['open_next_10d'])} | {_cell(c['open_next_20d'])} | "
                     f"{_cell(c['close_t_10d'])} |")
    return "\n".join(lines) + "\n"


def main(data_dir: Path, root: Path) -> None:
    report = evaluate(data_dir)
    out = root / "research" / "results" / "turn_strong_open_grade.json"
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(render(report))
    print(out)


if __name__ == "__main__":
    main(DATA, ROOT)
