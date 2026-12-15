"""主題 3：大戶（集保 400 張以上）訊號回測。定義跑前固定（12/14 Cody：b＋c、5/10/20 日、崩跌週另看且要特別關注）。只讀 DB 複本。
(b) streak3：lv12_15_pct 連 3 週上升（需 4 筆）  (c) cum4：近 4 週累計變化，當週前 10%
母體：前 20 日均成交值 ≥ 3000 萬、當週股本變動 ≤ 0.3%。進場：集保資料日之後第一個交易日收盤（資料週末才公布）。
報酬：還原價，減同日母體平均＝超額。崩跌週：母體當週（集保資料日那週）報酬中位數 ≤ −4%（同 P1）。"""
import sys
import numpy as np
import pandas as pd
import duckdb
from _paths import ROOT, DATA, WORK
sys.path.insert(0, str(ROOT))
from recommend.data import adj_multiplier, event_factors, EVENTS_PATH
from research.verdict import grade

DB = str(DATA / "screener.db")
c = duckdb.connect(DB, read_only=True)
px = c.execute("select stock_id, date, close, volume from daily_prices where date >= '2025-10-01'").df()
sh = c.execute("select stock_id, date, lv12_15_pct pct, total_shares from shareholder where total_shares > 0").df()
c.close()
px["date"] = pd.to_datetime(px["date"]); sh["date"] = pd.to_datetime(sh["date"])
px = px.sort_values(["stock_id", "date"]).reset_index(drop=True)
ev = pd.read_csv(str(DATA / "corporate_events.csv"), dtype={"stock_id": str})
px["ac"] = px["close"] * adj_multiplier(px, event_factors(ev, px))
g = px.groupby("stock_id", sort=False)
px["turn20"] = (px["close"] * px["volume"] * 1000).groupby(px["stock_id"]).transform(lambda s: s.rolling(20).mean())
for n in (5, 10, 20):
    px[f"f{n}"] = g["ac"].shift(-n) / px["ac"] - 1          # 從「進場日」收盤起算
px["wret"] = px["ac"] / g["ac"].shift(5) - 1               # 約一週報酬（崩跌週用）
days = np.array(sorted(px["date"].unique()))

sh = sh.sort_values(["stock_id", "date"])
gs = sh.groupby("stock_id")
sh["d1"] = gs["pct"].diff()
sh["streak3"] = (sh["d1"] > 0).astype(float).where(sh["d1"].notna()).groupby(sh["stock_id"]).transform(lambda s: s.rolling(3).min())
sh["cum4"] = sh["pct"] - gs["pct"].shift(4)
sh["share_chg"] = (sh["total_shares"] / gs["total_shares"].shift(1) - 1).abs()
# 進場日＝資料日之後第一個交易日
idx = np.searchsorted(days, sh["date"].to_numpy(), side="right")
sh = sh[idx < len(days)].copy(); sh["entry"] = days[idx[idx < len(days)]]
on_data = px[["stock_id", "date", "turn20", "wret"]].rename(columns={"date": "date_d"})
sh = sh.merge(on_data, left_on=["stock_id", "date"], right_on=["stock_id", "date_d"], how="left")
sh = sh.merge(px[["stock_id", "date", "f5", "f10", "f20"]].rename(columns={"date": "entry"}), on=["stock_id", "entry"], how="left")
pool = sh[(sh["turn20"] >= 3e7) & (sh["share_chg"] <= 0.003)].dropna(subset=["f20"]).copy()
for n in (5, 10, 20):
    pool[f"x{n}"] = pool[f"f{n}"] - pool.groupby("date")[f"f{n}"].transform("mean")
crash = pool.groupby("date")["wret"].median() <= -0.04
pool["crash"] = pool["date"].map(crash)
pool["top_cum4"] = pool.groupby("date")["cum4"].rank(pct=True, method="average") > 0.9
print(f"母體 股票×週 {len(pool)}，週數 {pool['date'].nunique()}（{pool['date'].min().date()}～{pool['date'].max().date()}），"
      f"崩跌週 {int(crash.sum())}：{[d.strftime('%m/%d') for d in crash[crash].index]}")

def show(name, mask):
    for label, sub in (("全部", pool[mask]), ("一般週", pool[mask & ~pool["crash"]]), ("★崩跌週", pool[mask & pool["crash"]])):
        parts = []
        for n in (5, 10, 20):
            v = grade(sub[f"x{n}"], sub["date"])
            parts.append(f"{n}日 {v['mean']*100:+.2f}% t={v['t']:.2f}" + (f" [{v['label']}]" if n == 20 else ""))
        v = grade(sub["x20"], sub["date"])
        print(f"  {name} {label:<4} n={len(sub):5d} 週{sub['date'].nunique():3d} | " + " | ".join(parts)
              + f" | 20日前半{v['first_half_mean']*100:+.2f}/後半{v['second_half_mean']*100:+.2f}")

print("\n(b) 大戶連 3 週增加"); show("(b)", pool["streak3"] == 1)
print("\n(c) 大戶 4 週累計增幅前 10%"); show("(c)", pool["top_cum4"])
print("\n參考：(c) 反面＝4 週累計減幅最多 10%"); show("(c反)", pool.groupby("date")["cum4"].rank(pct=True, method="average") <= 0.1)
