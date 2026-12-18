"""只在 CLI 執行時解析路徑，不在匯入時開檔或建立目錄。"""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RESEARCH = ROOT / "research"
WORK = RESEARCH / "output" / "wall_backtests"
TAIEX = RESEARCH / "output" / "chips_backtests" / "taiex_full.pkl"


def data_dir(formal):
    configured = os.environ.get("TW_DATA_DIR")
    if formal and not configured:
        raise ValueError("桌電正式模式需明確指定 TW_DATA_DIR")
    return Path(configured or ROOT / "data").resolve()
