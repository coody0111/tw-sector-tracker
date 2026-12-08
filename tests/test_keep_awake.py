"""keep_awake：執行中不讓 Windows 因閒置睡眠（2026-12-08：排程叫醒電腦後幾分鐘又睡回去，回測卡 8 小時）。"""
import ast
from pathlib import Path

import keep_awake
from keep_awake import ES_CONTINUOUS, ES_SYSTEM_REQUIRED

ROOT = Path(__file__).resolve().parent.parent


def test_holds_system_awake_inside_and_releases_after():
    calls = []
    with keep_awake.keep_awake(setter=lambda flags: calls.append(flags) or 1):
        assert calls == [ES_CONTINUOUS | ES_SYSTEM_REQUIRED]
    assert calls == [ES_CONTINUOUS | ES_SYSTEM_REQUIRED, ES_CONTINUOUS]


def test_releases_even_when_body_raises():
    calls = []
    try:
        with keep_awake.keep_awake(setter=lambda flags: calls.append(flags) or 1):
            raise RuntimeError("boom")
    except RuntimeError:
        pass
    assert calls[-1] == ES_CONTINUOUS


def test_no_setter_available_is_noop(monkeypatch):
    monkeypatch.setattr(keep_awake, "_default_setter", lambda: None)
    with keep_awake.keep_awake():
        pass


def test_setter_failure_does_not_break_the_run():
    def bad(flags):
        raise OSError("no api")
    with keep_awake.keep_awake(setter=bad):
        ran = True
    assert ran


def _main_guard_uses_keep_awake(rel: str) -> bool:
    tree = ast.parse((ROOT / rel).read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, ast.If) and "__main__" in ast.unparse(node.test):
            return "keep_awake(" in ast.unparse(node)
    return False


def test_scheduler_and_long_scripts_stay_awake():
    """排程（盤中／收盤／推薦發布）跟分點回測都要在執行期間擋睡眠。"""
    for rel in ("scripts/run_scheduled.py", "scripts/bt_branch_exit.py"):
        assert _main_guard_uses_keep_awake(rel), rel
