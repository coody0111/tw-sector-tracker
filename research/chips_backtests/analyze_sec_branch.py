"""資安 8 檔分點 pattern：誰先買、跨檔重複的分點、現在是否在出。只讀。
限制：每週只有前 15 買／賣超，沒進榜的那週當 0（低估小量進出）。"""
from _paths import ROOT, DATA, WORK
import json
from collections import defaultdict
import duckdb, pandas as pd
pd.set_option("display.width", 250, "display.max_rows", 200, "display.max_columns", 30)
D = json.load(open(str(WORK / "sec_branch.json"), encoding="utf-8"))
rows = []
for k, lst in D.items():
    sid, s, e = k.split("|")
    for r in lst:
        rows.append({"sid": sid, "week": s, "broker": r["broker"], "net": r["buy"] - r["sell"], "side": r["side"]})
df = pd.DataFrame(rows)
# 同一週同分點買賣兩邊都可能出現：用 net 加總
w = df.groupby(["sid", "week", "broker"])["net"].sum().reset_index()
weeks = sorted(w["week"].unique())
c = duckdb.connect(str(DATA / "screener.db"), read_only=True)
px = c.execute("select stock_id sid, date, close from daily_prices where stock_id in ('2332','2480','3029','3564','6245','6416','6690','7765') and date >= '2026-07-27'").df()
px["date"] = pd.to_datetime(px["date"])
px["week"] = (px["date"] - pd.to_timedelta(px["date"].dt.weekday, unit="D")).dt.strftime("%Y-%m-%d")
wk_close = px.groupby(["sid", "week"])["close"].last().unstack()

print("== 1. 每檔累計買超前 5 分點（張）＋最近 2 週（12/07～12/14）淨額")
recent = weeks[-2:]
top_by_stock = {}
for sid, g in w.groupby("sid"):
    tot = g.groupby("broker")["net"].sum().sort_values(ascending=False)
    rec = g[g["week"].isin(recent)].groupby("broker")["net"].sum()
    first = g[g["net"] > 0].groupby("broker")["week"].min()
    t5 = tot.head(5)
    top_by_stock[sid] = list(t5.index)
    p0, p1 = wk_close.loc[sid].iloc[0], wk_close.loc[sid].iloc[-1]
    print(f"\n{sid}  週收 {p0:.1f} → {p1:.1f}（{(p1/p0-1)*100:+.0f}%）")
    for b, v in t5.items():
        print(f"   {b:<14} 累計 {v:+7d}  最近2週 {int(rec.get(b, 0)):+6d}  第一次買超週 {first.get(b)}")

print("\n== 2. 跨檔：同一分點在幾檔是累計買超前 5")
cnt = defaultdict(list)
for sid, bs in top_by_stock.items():
    for b in bs:
        cnt[b].append(sid)
multi = {b: s for b, s in cnt.items() if len(s) >= 2}
for b, s in sorted(multi.items(), key=lambda x: -len(x[1])):
    print(f"   {b:<14} {len(s)} 檔：{' '.join(s)}")
if not multi:
    print("   沒有")

print("\n== 3. 時間：前 5 分點合計逐週淨買超 vs 週收（每檔）")
for sid, bs in top_by_stock.items():
    g = w[(w["sid"] == sid) & (w["broker"].isin(bs))].groupby("week")["net"].sum().reindex(weeks, fill_value=0)
    line = " ".join(f"{int(v):+5d}" for v in g.values)
    cl = " ".join(f"{v:5.0f}" for v in wk_close.loc[sid].reindex(weeks).values)
    print(f"{sid} 淨 {line}\n     收 {cl}")
print("週：", " ".join(x[5:] for x in weeks))

print("\n== 4. 前 5 分點：漲之前就在買？（大漲週＝週收比前週 ≥ +10% 的第一週）")
for sid, bs in top_by_stock.items():
    s = wk_close.loc[sid].reindex(weeks)
    jump = s.pct_change()
    big = [wk for wk, v in jump.items() if v >= 0.10]
    if not big:
        print(f"{sid}: 沒有單週 +10%"); continue
    j = big[0]
    g = w[(w["sid"] == sid) & (w["broker"].isin(bs))]
    before = g[g["week"] < j]["net"].sum(); total = g["net"].sum()
    print(f"{sid}: 第一個大漲週 {j}；前 5 分點在那之前已買 {before:+d} 張，佔全期累計 {before/total*100 if total else 0:.0f}%")
