# 籌碼回測腳本（2026-12-13～12-15）

結論與分級在 repo 根目錄 `待開發.md` 第一段。全部只讀 DB，不寫 DB、不推網頁。

| 腳本 | 題目 |
|---|---|
| `bt_platform_vs_high.py` | 平台突破 vs 創波段高（可加大盤季線濾網） |
| `grade_heat.py` | 族群熱度前 20% 回測分級 |
| `bt_foreign_breadth.py` | 題目 A：族群外資廣度 |
| `bt_bigholder.py` | 大戶連 3 週增／4 週累增（含崩跌週） |
| `fetch_sec_branch.py` → `analyze_sec_branch.py` | 資安 8 檔逐週分點、找 pattern（描述用，單一案例） |
| `fetch_biweekly_branch.py` → `bt_branch_b1b2.py` | B1 外資分點族群群聚、B2 本土分點追高 |

## 怎麼跑

```
# 在 repo 根目錄
python research/chips_backtests/bt_bigholder.py
```

- 路徑在 `_paths.py`：DB 預設 `data/screener.db`；桌電在 dev 資料夾跑要設 `TW_DATA_DIR` 指到 master 的 `data`（只讀）。
- 抓下來的原始資料放 `research/output/chips_backtests/`（gitignore）。`bt_platform_vs_high.py` 要 `taiex_full.pkl`，
  分點題要 `biweekly_branch.jsonl`／`sec_branch.json`：從桌電帶 `chips_backtests_work.zip` 解壓到那個資料夾，
  或重跑 `fetch_*.py`（富邦每秒 1 次，576 檔×52 段約 8 小時，可續抓）。
- 外資分點名單寫在 `bt_branch_b1b2.py` 的 `FOREIGN`（高盛、瑞銀、美林、摩根士丹利、摩根大通、野村、花旗、匯豐、麥格理、法興、法銀巴黎、大和國泰）。

桌電收進第一批小修時，在 `dev` 的 repo 根目錄執行下列 PowerShell 指令。將路徑換成桌電 `master` 工作樹的 `data`。

```powershell
$env:TW_DATA_DIR = 'C:\path\to\tw-sector-tracker\data'
python research/chips_backtests/grade_heat.py
```

腳本唯讀開啟 DB，將結果寫到 `research/results/heat_v2_grade.json`。報酬欄以百分比單位儲存（`4.21` 表示 `4.21%`），超額是與全部族群相比的百分點差。輸出後提交此 JSON，讓熱度頁在產頁時讀取。
