"""題目 A：族群外資廣度（成分股外資連續 K 週淨買的比例）前 20% → 之後 20 日超額。只讀 DB 複本。定義跑前固定。"""
import sys
import numpy as np
import pandas as pd
from _paths import ROOT, DATA, WORK
sys.path.insert(0, str(ROOT))
from recommend.data import load_panel
from research.verdict import grade, grade_diff

M = str(DATA) + "/"
p = load_panel(db_path=str(DATA / "screener.db"),
               universe_path=M + "stock_universe.csv", events_path=M + "corporate_events.csv", allow_writable_fallback=False)
p = p.sort_values(["stock_id", "date"]).reset_index(drop=True)
p["aclose"] = p["close"] * p["adj"]
g = p.groupby("stock_id", sort=False)
p["turn20"] = (p["close"] * p["volume"] * 1000).groupby(p["stock_id"]).transform(lambda s: s.rolling(20).mean())
p["fwd20"] = g["aclose"].shift(-21) / g["aclose"].shift(-1) - 1   # 籌碼晚上才到 → 隔天收盤進場
p["ret1"] = g["aclose"].pct_change()
p = p[p["date"] >= "2024-12-31"].copy()
p["wk"] = p["date"].dt.to_period("W")
wk = p.groupby(["stock_id", "wk"]).agg(date=("date", "max"), fnet=("foreign_net", "sum"), fcount=("foreign_net", "count"),
                                       sector=("meta_sector", "last")).reset_index()
wk = wk[wk["fcount"] > 0]
last = p.loc[p.groupby(["stock_id", "wk"])["date"].idxmax(), ["stock_id", "wk", "turn20", "fwd20"]]
wk = wk.merge(last, on=["stock_id", "wk"])
wk = wk.sort_values(["stock_id", "wk"])
for K in (2, 3, 4):
    wk[f"streak{K}"] = (wk["fnet"] > 0).astype(int).groupby(wk["stock_id"]).transform(lambda s: s.rolling(K).min())
liq = wk[wk["turn20"] >= 3e7].dropna(subset=["fwd20"])
# 族群 20 日報酬：用成分股 fwd20 等權（近似；跟熱度回測的連乘口徑略不同）
rows = []
for (week, sec), s in liq.groupby(["wk", "sector"]):
    if len(s) < 5 or not isinstance(sec, str) or not sec:
        continue
    rows.append({"date": s["date"].max(), "sector": sec, "n": len(s), "fwd": s["fwd20"].mean(),
                 **{f"b{K}": s[f"streak{K}"].mean() for K in (2, 3, 4)}})
S = pd.DataFrame(rows).dropna()
S["ex"] = S["fwd"] - S.groupby("date")["fwd"].transform("mean")
print("族群×週 樣本", len(S), "週數", S["date"].nunique(), S["date"].min().date(), "～", S["date"].max().date(),
      "每週族群數中位", int(S.groupby("date").size().median()))
for K in (3, 2, 4):
    S["top"] = S.groupby("date")[f"b{K}"].rank(pct=True, method="average") > 0.8
    t = S[S["top"]]
    v = grade(t["ex"], t["date"])
    d = grade_diff(S["fwd"], S["date"], S["top"])
    tag = "（主）" if K == 3 else ""
    print(f"\nK={K}{tag} 前20% 族群 20 日超額 {v['mean']*100:+.2f}%  t={v['t']:.2f}  前半 {v['first_half_mean']*100:+.2f} 後半 {v['second_half_mean']*100:+.2f}  n={v['n']} → {v['label']}")
    print(f"      前20% − 其他：{d['mean']*100:+.2f}%  t={d['t']:.2f}  → {d['label']}")
    q = t.assign(qq=t["date"].dt.to_period("Q")).groupby("qq")["ex"].agg(["mean", "size"])
    print("      逐季超額%:", " ".join(f"{str(i)[2:]} {m*100:+.1f}({n})" for i, (m, n) in q.iterrows()))
