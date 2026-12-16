"""題目 B 用：576 檔（成交值≥3000萬、族群≥5檔）2024-12-16～2026-12-11 每兩週前 15 買／賣超分點（富邦）。
存 WORK 資料夾 JSONL（一列一段），已抓過的跳過、可續跑；不寫 DB。富邦每秒最多 1 次（scrapers.fubon_branch）。"""
import json, logging, sys
from datetime import date, timedelta
from pathlib import Path
import duckdb, pandas as pd
from _paths import ROOT, DATA, WORK
sys.path.insert(0, str(ROOT))
from keep_awake import keep_awake
from scrapers.fubon_branch import FubonFetchError, FubonLayoutError, fetch_range

S = WORK
OUT = S / "biweekly_branch.jsonl"
c = duckdb.connect(str(DATA / "screener.db"), read_only=True)
t = c.execute("select stock_id, avg(close*volume*1000) t from (select *, row_number() over (partition by stock_id order by date desc) r "
              "from daily_prices where date <= '2026-12-05') where r<=120 group by 1").df()
c.close()
u = pd.read_csv(str(DATA / "stock_universe.csv"), dtype=str, encoding="utf-8-sig")
x = t[t.t >= 3e7].merge(u, on="stock_id")
ids = sorted(x[x.groupby("meta_sector").stock_id.transform("size") >= 5].stock_id)
periods, mon = [], date(2024, 12, 16)
while mon <= date(2026, 12, 7):
    periods.append((mon, min(mon + timedelta(days=11), date(2026, 12, 11))))
    mon += timedelta(days=14)
done = set()
if OUT.exists():
    for line in OUT.open(encoding="utf-8"):
        r = json.loads(line); done.add((r["sid"], r["start"]))
todo = [(s, a, b) for s in ids for a, b in periods if (s, str(a)) not in done]
print(f"股票 {len(ids)}、每檔 {len(periods)} 段、已抓 {len(done)}、這次要抓 {len(todo)}", flush=True)
fails = consec = 0
with keep_awake(), OUT.open("a", encoding="utf-8") as fh:
    for i, (sid, a, b) in enumerate(todo, 1):
        try:
            rows = fetch_range(sid, a, b)
            consec = 0
        except (FubonFetchError, FubonLayoutError) as exc:
            fails += 1; consec += 1
            print("失敗", sid, a, exc, flush=True)
            if consec >= 20:
                print("連續失敗 20 次，先停（再跑一次會續抓）", flush=True); break
            continue
        fh.write(json.dumps({"sid": sid, "start": str(a), "end": str(b), "rows": rows}, ensure_ascii=False) + "\n"); fh.flush()
        if i % 500 == 0:
            print(f"進度 {i}/{len(todo)}，失敗 {fails}", flush=True)
print(f"結束：這次 {len(todo)} 段，失敗 {fails}", flush=True)
