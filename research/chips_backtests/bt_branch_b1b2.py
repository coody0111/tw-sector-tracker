"""題目 B（定義跑前固定，照 12/14 預先登記）。只讀 DB 複本＋WORK 資料夾的分點檔。
資料：576 檔、2024-12-16～2026-12-11 每兩週一段的富邦前 15 買／賣超分點。
B1：每段回看 4 週（本段＋前一段），外資分點在族群內「累計淨買 > 0 的成分股 ≥ 3 檔」→ 該分點算 1；
    族群分數＝這種外資分點的個數；每段分數前 20% 的族群 → 之後 20 日族群超額（成分股等權，減同段全部族群平均）。
B2：前 8 週（前 4 段）外資分點合計淨買 > 0 的股票，這一段有本土分點買超進前 3、淨買 > 該段成交量 5%、
    而且這個分點以前從沒進過這檔的買超前 3 → 之後 20 日超額（減同段全部股票平均）是不是落後。
進場：段落最後一天（週五）收盤後才有資料 → 下一個交易日收盤進場。
限制：只有前 15 名，沒上榜當 0。"""
import json, sys
from collections import defaultdict
import numpy as np, pandas as pd
from _paths import ROOT, DATA, WORK
sys.path.insert(0, str(ROOT))
from recommend.data import load_panel
from research.verdict import grade, grade_diff

S = str(WORK) + "/"
M = str(DATA) + "/"
FOREIGN = {"美商高盛", "新加坡商瑞銀", "美林", "台灣摩根士丹利", "摩根大通", "港商野村", "花旗環球",
           "香港上海匯豐", "港商麥格理", "港商法國興業(停)", "法銀巴黎", "大和國泰"}

def is_foreign(b): return b.split("-")[0] in FOREIGN

# ---- 分點：每 (股, 段, 分點) 淨額；買超榜名次
net, buyrank = [], []
for line in open(S + "biweekly_branch.jsonl", encoding="utf-8"):
    r = json.loads(line)
    agg = defaultdict(int)
    for x in r["rows"]:
        agg[x["broker"]] += x["buy"] - x["sell"]   # 同分點買賣兩榜都出現：合併成一個淨額
        if x["side"] == "buy":
            buyrank.append((r["sid"], r["start"], x["broker"], x["rank"]))
    for b, v in agg.items():
        net.append((r["sid"], r["start"], r["end"], b, v))
N = pd.DataFrame(net, columns=["sid", "start", "end", "broker", "net"])
R = pd.DataFrame(buyrank, columns=["sid", "start", "broker", "rank"])
N["foreign"] = N["broker"].map(is_foreign)
periods = sorted(N["start"].unique())
pidx = {p: i for i, p in enumerate(periods)}
N["k"] = N["start"].map(pidx); R["k"] = R["start"].map(pidx)
ends = N.groupby("k")["end"].first()
print("段數", len(periods), periods[0], "～", periods[-1], " 外資分點列占比", round(N["foreign"].mean(), 3))

# ---- 價格：段落結束後下一交易日收盤進場，20 日後
p = load_panel(db_path=M + "screener.db", universe_path=M + "stock_universe.csv", events_path=M + "corporate_events.csv",
               allow_writable_fallback=False)
p = p[p["stock_id"].isin(N["sid"].unique())].sort_values(["stock_id", "date"])
p["aclose"] = p["close"] * p["adj"]
days = np.array(sorted(p["date"].unique()))
sector = p.groupby("stock_id")["meta_sector"].last()
px = p.pivot(index="date", columns="stock_id", values="aclose")
vol = p.pivot(index="date", columns="stock_id", values="volume")
rows = []
for k, e in ends.items():
    i = np.searchsorted(days, np.datetime64(e), side="right")
    if i + 20 >= len(days):
        continue
    f = px.iloc[i + 20] / px.iloc[i] - 1
    st = np.datetime64(periods[k])
    v = vol.loc[(vol.index >= st) & (vol.index <= np.datetime64(e))].sum()
    rows.append(pd.DataFrame({"sid": f.index, "k": k, "date": days[i], "fwd": f.values, "pvol": v.reindex(f.index).values}))
F = pd.concat(rows).dropna(subset=["fwd"])
F["ex"] = F["fwd"] - F.groupby("k")["fwd"].transform("mean")
F["sector"] = F["sid"].map(sector)
print("股×段 有報酬", len(F), " 段數", F["k"].nunique(), F["date"].min().date(), "～", F["date"].max().date())

# ================= B1
fn = N[N["foreign"]][["sid", "k", "broker", "net"]]
b1 = []
for k in range(1, len(periods)):
    w = fn[fn["k"].isin([k - 1, k])].groupby(["sid", "broker"])["net"].sum().reset_index()
    w = w[w["net"] > 0]
    w["sector"] = w["sid"].map(sector)
    cnt = w.groupby(["sector", "broker"])["sid"].nunique()
    score = (cnt >= 3).groupby(level=0).sum()
    b1.append(pd.DataFrame({"k": k, "sector": score.index, "score": score.values}))
B1 = pd.concat(b1)
SEC = F.groupby(["k", "sector"]).agg(date=("date", "first"), n=("sid", "size"), fwd=("fwd", "mean")).reset_index()
SEC = SEC[SEC["n"] >= 5]
SEC = SEC.merge(B1, on=["k", "sector"], how="left").fillna({"score": 0})
SEC = SEC[SEC["k"] >= 1]
SEC["ex"] = SEC["fwd"] - SEC.groupby("k")["fwd"].transform("mean")
SEC["top"] = SEC.groupby("k")["score"].rank(pct=True, method="average") > 0.8
t = SEC[SEC["top"]]
print(f"\n== B1 族群×段 {len(SEC)}，每段族群數中位 {int(SEC.groupby('k').size().median())}，分數中位 {SEC['score'].median():.0f}，"
      f"分數>0 比例 {(SEC['score']>0).mean():.2f}")
v = grade(t["ex"], t["date"]); d = grade_diff(SEC["fwd"], SEC["date"], SEC["top"])
print(f"前20% 族群 20 日超額 {v['mean']*100:+.2f}%  t={v['t']:.2f}  前半 {v['first_half_mean']*100:+.2f} 後半 {v['second_half_mean']*100:+.2f}  n={v['n']} → {v['label']}")
print(f"前20% − 其他 {d['mean']*100:+.2f}%  t={d['t']:.2f} → {d['label']}")
q = t.assign(qq=t["date"].dt.to_period("Q")).groupby("qq")["ex"].agg(["mean", "size"])
print("逐季:", " ".join(f"{str(i)[2:]} {m*100:+.1f}({n})" for i, (m, n) in q.iterrows()))

# ================= B2
fk = N[N["foreign"]].groupby(["sid", "k"])["net"].sum().unstack(fill_value=0).reindex(columns=range(len(periods)), fill_value=0)
loc = N[~N["foreign"]].merge(R, on=["sid", "k", "broker", "start"], how="inner")
top3 = loc[loc["rank"] <= 3]
first_k = R[R["rank"] <= 3].groupby(["sid", "broker"])["k"].min()   # 這個分點第一次進這檔買超前 3（含外資、全期）
top3 = top3.assign(first=top3.set_index(["sid", "broker"]).index.map(first_k))
cand = top3[(top3["first"] == top3["k"]) & (top3["k"] >= 4)]
cand = cand.merge(F[["sid", "k", "pvol"]], on=["sid", "k"])
cand = cand[cand["net"] > 0.05 * cand["pvol"]]
cand["facc"] = [fk.loc[s, k - 4:k - 1].sum() for s, k in zip(cand["sid"], cand["k"])]
ev = cand[cand["facc"] > 0].drop_duplicates(["sid", "k"])
F2 = F[F["k"] >= 4].copy()
F2["facc"] = [fk.loc[s, k - 4:k - 1].sum() if s in fk.index else 0 for s, k in zip(F2["sid"], F2["k"])]
base = F2[F2["facc"] > 0].copy()
base["ev"] = base.set_index(["sid", "k"]).index.isin(ev.set_index(["sid", "k"]).index)
e = base[base["ev"]]
print(f"\n== B2 外資前 8 週累計淨買的股×段 {len(base)}，事件 {len(e)}（{e['sid'].nunique()} 檔、{e['k'].nunique()} 段）")
v = grade(e["ex"], e["date"]); d = grade_diff(base["ex"], base["date"], base["ev"])
print(f"事件 20 日超額 {v['mean']*100:+.2f}%  t={v['t']:.2f}  前半 {v['first_half_mean']*100:+.2f} 後半 {v['second_half_mean']*100:+.2f}  n={v['n']} → {v['label']}")
print(f"事件 − 同樣外資累買但沒事件 {d['mean']*100:+.2f}%  t={d['t']:.2f} → {d['label']}")
q = e.assign(qq=e["date"].dt.to_period("Q")).groupby("qq")["ex"].agg(["mean", "size"])
print("逐季:", " ".join(f"{str(i)[2:]} {m*100:+.1f}({n})" for i, (m, n) in q.iterrows()))
ev.merge(F[["sid", "k", "date", "fwd", "ex"]], on=["sid", "k"]).to_csv(S + "b2_events.csv", index=False, encoding="utf-8-sig")
