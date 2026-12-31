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

    def run(code="open('result.csv','w').write('fresh')", scope="full"):
        call("run", "--scope", scope, log, "result.csv", "--", sys.executable, "-c", code)
        return next(Path(".git/backtest-review").iterdir()).name

    def report(batch, role, result, evidence="對照 10 筆，差 0，反例已攔下"):
        branch[0] = br.ROLES[role][2]
        call("report", batch, role, result, evidence)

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


TRIAL = {
    "debug": "交易規則與邊界",
    "verify": "自寫算法逐筆核對訊號、買賣日期、價格、沒買原因",
    "review": "策略假設與資料時序",
}
PROOF = "；比對=12；差異=0；故意放錯=抓到"


def capture_messages(monkeypatch):
    messages = []
    original = br.orca

    def capture(action, *args):
        if action == "send":
            messages.append(args[1])
        return original(action, *args)

    monkeypatch.setattr(br, "orca", capture)
    return messages


@pytest.mark.parametrize("scope", ["full", "n3-trial"])
def test_scope_persists_through_resume_and_all_approvals(project, monkeypatch, scope):
    run, call, report, sent, _ = project
    messages = capture_messages(monkeypatch)
    batch = run(scope=scope)
    path = Path(".git/backtest-review") / batch / "state.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["scope"] == scope
    del data["sent"]["verify"]  # 模擬在尚未嘗試派給 Verifier 時中斷
    path.write_text(json.dumps(data), encoding="utf-8")
    call("resume", batch)
    assert messages[2] == messages[3]
    for role in TRIAL:
        if scope == "n3-trial":
            report(batch, role, "pass", TRIAL[role] + PROOF)
        else:
            report(batch, role, "pass")
    assert sent == ["pm", "debug", "verify", "verify", "review", "pm"]
    assert all(scope in m for m in messages)
    if scope == "n3-trial":
        assert all("筆電試跑，非結論" in m for m in messages)
        assert TRIAL["verify"] in messages[2]
        assert not any(term in m for term in ("勝率", "報酬", "回撤", "分級") for m in messages)
    else:
        assert all(term in messages[2] for term in ("勝率", "報酬", "回撤", "分級"))


def test_trial_evidence_rejected_before_write(project, monkeypatch):
    run, call, report, sent, _ = project
    messages = capture_messages(monkeypatch)
    batch = run(scope="n3-trial")
    report(batch, "debug", "pass", TRIAL["debug"] + PROOF)
    path = Path(".git/backtest-review") / batch / "state.json"
    before = path.read_bytes()
    ok = TRIAL["verify"] + PROOF
    for bad in ["完成", ok.replace("沒買原因", ""), ok.replace("自寫算法", ""),
                ok.replace("12", "0"), ok.replace("差異=0", "差異=1"),
                ok.replace("抓到", "沒抓到"), ok + "；績效", TRIAL["debug"] + PROOF]:
        with pytest.raises(ValueError):
            report(batch, "verify", "pass", bad)
        assert path.read_bytes() == before
    assert "review" not in sent
    report(batch, "verify", "blocked", "缺資料")
    report(batch, "verify", "fail", ok.replace("差異=0", "差異=1"))
    assert sent[-2:] == ["dev", "pm"]
    assert all("n3-trial" in m for m in messages)


def test_scope_required_and_n3_full_rejected_before_execution(project):
    _, call, _, sent, _ = project
    log = Path("docs/design/worklog/2026-12-31-N3-kell-backtest.md")
    log.write_text("合成", encoding="utf-8")
    args = (log, "result.csv", "--", sys.executable, "-c", "open('result.csv','w').close()")
    with pytest.raises(SystemExit):
        call("run", *args)
    with pytest.raises(ValueError):
        call("run", "--scope", "full", *args)
    assert not Path("result.csv").exists() and not sent


@pytest.mark.parametrize("scope", ["n3-trial", "full"])
def test_touch_old_output_never_runs_command(project, scope):
    run, _, _, sent, _ = project
    Path("result.csv").write_text("old", encoding="utf-8")
    with pytest.raises(ValueError):
        run("from pathlib import Path; Path('marker').touch(); Path('result.csv').touch()", scope)
    assert not sent and not Path("marker").exists()


@pytest.mark.parametrize("blank", ["", "  \n", "\ufeff\u3000\t\n"])
def test_blank_output_not_dispatched(project, blank):
    run, _, _, sent, _ = project
    with pytest.raises(ValueError):
        run(f"open('result.csv','w',encoding='utf-8').write({blank!r})", "n3-trial")
    assert not sent


@pytest.mark.parametrize("change", ["missing", "unknown", "bad-proof"])
def test_resume_fails_closed(project, change):
    run, call, _, sent, _ = project
    batch = run(scope="n3-trial")
    path = Path(".git/backtest-review") / batch / "state.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    if change == "missing":
        del data["scope"]
    elif change == "unknown":
        data["scope"] = "other"
    else:
        data["reports"] = {role: {"result": "pass", "evidence": "ok"} for role in ("debug", "verify")}
    del data["sent"]["start"]
    path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(ValueError):
        call("resume", batch)
    assert len(sent) == 3


@pytest.mark.parametrize("scope", ["n3-trial", "full"])
def test_scope_is_passed_to_child(project, scope):
    run, _, _, _, _ = project
    run("import os; open('result.csv','w').write(os.environ['BACKTEST_REVIEW_SCOPE'])", scope)
    assert Path("result.csv").read_text(encoding="utf-8") == scope


N3_NAMES = ["N3 demo.md", "demo (N3).md", "demo_N3.md", "demo.n3.md",
            "驗證（Ｎ３）.md", "測試—N3：試跑.md", "N3-demo.md", "demo-N3.md"]


@pytest.mark.parametrize("name", N3_NAMES)
def test_n3_full_rejected_at_start_and_resume(project, name):
    _, call, report, sent, _ = project
    log = Path("docs/design/worklog") / name
    log.write_text("合成", encoding="utf-8")
    args = (log, "result.csv", "--", sys.executable, "-c", "open('result.csv','w').write('fixture')")
    with pytest.raises(ValueError, match="n3-trial"):
        call("run", "--scope", "full", *args)
    assert not Path("result.csv").exists() and not sent

    call("run", "--scope", "n3-trial", *args)
    folder = next(Path(".git/backtest-review").iterdir())
    path = folder / "state.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    data["scope"] = "full"  # 模擬修正前誤放的批次仍有待送通知
    del data["sent"]["verify"]
    path.write_text(json.dumps(data), encoding="utf-8")
    before = path.read_bytes()
    with pytest.raises(ValueError, match="n3-trial"):
        call("resume", folder.name)
    with pytest.raises(ValueError, match="n3-trial"):
        report(folder.name, "debug", "pass")
    assert path.read_bytes() == before and sent == ["pm", "debug", "verify"]


@pytest.mark.parametrize("name", ["N30 demo.md", "demo (N31).md", "XN3.md", "N3A.md", "Ｎ３０.md"])
def test_other_identifiers_allow_full(project, name):
    _, call, _, sent, _ = project
    log = Path("docs/design/worklog") / name
    log.write_text("合成", encoding="utf-8")
    call("run", "--scope", "full", log, "result.csv", "--", sys.executable,
         "-c", "open('result.csv','w').write('fixture')")
    assert sent == ["pm", "debug", "verify"]
