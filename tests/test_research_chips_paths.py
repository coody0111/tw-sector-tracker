"""research/chips_backtests 的腳本要能在筆電跑：不寫死使用者路徑，DB 只從 DATA 讀。

2026-12-15 Debugger 🔴：bt_branch_b1b2.py 從 WORK（原始資料夾）讀 screener.db，桌電剛好有複本跑得過，筆電一定壞。
"""
import re
from pathlib import Path

DIR = Path(__file__).resolve().parents[1] / "research" / "chips_backtests"
SCRIPTS = sorted(p for p in DIR.glob("*.py") if p.name != "_paths.py")


def test_scripts_exist():
    assert len(SCRIPTS) >= 8


def test_no_hardcoded_user_paths():
    for p in SCRIPTS:
        text = p.read_text(encoding="utf-8")
        assert not re.search(r"[A-Za-z]:[/\\]|/Users/|scratchpad", text.split('"""', 2)[-1]), p.name


def test_db_only_read_from_data_dir():
    """screener.db 只能接在 DATA（或 M＝str(DATA)＋"/"）後面，不能從 WORK／S。"""
    for p in SCRIPTS:
        for line in p.read_text(encoding="utf-8").splitlines():
            if "screener.db" in line:
                assert re.search(r'(DATA\s*/\s*"screener\.db"|\bM\s*\+\s*"screener\.db")', line), f"{p.name}: {line.strip()}"
