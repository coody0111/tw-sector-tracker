"""程式碼裡不准有看不見的控制字元（2026-12-16：CSS 的 "\\25CF" 被當成八進位跳脫寫成 0x15，頁面圓點變成「CF」）。"""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SKIP = {".git", "__pycache__", "data", "docs", ".venv", "venv", "node_modules", "output", "logs"}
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


def test_write_text_always_names_encoding():
    """write_text() 不給 encoding：Mac 用 UTF-8 寫、桌電 Windows 用 cp950 寫，再用 UTF-8 讀就炸
    （2026-12-24 合筆電，test_heat_page 失敗；read_text 那條只擋讀不擋寫）。純 ASCII 字面值可省略。"""
    import ast
    bad = []
    for p in ROOT.rglob("*.py"):
        if SKIP & set(p.relative_to(ROOT).parts):
            continue
        tree = ast.parse(p.read_text(encoding="utf-8"))
        for n in ast.walk(tree):
            if not (isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == "write_text"):
                continue
            if any(k.arg == "encoding" for k in n.keywords):
                continue
            first = n.args[0] if n.args else None
            if isinstance(first, ast.Constant) and isinstance(first.value, str) and first.value.isascii():
                continue
            bad.append(f"{p.relative_to(ROOT)}:{n.lineno}")
    assert not bad, bad


def test_node_subprocess_text_names_encoding():
    """subprocess 跑 node 又用 text=True 卻不給 encoding：Mac 送 UTF-8、桌電 Windows 送 cp950，
    中文或「−」直接 UnicodeEncodeError（2026-12-26 合筆電 L1／L2，test_pattern_wall 3 個失敗）。"""
    import ast
    bad = []
    for p in ROOT.rglob("*.py"):
        if SKIP & set(p.relative_to(ROOT).parts):
            continue
        tree = ast.parse(p.read_text(encoding="utf-8"))
        for n in ast.walk(tree):
            if not (isinstance(n, ast.Call) and n.args and isinstance(n.args[0], (ast.List, ast.Tuple)) and n.args[0].elts):
                continue
            head = n.args[0].elts[0]
            is_node = (isinstance(head, ast.Constant) and head.value == "node") or (isinstance(head, ast.Name) and head.id == "node")
            kw = {k.arg: k.value for k in n.keywords}
            text = isinstance(kw.get("text"), ast.Constant) and kw["text"].value is True
            if is_node and text and "encoding" not in kw:
                bad.append(f"{p.relative_to(ROOT)}:{n.lineno}")
    assert not bad, bad
