"""程式碼裡不准有看不見的控制字元（2026-12-16：CSS 的 "\\25CF" 被當成八進位跳脫寫成 0x15，頁面圓點變成「CF」）。"""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SKIP = {".git", "__pycache__", "data", "docs", ".venv", "venv", "node_modules", "output"}
_CTRL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def test_no_control_characters_in_python_sources():
    bad = []
    for p in ROOT.rglob("*.py"):
        if SKIP & set(p.relative_to(ROOT).parts):
            continue
        for n, line in enumerate(p.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
            if _CTRL.search(line):
                bad.append(f"{p.relative_to(ROOT)}:{n}")
    assert not bad, bad
