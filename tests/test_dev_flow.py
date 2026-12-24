"""scripts/dev_flow.py：只測不碰 git 的部分（訊息組裝、檢查、等鎖），git 呼叫全部換成假的。"""
import importlib.util
from pathlib import Path

import pytest

_spec = importlib.util.spec_from_file_location("dev_flow", Path(__file__).resolve().parents[1] / "scripts" / "dev_flow.py")
df = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(df)


def test_commit_message_puts_trailers_after_blank_line():
    m = df.commit_message("feat: x", ["Co-Authored-By: A <a@x>", "Claude-Session: s"])
    assert m == "feat: x\n\nCo-Authored-By: A <a@x>\nClaude-Session: s\n"
    assert df.commit_message("fix: y", []) == "fix: y\n"
    with pytest.raises(df.FlowError):
        df.commit_message("  ", [])


def test_handoff_refuses_outside_dev_and_without_files(monkeypatch):
    monkeypatch.setattr(df, "git", lambda repo, *a, check=True: "master" if a[:1] == ("branch",) else "")
    with pytest.raises(df.FlowError, match="dev"):
        df.handoff("feat: x", ["a.py"], [])
    monkeypatch.setattr(df, "git", lambda repo, *a, check=True: "dev" if a[:1] == ("branch",) else "")
    with pytest.raises(df.FlowError, match="git add"):
        df.handoff("feat: x", [], [])


def test_sync_debug_stops_when_debug_dirty(monkeypatch):
    calls = []

    def fake(repo, *a, check=True):
        calls.append(a)
        return " M bug-reports.md" if a[:1] == ("status",) else ""
    monkeypatch.setattr(df, "git", fake)
    with pytest.raises(df.FlowError, match="未 commit"):
        df._sync_debug()
    assert ("merge", "--ff-only", "dev") not in calls


def test_publish_aborts_merge_conflict_and_never_pushes(monkeypatch, tmp_path):
    monkeypatch.setattr(df, "MASTER", tmp_path)
    calls = []

    def fake(repo, *a, check=True):
        calls.append(a)
        if a[:1] == ("branch",):
            return "dev"
        if a == ("merge", "--no-edit", "dev"):
            raise df.FlowError("conflict")
        if a[:2] == ("diff", "--name-only") and "--diff-filter=U" in a:
            return "main.py"
        return ""
    monkeypatch.setattr(df, "git", fake)
    with pytest.raises(df.FlowError, match="衝突"):
        df.publish()
    assert ("merge", "--abort") in calls and ("push", "-q") not in calls


def test_wait_lock_free_times_out(tmp_path):
    lock = tmp_path / "scheduler.lock"
    lock.write_text("x")
    slept = []
    with pytest.raises(df.FlowError):
        df.wait_lock_free(lock, max_wait=20, sleep=slept.append)
    assert slept == [df.LOCK_POLL, df.LOCK_POLL]
    lock.unlink()
    df.wait_lock_free(lock, sleep=slept.append)       # 沒鎖直接過


def test_handoff_refuses_when_other_files_already_staged(monkeypatch):
    """Debugger 🟡1：dev 原本 staged 的別的檔不能被一起 commit。"""
    calls = []

    def fake(repo, *a, check=True):
        calls.append(a)
        if a[:1] == ("branch",):
            return "dev"
        if a[:2] == ("diff", "--cached"):
            return "b.txt"
        return ""
    monkeypatch.setattr(df, "git", fake)
    with pytest.raises(df.FlowError, match="b.txt"):
        df.handoff("feat: x", ["a.py"], [])
    assert not any(c[:1] == ("add",) for c in calls)


def test_publish_non_conflict_merge_failure_is_not_called_conflict(monkeypatch, tmp_path):
    """Debugger 🟡4：master 有未 commit 改動擋住 merge，不是衝突，不 abort。"""
    monkeypatch.setattr(df, "MASTER", tmp_path)
    calls = []

    def fake(repo, *a, check=True):
        calls.append(a)
        if a[:1] == ("branch",):
            return "dev"
        if a == ("merge", "--no-edit", "dev"):
            raise df.FlowError("would be overwritten by merge")
        return ""
    monkeypatch.setattr(df, "git", fake)
    with pytest.raises(df.FlowError, match="不是衝突"):
        df.publish()
    assert ("merge", "--abort") not in calls and ("push", "-q") not in calls


def test_receive_conflict_left_in_place_with_message(monkeypatch):
    """Debugger 🟡3：receive 衝突要講清楚，不默默留 UU。"""
    def fake(repo, *a, check=True):
        if a[:1] == ("branch",):
            return "dev"
        if a == ("merge", "--no-edit", "debug"):
            raise df.FlowError("conflict")
        if "--diff-filter=U" in a:
            return "bug-reports.md"
        return ""
    monkeypatch.setattr(df, "git", fake)
    with pytest.raises(df.FlowError, match="bug-reports.md"):
        df.receive()


def test_rebuild_fails_when_scheduler_never_starts(monkeypatch, tmp_path):
    """Debugger 🟡2：排程沒起來不能印「重跑完」。"""
    monkeypatch.setattr(df, "MASTER", tmp_path)
    monkeypatch.setattr(df, "LOCK_START_WAIT", 0)
    monkeypatch.setattr(df, "git", lambda repo, *a, check=True: "dev" if a[:1] == ("branch",) else "")
    monkeypatch.setattr(df, "run", lambda *a, **k: "")
    with pytest.raises(df.FlowError, match="沒出現"):
        df.publish(rebuild=True)


def test_run_returns_stdout_only_so_git_warnings_are_not_data(monkeypatch):
    """Debugger 12/22 🟡：stderr 的 CRLF warning 被當成衝突檔／staged 檔。"""
    import subprocess

    class P:
        returncode, stdout, stderr = 0, "", "warning: LF will be replaced by CRLF in a.txt"
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: P())
    assert df.run(["git", "diff"]) == ""
    P.returncode = 1
    with pytest.raises(df.FlowError, match="CRLF"):
        df.run(["git", "merge"])


def test_worktree_lookup_works_without_z_flag(monkeypatch, tmp_path):
    """git 2.35（桌電）沒有 `worktree list -z`：不准用，換行格式也要找得到（2026-12-24）。"""
    seen = []
    listing = (f"worktree {tmp_path / 'm'}\nHEAD abc\nbranch refs/heads/master\n\n"
               f"worktree {tmp_path / 'd'}\nHEAD def\nbranch refs/heads/debug\n\n")
    (tmp_path / "d").mkdir()
    monkeypatch.setattr(df, "raw_git", lambda *a: seen.append(a) or listing)
    monkeypatch.setattr(df, "git", lambda repo, *a, check=True: "debug")
    assert df.worktree("debug") == tmp_path / "d"
    assert all("-z" not in a for a in seen)


def test_session_start_hook_output_is_utf8_without_env(tmp_path):
    """SessionStart hook 指令本身要讓輸出是 UTF-8（桌電 cp950 收到亂碼，2026-12-24）。
    dev_flow 自己跟系統編碼（PowerShell 管線才不亂碼），所以 UTF-8 由 hook 的 PYTHONIOENCODING 負責（2026-12-25 Cody 選 A）。"""
    import json
    import os
    import shutil
    import subprocess
    root = Path(__file__).resolve().parents[1]
    sh = shutil.which("sh")
    if sh is None:
        pytest.skip("沒有 sh")
    hook, = json.loads((root / ".claude/settings.json").read_text(encoding="utf-8"))["hooks"]["SessionStart"][0]["hooks"]
    cmd = hook["command"].replace("dev_flow.py status", "dev_flow.py status --offline")
    assert cmd != hook["command"]
    (tmp_path / "scripts").mkdir()
    shutil.copy(root / "scripts" / "dev_flow.py", tmp_path / "scripts")
    env = {k: v for k, v in os.environ.items() if k not in ("PYTHONIOENCODING", "PYTHONUTF8")}
    env["CLAUDE_PROJECT_DIR"] = str(tmp_path)
    p = subprocess.run([sh, "-c", cmd], cwd=tmp_path, capture_output=True, env=env, timeout=60)
    text = (p.stdout + p.stderr).decode("utf-8")  # cp950 輸出會在這裡 UnicodeDecodeError
    assert any("一" <= ch <= "鿿" for ch in text), text
