"""資安 8 檔逐週前 15 買／賣超分點（富邦），存 WORK 資料夾 JSON，不寫 DB。已抓過的週跳過（可續跑）。"""
import json, sys
from datetime import date, timedelta
from pathlib import Path
from _paths import ROOT, DATA, WORK
sys.path.insert(0, str(ROOT))
from scrapers.fubon_branch import FubonFetchError, FubonLayoutError, fetch_range

OUT = Path(str(WORK / "sec_branch.json"))
SEC = "2332 2480 3029 3564 6245 6416 6690 7765".split()
data = json.loads(OUT.read_text(encoding="utf-8")) if OUT.exists() else {}
mon = date(2026, 8, 3)
weeks = []
while mon <= date(2026, 12, 14):
    weeks.append((mon, min(mon + timedelta(days=4), date(2026, 12, 14))))
    mon += timedelta(days=7)
fails = 0
for sid in SEC:
    for s, e in weeks:
        k = f"{sid}|{s}|{e}"
        if k in data:
            continue
        try:
            data[k] = fetch_range(sid, s, e)
        except (FubonFetchError, FubonLayoutError) as exc:
            fails += 1
            print("失敗", k, exc, flush=True)
            continue
        OUT.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
print("完成", len(data), "/", len(SEC) * len(weeks), "失敗", fails, flush=True)
