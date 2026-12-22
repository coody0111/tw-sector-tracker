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
