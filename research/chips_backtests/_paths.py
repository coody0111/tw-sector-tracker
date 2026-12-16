"""籌碼回測腳本共用路徑。桌電、筆電都能跑，不寫死使用者路徑。

- ROOT：repo 根目錄（這個檔往上兩層）。
- DATA：DB 與 stock_universe.csv、corporate_events.csv 所在資料夾。預設 ROOT/data；
  桌電在 dev 資料夾跑時沒有 data/，設環境變數 TW_DATA_DIR 指到 master 的 data（只讀）。
- WORK：抓下來的分點原始檔、中間結果。預設 ROOT/research/output/chips_backtests（gitignore，不進 git）。
"""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = Path(os.environ.get("TW_DATA_DIR", ROOT / "data"))
WORK = Path(os.environ.get("TW_RESEARCH_WORK", ROOT / "research" / "output" / "chips_backtests"))
WORK.mkdir(parents=True, exist_ok=True)
