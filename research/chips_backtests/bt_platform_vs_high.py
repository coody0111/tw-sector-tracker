"""平台突破帶量 vs 創波段高爆量：之後報酬、失敗率。只讀 DB。"""
import sys
import duckdb
import numpy as np
import pandas as pd

from _paths import ROOT, DATA, WORK
sys.path.insert(0, str(ROOT))
from recommend.data import EVENTS_PATH, adj_multiplier, event_factors  # noqa: E402

DB = sys.argv[1] if len(sys.argv) > 1 else str(DATA / "screener.db")
con = duckdb.connect(DB, read_only=True)
px = con.execute("SELECT stock_id, date, open, high, low, close, volume FROM daily_prices").df()
con.close()
px["date"] = pd.to_datetime(px["date"])
px = px.sort_values(["stock_id", "date"]).reset_index(drop=True)
ev = pd.read_csv(str(DATA / "corporate_events.csv"), dtype={"stock_id": str})
adj = adj_multiplier(px, event_factors(ev, px))
for c in ("open", "high", "low", "close"):
    px["a" + c] = px[c] * adj

g = px.groupby("stock_id", sort=False)
ac = g["aclose"]
traded = px["volume"].where(px["volume"] > 0)
v20 = traded.groupby(px["stock_id"]).transform(lambda s: s.shift(1).rolling(20, min_periods=15).mean())
px["vr"] = px["volume"] / v20
px["hi20"] = ac.transform(lambda s: s.shift(1).rolling(20).max())
px["lo20"] = ac.transform(lambda s: s.shift(1).rolling(20).min())
px["rng20"] = px["hi20"] / px["lo20"] - 1
px["hi120"] = g["ahigh"].transform(lambda s: s.shift(1).rolling(120).max())
px["ret60"] = ac.shift(1) / ac.shift(61) - 1
px["prev"] = ac.shift(1)
turn = px["volume"] * 1000 * px["close"]
px["liq"] = turn.groupby(px["stock_id"]).transform(lambda s: s.shift(1).rolling(20).mean()) >= 1e8
nxt_open = g["aopen"].shift(-1)
for n in (5, 10, 20, 60):
    px[f"r{n}"] = ac.shift(-n) / nxt_open - 1          # 隔天開盤進場，持有到第 n 天收盤
# 失敗：之後 10 天內收盤跌破訊號日低點
fut_min = ac.transform(lambda s: s[::-1].rolling(10, min_periods=10).min()[::-1].shift(-1))
px["fail10"] = fut_min < px["alow"]
px["year"] = px["date"].dt.year
vm20 = traded.groupby(px["stock_id"]).transform(lambda s: s.shift(1).rolling(20, min_periods=15).mean())
vm40 = traded.groupby(px["stock_id"]).transform(lambda s: s.shift(21).rolling(20, min_periods=15).mean())
px["vshrink"] = vm20 / vm40
rngd = px["high"] - px["low"]
px["cpos"] = ((px["close"] - px["low"]) / rngd.where(rngd > 0)).fillna(1.0)   # 一字板算收最高
px["gap"] = g["aopen"].shift(-1) / px["aclose"] - 1
tx = pd.read_pickle(str(WORK / "taiex_full.pkl"))
tx["above"] = tx["close"] > tx["close"].rolling(60).mean()      # 同 recommend.regime：收盤 > 含當天 60 日均
px["above"] = px["date"].map(tx.set_index("date")["above"])
px = px[px["above"].notna() & px["hi120"].notna() & px["ret60"].notna()]
px = px[(px["date"] >= "2020-07-01") & px["liq"] & px["r20"].notna()]

up = px["aclose"] > px["prev"] * 1.03
big = px["vr"] >= 2
platform = (px["rng20"] <= 0.15) & (px["aclose"] > px["hi20"])
newhigh = px["aclose"] > px["hi120"]
ran = px["ret60"] >= 0.30

plat = (px["rng20"] <= 0.10) & (px["aclose"] > px["hi20"]) & (px["vshrink"] <= 0.8)
huge = px["vr"] >= 3
B = newhigh & ~(px["rng20"] <= 0.15) & ran & up & huge
groups = {
    "A 窄平台量縮後突破、3倍量（沒過波段高）": plat & ~newhigh & up & huge,
    "A2 同上＋同時創波段高": plat & newhigh & up & huge,
    "B 創波段高爆量（全部）": B,
    "B-收高檔（收盤在當日區間上 30%）": B & (px["cpos"] >= 0.7),
    "B-收中間": B & (px["cpos"] >= 0.3) & (px["cpos"] < 0.7),
    "B-收低檔／長上影（下 30%）": B & (px["cpos"] < 0.3),
    "B-隔天開高 >1%": B & (px["gap"] > 0.01),
    "B-隔天開平 ±1%": B & (px["gap"].abs() <= 0.01),
    "B-隔天開低 <−1%": B & (px["gap"] < -0.01),
    "B2 創波段高帶量（剛起漲，對照）": newhigh & ~(px["rng20"] <= 0.15) & ~ran & up & big,
    "對照：所有帶量上漲日": up & big,
}

def dedup(d):  # 同一檔 20 個交易日內只算第一次，減少重疊
    keep, last = [], {}
    for i, sid, dt in zip(d.index, d["stock_id"], d["date"]):
        if sid in last and (dt - last[sid]).days < 28:
            continue
        last[sid] = dt
        keep.append(i)
    return d.loc[keep]


pool_mean = px.groupby("date")["r20"].mean()


def tstat(s):
    if len(s) < 10:
        return np.nan
    x = s["r20"] - s["date"].map(pool_mean)
    e = (x - x.mean()).groupby(s["date"].dt.to_period("M")).sum()
    se = np.sqrt((e ** 2).sum()) / len(x)
    return x.mean() / se if se > 0 else np.nan


rows = []
B_ids = set(dedup(px[B]).index)
for name, m in groups.items():
    d = px[m & px.index.isin(B_ids)] if name.startswith("B-") else dedup(px[m])
    for reg, dd in (("季線上", d[d["above"] == True]), ("季線下", d[d["above"] == False])):
        for yr, s in [("全部", dd)] + list(dd.groupby("year")):
            rows.append({"組": name, "大盤": reg, "年": yr, "n": len(s),
                         "20日平均": s["r20"].mean() * 100, "60日平均": s["r60"].mean() * 100,
                         "20日中位": s["r20"].median() * 100, "20日勝率": (s["r20"] > 0).mean() * 100,
                         "20日超額": (s["r20"] - s["date"].map(pool_mean)).mean() * 100,
                         "10日內跌破": s["fail10"].mean() * 100, "超額t(月群集)": tstat(s)})
out = pd.DataFrame(rows)
pd.set_option("display.width", 250, "display.max_columns", 20, "display.max_rows", 200)
for reg in ("季線上", "季線下"):
    print("=====", reg)
    print(out[(out["年"] == "全部") & (out["大盤"] == reg)].drop(columns=["年", "大盤"]).round(2).to_string(index=False))
    print()
    o = out[out["大盤"] == reg]
    print(o.pivot(index="組", columns="年", values="20日平均").reindex(list(groups)).round(2).to_string())
    print(o.pivot(index="組", columns="年", values="n").reindex(list(groups)).to_string())
    print()
print("===== 不分季線（全部）：前半 2020-23 vs 後半 2024-26 的 20 日超額")
for name, m in groups.items():
    d = px[m & px.index.isin(B_ids)] if name.startswith("B-") else dedup(px[m])
    a, b = d[d["year"] <= 2023], d[d["year"] >= 2024]
    ex = lambda z: (z["r20"] - z["date"].map(pool_mean)).mean() * 100
    print(f"{name:<28} 前半 n={len(a):4d} {ex(a):6.2f}  t={tstat(a):5.2f} | 後半 n={len(b):4d} {ex(b):6.2f}  t={tstat(b):5.2f}")
pool = px.groupby(["above", "year"])["r20"].mean().unstack() * 100
print("股票池 20 日平均（每個股票日）"); print(pool.round(2).to_string())

print("===== 季線上 vs 下：原始 20 日報酬差（月群集 t）")
def raw_t(s):
    x = s["r20"]; e = (x - x.mean()).groupby(s["date"].dt.to_period("M")).sum()
    return x.mean(), np.sqrt((e ** 2).sum()) / len(x)
for name in ["B 創波段高爆量（全部）", "B-收高檔（收盤在當日區間上 30%）", "B2 創波段高帶量（剛起漲，對照）", "對照：所有帶量上漲日"]:
    m = groups[name]
    d = px[m & px.index.isin(B_ids)] if name.startswith("B-") else dedup(px[m])
    (ma, sa), (mb, sb) = raw_t(d[d["above"] == True]), raw_t(d[d["above"] == False])
    nb_m = d[d["above"] == False]["date"].dt.to_period("M").nunique()
    print(f"{name:<26} 上 {ma*100:5.2f} 下 {mb*100:6.2f} 差 {100*(ma-mb):5.2f} t={(ma-mb)/np.hypot(sa,sb):4.2f} 季線下樣本來自 {nb_m} 個月")
# 抽查一筆 B2
d = dedup(px[groups["B2 創波段高帶量（剛起漲，對照）"]])
r = d.sample(1, random_state=7).iloc[0]
print("抽查", r["stock_id"], r["date"].date(), "收", r["close"], "前收(還原)", round(r["prev"], 2), "還原收", round(r["aclose"], 2),
      "120高", round(r["hi120"], 2), "vr", round(r["vr"], 2), "ret60", round(r["ret60"], 3), "r20", round(r["r20"], 4))
