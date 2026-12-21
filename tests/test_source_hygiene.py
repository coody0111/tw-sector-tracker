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


_READ_NO_ENCODING = re.compile(r"\.read_text\(\s*\)")


def test_read_text_always_names_encoding():
    """read_text() 不給 encoding：Mac 預設 UTF-8 過、桌電 Windows 用 cp950 讀中文就炸（2026-12-20 合筆電，
    test_wall_backtests 8 個失敗；12-18 合筆電也踩過同一個）。一律寫 encoding="utf-8"。"""
    bad = []
    for p in ROOT.rglob("*.py"):
        if SKIP & set(p.relative_to(ROOT).parts):
            continue
        for n, line in enumerate(p.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
            if _READ_NO_ENCODING.search(line):
                bad.append(f"{p.relative_to(ROOT)}:{n}")
    assert not bad, bad
