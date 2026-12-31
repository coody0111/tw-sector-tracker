import json
from pathlib import Path
import subprocess
import sys

import pytest

from scripts import backtest_review as br

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="筆電 Mac 的 Orca 與 POSIX 鎖")


@pytest.fixture
def project(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(br, "ROOT", tmp_path)
    log = tmp_path / "docs/design/worklog/test.md"
    log.parent.mkdir(parents=True)
    log.write_text("規格", encoding="utf-8")
    paths = {v[2]: tmp_path / v[2] for v in br.ROLES.values()}
    paths["laptop"] = tmp_path
    agents = [dict(title=title+"｜工作", agent=provider, worktreeId=f"id::{paths[branch]}",
                   hostId="local", kind="chat", orcaSessionId=key)
              for key, (title, provider, branch) in br.ROLES.items()]
    sent = []
    branch = ["laptop"]

    def git(*args):
        return {"branch": branch[0], "worktree": "\n\n".join(
            f"worktree {path}\nbranch refs/heads/{b}" for b, path in paths.items()),
            "rev-parse": ".git" if args[-1] == "--git-common-dir" else "a"*40}[args[0]]

    def orca(action, *args):
        if action == "list":
            return {"agents": agents}
        assert action == "send"
        sent.append(args[0].split(":")[1])
        return {"requestId": str(len(sent))}

    monkeypatch.setattr(br, "git", git)
    monkeypatch.setattr(br, "orca", orca)

    def call(*args):
        monkeypatch.setattr(sys, "argv", ["backtest_review.py", *map(str, args)])
        br.main()

    def run(code="open('result.csv','w').write('fresh')"):
        call("run", log, "result.csv", "--", sys.executable, "-c", code)
        return next(Path(".git/backtest-review").iterdir()).name

    def report(batch, role, result):
        branch[0] = br.ROLES[role][2]
        call("report", batch, role, result, "對照 10 筆，差 0，反例已攔下")

    return run, call, report, sent, agents


def test_parallel_then_review_and_pm(project):
    run, call, report, sent, _ = project
    batch = run()
    assert sent == ["pm", "debug", "verify"]
    with pytest.raises(ValueError):
        report(batch, "review", "pass")
    report(batch, "verify", "pass")
    assert "review" not in sent
    report(batch, "debug", "pass")
    assert sent[-1] == "review"
    report(batch, "review", "pass")
    call("resume", batch)
    assert sent == ["pm", "debug", "verify", "review", "pm"]
    with pytest.raises(ValueError):
        report(batch, "verify", "pass")


def test_failure_and_blocked(project):
    run, call, report, sent, _ = project
    batch = run()
    report(batch, "debug", "blocked")
    assert sent[-1] == "pm"
    report(batch, "debug", "fail")
    report(batch, "verify", "pass")
    call("resume", batch)
    assert sent[-2:] == ["dev", "pm"] and "review" not in sent


def test_no_output_error_and_ambiguous_role(project):
    run, _, _, sent, agents = project
    with pytest.raises(subprocess.CalledProcessError):
        run("raise SystemExit(3)")
    for _ in range(2):
        with pytest.raises(ValueError):
            run("pass")
        Path("result.csv").write_text("old", encoding="utf-8")
    agents.append(agents[0])
    with pytest.raises(ValueError):
        run()
    assert not sent and Path("result.csv").read_text(encoding="utf-8") == "old"


def test_changed_output_and_wrong_branch(project):
    run, call, report, sent, _ = project
    batch = run()
    with pytest.raises(ValueError):
        call("report", batch, "debug", "pass", "wrong branch")
    Path("result.csv").write_text("changed", encoding="utf-8")
    with pytest.raises(ValueError):
        report(batch, "debug", "pass")
    assert len(sent) == 3


def test_lost_receipt_never_resends(project, monkeypatch):
    run, call, _, sent, _ = project
    original = br.orca

    def lose(action, *args):
        reply = original(action, *args)
        if action == "send" and sent[-1] == "debug":
            raise subprocess.TimeoutExpired("orca", 20)
        return reply

    monkeypatch.setattr(br, "orca", lose)
    with pytest.raises(ValueError):
        run()
    folder = next(Path(".git/backtest-review").iterdir())
    with pytest.raises(ValueError):
        call("resume", folder.name)
    assert sent == ["pm", "debug", "verify"]
    assert json.loads((folder / "state.json").read_text(encoding="utf-8"))["sent"]["debug"] is None


def test_unblocked_and_review_rejection(project):
    run, call, report, sent, _ = project
    batch = run()
    report(batch, "debug", "blocked")
    report(batch, "verify", "blocked")
    assert sent[-2:] == ["pm", "pm"]
    report(batch, "debug", "pass")
    report(batch, "verify", "pass")
    with pytest.raises(ValueError):
        call("report", batch, "review", "pass", "證據與反例")
    report(batch, "review", "fail")
    assert sent[-3:] == ["review", "dev", "pm"]
    with pytest.raises(ValueError):
        report(batch, "review", "pass")
