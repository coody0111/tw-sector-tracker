"""測試裡不准有永遠成立的 assert（2026-12-06：行尾註解吃掉 `in handle(...)`，只剩 assert 非空字串，Debugger 🔴）。"""
import ast
from pathlib import Path


def test_no_assert_on_bare_constant():
    bad = []
    for path in Path("tests").glob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Assert) and isinstance(node.test, ast.Constant) and node.test.value:
                bad.append(f"{path.name}:{node.lineno}")
    assert not bad, f"assert 一個常數永遠成立（是不是被註解吃掉了？）：{bad}"
