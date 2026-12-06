"""測試裡不准有永遠成立的 assert（2026-12-06：行尾註解吃掉 `in handle(...)`，只剩 assert 非空字串，Debugger 🔴）。"""
import ast
from pathlib import Path

TESTS = Path(__file__).resolve().parent          # 不靠目前資料夾：在 tests/ 裡面跑也掃得到


def test_no_assert_on_bare_constant():
    files = list(TESTS.glob("*.py"))
    assert len(files) > 50, f"只掃到 {len(files)} 個測試檔，路徑不對"
    bad = []
    for path in files:
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Assert) and isinstance(node.test, ast.Constant) and node.test.value:
                bad.append(f"{path.name}:{node.lineno}")
    assert not bad, f"assert 一個常數永遠成立（是不是被註解吃掉了？）：{bad}"
