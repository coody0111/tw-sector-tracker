"""熱度 v2（3,000 萬、預設權重）前 20% − 全部 的 20 日報酬，用 research.verdict 分級。只讀。"""
import json
import sys
from datetime import date
from math import isfinite

import pandas as pd
from _paths import ROOT, DATA
sys.path.insert(0, str(ROOT))
from recommend.data import load_panel
from recommend.features import add_chip_features, add_price_features
from recommend.sector_heat import _prepare
from recommend.sector_heat_v2 import mainstream_scores
from scripts.bt_sector_heat_v2 import _daily_sector_returns, _forward_returns
from research.verdict import grade

M = str(DATA) + "/"
panel = load_panel(db_path=str(DATA / "screener.db"),
                   universe_path=M + "stock_universe.csv", events_path=M + "corporate_events.csv", allow_writable_fallback=False)
panel["total_shares"] = panel["total_shares"].where(panel["big_date"].notna())
f = _prepare(add_chip_features(add_price_features(panel)))
days = list(pd.DatetimeIndex(sorted(f["date"].unique())))
start = pd.Timestamp("2025-01-02")
fwd = _forward_returns(_daily_sector_returns(f, days), 20)
chron = f.sort_values("date", kind="stable")
bounds = chron["date"].searchsorted(days).tolist() + [len(chron)]
rows = []
skipped = []
for i, day in enumerate(days[:-20]):
    if day < start:
        continue
    s = mainstream_scores(chron.iloc[bounds[max(0, i - 25)]:bounds[i + 1]], days, i, 3e7)
    p = s.set_index("sector")[["score"]].join(fwd.loc[day].rename("fwd")).dropna()
    if len(p) < 5:
        skipped.append((day, len(s), len(p)))
        continue
    top = p.sort_values("score", ascending=False, kind="stable")["fwd"].head(max(1, len(p) // 5))
    rows.append({"date": day, "top": top.mean(), "all": fwd.loc[day].mean(), "ex": top.mean() - fwd.loc[day].mean()})
if not rows:
    raise SystemExit("熱度回測沒有完整樣本，未產出結果檔。")
r = pd.DataFrame(rows)
print("跳過", len(skipped), skipped[:3], skipped[-3:])
print("日數", len(r), r["date"].min().date(), r["date"].max().date())
print("top", round(r["top"].mean()*100,2), "all", round(r["all"].mean()*100,2))
grades = {col: grade(r[col], r["date"]) for col in ("ex", "top")}
for col, g in grades.items():
    print(col, {k: (round(v * 100, 2) if k in ("mean", "first_half_mean", "second_half_mean") else (round(v, 2) if isinstance(v, float) else v)) for k, v in g.items()})
print(r.assign(m=r["date"].dt.to_period("Q")).groupby("m")["ex"].mean().mul(100).round(2).to_string())


def finite(value, scale=1):
    return float(value) * scale if isfinite(value) else None


excess = grades["ex"]
result = {
    "start": r["date"].min().date().isoformat(),
    "end": r["date"].max().date().isoformat(),
    "days": excess["n"],
    "top_mean": finite(r["top"].mean(), 100),
    "all_mean": finite(r["all"].mean(), 100),
    "excess_mean": finite(excess["mean"], 100),
    "grade": excess["label"],
    "t": finite(excess["t"]),
    "first_half": finite(excess["first_half_mean"], 100),
    "second_half": finite(excess["second_half_mean"], 100),
    "generated": date.today().isoformat(),
}
output = ROOT / "research" / "results" / "heat_v2_grade.json"
output.parent.mkdir(parents=True, exist_ok=True)
output.write_text(json.dumps(result, ensure_ascii=False, allow_nan=False, indent=2) + "\n", encoding="utf-8")
print(output)
