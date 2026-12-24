# 籌碼回測腳本（2026-12-13～12-15）

結論與分級在 repo 根目錄 `待開發.md` 第一段。全部只讀 DB，不寫 DB、不推網頁。

| 腳本 | 題目 |
|---|---|
| `bt_platform_vs_high.py` | 平台突破 vs 創波段高（可加大盤季線濾網） |
| `grade_heat.py` | 族群熱度前 20% 回測分級 |
| `grade_turn.py` | 剛轉強 12 組事前設定的超額報酬分級，僅供研究 |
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

2026-12 起族群採新分類。熱度及剛轉強的既有回測採舊分類。若用現行題材回推過去，會帶入當時未知的資訊，不能據此認定新分類有效。

桌電收進第一批小修時，在 `dev` 的 repo 根目錄執行下列 PowerShell 指令。將路徑換成桌電 `master` 工作樹的 `data`。

```powershell
$env:TW_DATA_DIR = 'C:\path\to\tw-sector-tracker\data'
python research/chips_backtests/grade_heat.py
```

腳本唯讀開啟 DB，將結果寫到 `research/results/heat_v2_grade.json`。報酬欄以百分比單位儲存（`4.21` 表示 `4.21%`），超額是與全部族群相比的百分點差。輸出後提交此 JSON，讓熱度頁在產頁時讀取。

## ④ 剛轉強分級（桌電）

在桌電 `dev` 根目錄執行，將下方路徑換成 `master` 工作樹的 `data`。需要行情 DB、`stock_universe.csv`、`corporate_events.csv`，交易日曆須涵蓋 2026-11-24。

```powershell
$env:TW_DATA_DIR = 'C:\path\to\tw-sector-tracker\data'
python research/chips_backtests/grade_turn.py
```

唯讀載入，Markdown 摘要印到終端機。成功後檢查 `research/results/turn_strong_grade.json` 的行情起訖、可評估期間、產生日期與排除日數。只有桌電正式結果才提交。筆電截至 2026-10-22，缺事件表，僅跑測試。

- 主設定為名次進步至少 10 名、上漲家數至少 60%、流動性門檻 1 億元、成交值增幅至少 30%。只讀完整期間去重後的 10 日 `primary.grade` 作為主分級。其餘組合及 5、20 日只供對照，不挑最佳組合，不發布網站標記。
- 沿用熱度 v2 訊號日範圍。自 2025-01-02 起算，須有 25 個交易日暖機，尾端統一留 20 個交易日。觸發用還原行情，報酬用原始收盤價，從隔日起將每日族群等權報酬連乘，再扣除同日同期間全族群平均。JSON 保留 `verdict.grade()` 的小數單位（`0.01` 代表 1 個百分點），無法計算的值為 `null`。
- `combinations` 的每組都有完整期間及排除 2026-11-24 前後各 20 個交易日（含當日）兩版，各列去重與不去重。只排除訊號日，保留原交易日曆和報酬窗。先選版本再依族群去重，保留 t 後跳過 t+1 至 t+10，t+11 可再計。最後才按各期剔除缺值，因此觸發數可能大於有效 n。
