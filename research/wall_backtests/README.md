# 圖牆回測

依 [12 月 18 日事前登記，含 12 月 19 日釐清](../../docs/superpowers/specs/2026-12-18-wall-backtest.md)。
逆風大 N0 共 11 組，Kell K0 共 8 組，各自計算。這些腳本不呼叫網站、排程或通知。

## 筆電試跑

在 repo 根目錄使用專案 Python。預設讀 `data/`，有設定 `TW_DATA_DIR` 時使用該資料夾。

```sh
.venv/bin/python -B research/wall_backtests/bt_wall.py --smoke
.venv/bin/python -B -m pytest -q tests/test_wall_backtests.py
```

預設也是 `--smoke`。輸出到已忽略的 `research/output/wall_backtests/`，兩份 Markdown 與兩份 CSV 都標「筆電試跑，非結論」。
筆電行情 2025-01-02 至 2026-10-22，缺事件表時只用庫內價，不宣稱已還原。沒有加權歷史便把季線分組列「未知」。
2025-08-01 只有兩檔行情，跨此日的暖機與比較池會受影響。查看 `pool_n` 及 `excess_n`，不要將缺樣本當成零。

## 桌電正式執行

在桌電開發工作樹根目錄，先確認事前登記與下列日線限制。PowerShell 範例中的路徑請換成實際 master 資料夾。

```powershell
$env:TW_DATA_DIR = 'C:\path\to\tw-sector-tracker\data'
python -B research/wall_backtests/bt_wall.py --formal
```

- 資料夾內需有 `screener.db`（只以 `read_only=True` 連線，失敗就中止）、`stock_universe.csv`、`corporate_events.csv`。正式資料需涵蓋 2020-07-01，請保留之前的暖機行情。
- 加權歷史預設取同一台桌電 B2 的 `research/output/chips_backtests/taiex_full.pkl`。只用可信任的本機快取。也可加 `--taiex C:\path\to\taiex.csv` 指定含 `date,close` 的檔案。季線採 `recommend.regime`，收盤等於均線算季線下。季線方向只分組，不篩選。
- 正式輸出為 `research/wall_nifeng.md`、`research/wall_nifeng.csv`、`research/wall_kell.md`、`research/wall_kell.csv`。重跑覆寫同名報表。先核對內容再由桌電處理報告提交。
- 初次核對請對照逐筆表與來源日線，特別留意事件基準、鎖住無法成交、同日先後不明、低樣本比較池和未平倉。兩套進場口徑不同，報告不得合併排名。敏感度只檢視是否一致，不重新挑主設定。

## 讀報表

`kind=summary` 每組一列，`subgroup` 在成交去重後依不同維度分組，`trade` 為每次實際模擬進場。匯入時把 `stock_id` 當成文字。CSV 比例均以小數儲存。參數定義與固定測試在 `rules_nifeng.py`、`rules_kell.py`、`engine.py` 和 `tests/test_wall_backtests.py`。

| 欄位 | 口徑 |
|---|---|
| `signals`、`entries`、`n`、`still_open` | 原始訊號日、實際進場、已出場、資料尾端未平倉。未平倉的損益留空 |
| `excess20`、`pool_n`、`excess_n` | 實際進場至第 20 個市場日收盤的報酬，減同進場日全池開盤至同一收盤的均值。分別列該日池大小和可評分筆數。進場日是第 1 日，提前平倉仍可做固定窗評分 |
| `excess_label`、`trade_label` | 主指標與交易淨報酬各自傳入 `research.verdict.grade`，日期採訊號日。只有正式主設定可寫結論 |
| `r`、`hit3r` | 價差除以實際入場價減初始停損。風險非正時留空。3R 只記是否碰過，若同棒觸價與停損無法排序則留空 |
| `locked_buys`、`expired`、`delay_days` | 鎖漲停買不到的訊號數、到期未觸發或沒有可交易報價的訊號數、單筆延遲日數 |
| `setup`、`all_setups` | 同日同股只建立一筆候選。依楔形突破、首次回抽、底部突破的順序歸類，另保留當日同時符合的所有原因 |
| `exit_reason` | `stop` 觸價、`three` 三原則、`ema` 均線、`time` 第 60 日、`open` 尚未出場 |

## 可重查的時點與限制

1. 單股依市場日期對齊。前 20 日成交值以原始收盤和原始張數乘 1,000 計算。歷史窗口排除當天，當日均線計至當天。還原 OHLC 使用 `recommend.data.event_factors` 和 `adj_multiplier`，未來欄只供評分。B2 全池採進場前一日檢查流動性、120 日高與 60 日回看資料是否足夠。族群第一先排全族群，同分並列，當前股票名單與分類有倖存者偏差。
2. N-E2E3 依 `1f0f36cd` 只拿掉寬度和越頂，保留量與漲幅。N-E1E3 只移除前 120 日新高。N0 漲幅以昨收為基準。訊號日量不進前 20 日均量，真零保留。逆風大進場日即可觸發訊號低點停損。
3. Kell 首次事件先判斷再套流動性，回抽為單側容差。候選從隔日起生效，同日多筆觸發取較早的候選，進場後取消其他候選，平倉當天收盤後才接受新訊號。第二日起停損只上移，第三日起另判收盤 EMA。第 60 日仍持有按該日收盤，跌停鎖住延至能成交的開盤。
4. 日線無法還原同日盤中觸及樞紐與停損的順序。試算按觸停計，另設 `ambiguous`。20 日比較以實際進場價起算，基準用同日市場開盤。規劃方核對這些口徑後才以桌電結果定稿。詳見[技術分析](../../docs/superpowers/specs/2026-12-18-wall-rules-codex-analysis.md)。
