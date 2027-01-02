"""J1 用真的 Git worktree、本機 bare remote、假的 codex；不使用執行者的 Git 或遠端設定。"""
import ast
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time

import pytest

ROOT = Path(__file__).resolve().parents[1]
DEBUG = "00000000-0000-4000-8000-000000000011"
DEV = "00000000-0000-4000-8000-000000000022"
FILE = "研究 甲.py"
TASK = "debug-tasks.md"
REPORT = "bug-reports.md"


def run(repo, *cmd, ok=True):
    p = subprocess.run(cmd, cwd=repo, capture_output=True, text=True, encoding="utf-8",
                       errors="replace", timeout=25)
    if ok:
        assert not p.returncode, (cmd, p.stdout, p.stderr)
    else:
        assert p.returncode, (cmd, p.stdout)
    return (p.stdout + p.stderr).strip()


def git(repo, *args):
    return run(repo, "git", *args)


def flow(repo, *args, ok=True):
    return run(repo, sys.executable, "-B", "scripts/dev_flow.py", *args, ok=ok)


def append(repo, name, text):
    with (repo / name).open("a", encoding="utf-8") as f:
        f.write(text)


def commit(repo, name):
    git(repo, "add", "--", name)
    git(repo, "commit", "-qm", "test " + name)
    return git(repo, "rev-parse", "HEAD")


@pytest.fixture
def pair(tmp_path, monkeypatch):
    monkeypatch.delenv("CLAUDE_PROJECT_DIR", raising=False)
    for k in list(os.environ):
        if k.startswith(("GIT_", "CODEX_", "TRACKER_")):
            monkeypatch.delenv(k)
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
    monkeypatch.setenv("GIT_ALLOW_PROTOCOL", "file")
    monkeypatch.setenv("PYTHONUTF8", "1")
    monkeypatch.setenv("HOME", str(tmp_path))
    a, b, remote = [tmp_path / n for n in ("開發 一", "獨立 驗證", "origin.git")]
    git(tmp_path, "init", "-q", "--bare", str(remote))
    git(tmp_path, "init", "-q", "-b", "laptop", str(a))
    git(a, "config", "user.name", "Test")
    git(a, "config", "user.email", "test@example.invalid")
    git(a, "config", "core.autocrlf", "false")
    git(a, "remote", "add", "origin", str(remote))
    (a / "scripts").mkdir()
    shutil.copy(ROOT / "scripts/dev_flow.py", a / "scripts")
    (a / "research").mkdir()
    append(a, "research/due.csv", "topic,due,action,report,done\n到期甲,2000-01-01,x,,\n已做乙,2000-01-02,x,,yes\n")
    for name in (FILE, TASK, REPORT):
        append(a, name, "# 原文\n")
    git(a, "add", "scripts", "research", FILE, TASK, REPORT)
    git(a, "commit", "-qm", "base")
    git(a, "branch", "master")
    git(a, "push", "-q", "origin", "master", "laptop")
    git(a, "worktree", "add", "-q", "-b", "laptop-debug", str(b))
    log = tmp_path / "queue.log"
    monkeypatch.setenv("TEST_QUEUE_LOG", str(log))
    fake = tmp_path / "fake.py"
    fake.write_text(
        "import os,sys,json\n"
        "assert sys.argv[1]=='queue'\n"
        "with open(os.environ['TEST_QUEUE_LOG'],'a',encoding='utf-8') as f: print(json.dumps(sys.argv[1:]),file=f)\n"
        "if os.getenv('QUEUE_FAIL'):sys.exit(1)\n"
        "print('Warning: message was queued, but could not resume thread',file=sys.stderr)\n"
        "print('Queued message 00000000-0000-4000-8000-000000000033 for thread '+sys.argv[sys.argv.index('--thread')+1]+'.')\n",
        encoding="utf-8")
    launcher = tmp_path / ("codex.cmd" if os.name == "nt" else "codex")
    launcher.write_text((f'@"{sys.executable}" "{fake}" %*\n' if os.name == "nt" else
                         f'#!/bin/sh\nexec "{sys.executable}" "{fake}" "$@"\n'), encoding="utf-8")
    launcher.chmod(0o755)
    monkeypatch.setenv("PATH", str(tmp_path) + os.pathsep + os.environ["PATH"])
    assert Path(shutil.which("codex")).samefile(launcher)
    return a, b, remote, log


def config(a):
    git(a, "config", "tracker.debuggerThread", DEBUG)
    git(a, "config", "tracker.developerThread", DEV)


def draft(a, label="測試"):
    append(a, FILE, "pass\n")
    append(a, TASK, f"\n## [2026-12-24] 筆電：{label}\n\n### 實際產出\n完成測試\n")


ARGS = ("handoff", "-m", "測試交接", FILE, TASK)


def report(b, covered, verdict="通過", notes=""):
    append(b, REPORT, f"\n## [2026-12-24] 驗證\n涵蓋交接 commit：{covered}\n最終結論：{verdict}\n{notes}\n")
    commit(b, REPORT)


def test_laptop_roundtrip_and_latest_review(pair):
    a, b, remote, log = pair
    config(a)
    old = git(remote, "rev-parse", "laptop")
    flow(a, "start", "J1", FILE)
    draft(a)
    result = flow(a, *ARGS)
    first = git(a, "rev-parse", "HEAD")
    assert git(b, "rev-parse", "HEAD") == first
    assert first[:9] in result and "000000000033" in result
    queued, = log.read_text(encoding="utf-8").splitlines()
    assert all(k in queued for k in (first, DEBUG, DEV))
    assert "報告" in flow(a, "ship", ok=False)
    report(b, first[:9], "需要修改", "🔴 缺值")
    assert "缺值" in flow(a, "receive")
    assert "需要修改" in flow(a, "ship", ok=False)
    assert "缺值" in flow(a, "status")
    draft(a, "修正")
    flow(a, *ARGS)
    second = git(a, "rev-parse", "HEAD")
    report(b, second)
    flow(a, "receive")
    assert first[:9] in flow(a, "ship", ok=False)
    pending = flow(a, "status", "--offline")
    assert first[:9] in pending and "缺值" in pending and "待修" in pending.splitlines()[-1]
    report(b, first + "、" + second, notes="🟡 待核對")
    assert "待核對" in flow(a, "receive")
    assert "缺值" not in flow(a, "status")
    append(a, "未提交", "x")
    assert "未 commit" in flow(a, "ship", ok=False)
    assert git(remote, "rev-parse", "laptop") == old
    (a / "未提交").unlink()
    assert "待核對" in flow(a, "ship")
    assert git(remote, "rev-parse", "laptop") == git(a, "rev-parse", "HEAD")
    flow(a, "ship")
    assert len(log.read_text(encoding="utf-8").splitlines()) == 2


def test_status_read_only_offline_and_wrong_branch(pair):
    a, b, _, log = pair
    git(a, "remote", "set-url", "origin", str(a.parent / "missing"))
    append(a, FILE, "# test\n")
    def state():
        return {p: (p.stat().st_mtime_ns, p.read_bytes()) for p in a.rglob("*") if p.is_file()}
    before = state()
    start = time.monotonic()
    result = flow(a, "status")
    assert time.monotonic() - start < 10
    assert all(k in result for k in ("laptop", "未 commit", "到期甲", "下一步", "遠端"))
    assert "已做乙" not in result and "下一步" in result.splitlines()[-1]
    assert state() == before
    assert "laptop-debug" in flow(b, "status")
    for args in (ARGS, ("start", "x", FILE), ("ship",), ("receive",), ("publish",)):
        flow(b, *args, ok=False)
    assert not log.exists()


def test_handoff_preflight_missing_note_recipient_and_extra_staged(pair):
    a, b, _, log = pair
    base = git(a, "rev-parse", "HEAD")
    draft(a)
    assert "tracker" in flow(a, *ARGS, ok=False)
    config(a)
    assert "debug-tasks.md" in flow(a, *ARGS[:-1], ok=False)
    for path in (".", "../", "scripts", ":(all)", "*"):
        flow(a, *ARGS, path, ok=False)
    flow(a, *ARGS, "--debugger-thread", DEV, ok=False)
    append(a, "多的檔", "x")
    git(a, "add", "多的檔")
    assert "多的檔" in flow(a, *ARGS, ok=False)
    assert git(a, "rev-parse", "HEAD") == base == git(b, "rev-parse", "HEAD")
    assert not log.exists()


def test_handoff_resume_after_sync_failure(pair):
    a, b, _, log = pair
    config(a)
    draft(a)
    append(b, "卡住", "x")
    flow(a, *ARGS, ok=False)
    (b / "卡住").unlink()
    flow(a, *ARGS)
    flow(a, *ARGS)
    assert git(a, "rev-list", "--count", "origin/laptop..HEAD") == "1"
    assert len(log.read_text(encoding="utf-8").splitlines()) == 1


def test_uncertain_queue_must_not_send_twice(pair, monkeypatch):
    a, _, _, log = pair
    config(a)
    draft(a)
    monkeypatch.setenv("QUEUE_FAIL", "1")
    flow(a, *ARGS, ok=False)
    assert "確認" in flow(a, *ARGS, ok=False)
    assert len(log.read_text(encoding="utf-8").splitlines()) == 1


def test_desktop_start_and_notify_without_queue(pair):
    a, b, _, log = pair
    git(a, "switch", "-qc", "dev")
    git(b, "branch", "-m", "debug")
    master = a.parent / "排程 站"
    git(a, "worktree", "add", "-q", str(master), "master")
    append(master, "桌機", "abc")
    commit(master, "桌機")
    append(a, "筆電", "p")
    commit(a, "筆電")
    git(a, "push", "-q", "origin", "HEAD:laptop")
    git(a, "switch", "-qc", "dev2", "master")
    git(a, "branch", "-m", "dev", "開發備份")
    git(a, "branch", "-m", "dev")
    assert "先審" in flow(a, "start", "測試", FILE)
    assert (a / "桌機").exists() and not (a / "筆電").exists()
    append(a, TASK, "\n## [2026-12-24] 新交易\n實際產出：abc\n")
    append(a, FILE, "pass\n")
    assert "SendMessage" in flow(a, *ARGS)
    assert not log.exists()
    report(b, git(a, "rev-parse", "HEAD"))
    assert "通過" in flow(a, "receive")
    flow(a, "ship", ok=False)


def test_session_start_hook_and_codex_instructions(pair):
    a, _, _, _ = pair
    settings = json.loads((ROOT / ".claude/settings.json").read_text(encoding="utf-8"))
    hook, = settings["hooks"]["SessionStart"][0]["hooks"]
    assert hook["type"] == "command" and hook["timeout"] <= 10
    assert "scripts/dev_flow.py status" in hook["command"]
    for role in ("developer", "debugger"):
        assert "scripts/dev_flow.py status" in (ROOT / f"CLAUDE-{role}.md").read_text(encoding="utf-8")[:600]
    ast.parse((ROOT / "scripts/dev_flow.py").read_text(encoding="utf-8"), feature_version=(3, 9))
    shutil.copy(ROOT / ".gitignore", a)
    assert run(a, "git", "check-ignore", "--no-index", ".claude/settings.json", ok=False) == ""
    assert ".claude/settings.local.json" in git(a, "check-ignore", "--no-index", ".claude/settings.local.json")
    if os.name != "nt":
        assert "下一步" in run(a, "sh", "-c", hook["command"])
        assert "警告" in run(a.parent, "sh", "-c", hook["command"])


def test_start_retry_after_interrupted_worktree_sync(pair):
    a, b, _, _ = pair
    master = a.parent / "other"
    git(a, "worktree", "add", "-q", str(master), "master")
    append(master, "來自桌電", "x")
    commit(master, "來自桌電")
    git(master, "push", "-q", "origin", "master")
    report(b, git(b, "rev-parse", "HEAD"))
    # 真的在主工作區 merge 後製造同步障礙；無須改任何產品檔案。
    lock = Path(git(b, "rev-parse", "--absolute-git-dir")) / "index.lock"
    lock.touch()
    try:
        flow(a, "start", "J", FILE, ok=False)
        assert (a / "來自桌電").exists() and "最終結論" in (a / REPORT).read_text(encoding="utf-8")
        first = git(a, "rev-parse", "HEAD")
    finally:
        lock.unlink()
    flow(a, "start", "J", FILE)
    assert first == git(a, "rev-parse", "HEAD") == git(b, "rev-parse", "HEAD")


def test_start_conflict_is_left_for_human(pair):
    a, b, _, _ = pair
    master = a.parent / "other"
    git(a, "worktree", "add", "-q", str(master), "master")
    append(master, FILE, "other\n")
    commit(master, FILE)
    git(master, "push", "-q", "origin", "master")
    append(a, FILE, "mine\n")
    first = commit(a, FILE)
    flow(a, "start", "J", FILE, ok=False)
    assert git(a, "diff", "--name-only", "--diff-filter=U", "-z") == FILE + "\0"
    flow(a, "start", "J", FILE, ok=False)
    assert git(a, "rev-parse", "HEAD") == first != git(b, "rev-parse", "HEAD")


def test_ship_rejects_unclear_report_and_remote_rejection(pair):
    a, b, remote, _ = pair
    config(a)
    draft(a)
    flow(a, *ARGS)
    oid = git(a, "rev-parse", "HEAD")
    append(b, REPORT, f"## [2026-12-24] 舊格式 ({oid})\n原測試通過，但還沒驗完\n")
    commit(b, REPORT)
    flow(a, "receive")
    assert oid[:9] in flow(a, "ship", ok=False)
    report(b, oid)
    flow(a, "receive")
    old = git(remote, "rev-parse", "laptop")
    git(remote, "config", "receive.denyCurrentBranch", "refuse")
    git(remote, "config", "core.bare", "false")
    git(remote, "symbolic-ref", "HEAD", "refs/heads/laptop")
    flow(a, "ship", ok=False)
    assert git(remote, "rev-parse", "laptop") == old


def test_receive_refuses_nonreport_changes(pair):
    a, b, _, _ = pair
    head = git(a, "rev-parse", "HEAD")
    append(b, FILE, "changed")
    commit(b, FILE)
    flow(a, "receive", ok=False)
    assert git(a, "rev-parse", "HEAD") == head


def test_malformed_or_missing_note_and_override(pair):
    a, _, _, log = pair
    append(a, FILE, "x")
    opts = ("--debugger-thread", DEBUG, "--developer-thread", DEV)
    flow(a, *ARGS, *opts, ok=False)
    append(a, TASK, "\n## [2026-12-24] 筆電：測試\n")
    flow(a, *ARGS, *opts, ok=False)
    assert not log.exists()
    append(a, TASK, "實際產出：假 repo\n")
    flow(a, *ARGS, *opts)
    assert DEBUG in log.read_text(encoding="utf-8")


def test_missing_body_or_staged_report_blocks_handoff(pair):
    a, _, _, log = pair
    config(a)
    append(a, TASK, "\n## [2026-12-24] 筆電：空白實際產出\n")
    flow(a, *ARGS, ok=False)
    append(a, TASK, "### 實際產出\n")
    flow(a, *ARGS, ok=False)
    append(a, TASK, "完成測試\n")
    append(a, REPORT, "其他變更\n")
    flow(a, *ARGS, REPORT, ok=False)
    assert not log.exists() and not git(a, "diff", "--cached", "--name-only")


def test_existing_output_headings_require_real_body(pair):
    a, _, _, log = pair
    config(a)
    path = a / TASK
    for heading in ("實際產出與測試", "實際產出（真資料，唯讀）", "資料來源與實際產出"):
        before = path.read_text(encoding="utf-8")
        note = f"\n## [2026-12-24] 筆電：測試\n### {heading}\n\n"
        path.write_text(before + note + "### 待驗\n- 項目\n", encoding="utf-8")
        flow(a, *ARGS, ok=False)
        path.write_text(before + note + "- 測試輸出\n", encoding="utf-8")
        flow(a, *ARGS)
    assert len(log.read_text(encoding="utf-8").splitlines()) == 3


def test_status_remote_timeout_is_a_warning(pair):
    if os.name == "nt":
        return
    a, _, _, _ = pair
    real = shutil.which("git")
    fake = a.parent / "git"
    fake.write_text(f'#!/bin/sh\ncase " $* " in *" ls-remote "*) exec sleep 12;; esac\nexec "{real}" "$@"\n', encoding="utf-8")
    fake.chmod(0o755)
    start = time.monotonic()
    out = flow(a, "status")
    assert time.monotonic() - start < 10
    assert "警告" in out and "下一步" in out.splitlines()[-1]


def test_later_ambiguous_report_cannot_reuse_green(pair):
    a, b, remote, _ = pair
    config(a)
    draft(a)
    flow(a, *ARGS)
    oid = git(a, "rev-parse", "HEAD")
    report(b, oid)
    report(b, oid + "（後補）", "需要修改")
    flow(a, "receive")
    old = git(remote, "rev-parse", "laptop")
    assert oid[:9] in flow(a, "ship", ok=False)
    assert git(remote, "rev-parse", "laptop") == old


@pytest.mark.parametrize("body,previous", [
    pytest.param("交接 commit：{oid}\n最終結論：需要修改\n🔴 仍待修", True, id="legacy"),
    pytest.param("- 涵蓋交接 commit：{oid}\n- 最終結論：需要修改\n🔴 仍待修", True, id="bullet"),
    pytest.param("以下是預期格式，尚未驗收\n```text\n涵蓋交接 commit：{oid}\n"
                 "最終結論：通過\n```\n🔴 尚未完成驗證", False, id="example"),
    pytest.param("- ```text\n  涵蓋交接 commit：{oid}\n  最終結論：通過\n  ```", False, id="list-fence"),
    pytest.param("<blockquote>\n涵蓋交接 commit：{oid}\n最終結論：通過\n</blockquote>", False, id="html"),
    pytest.param("> 前次紀錄\n>\n涵蓋交接 commit：{oid}\n最終結論：需要修改", True, id="blankquote"),
    pytest.param("> 前次紀錄\n- 涵蓋交接 commit：{oid}\n- 最終結論：需要修改", True, id="quote-list"),
    pytest.param("<blockquote>\n<blockquote>示範</blockquote>\n## [2026-12-25] 假標題\n"
                 "涵蓋交接 commit：{oid}\n最終結論：通過\n</blockquote>", False, id="nested"),
    pytest.param("最終結論：通過\n涵蓋交接 commit：{oid}", False, id="wrong-order"),
    pytest.param("涵蓋交接 commit：{oid}\n最終結論：通過。", True, id="not-exact"),
    pytest.param("涵蓋交接 commit：{oid}、bad\n最終結論：通過", True, id="bad-id"),
    pytest.param("涵蓋交接 commit：{oid}\n最終結論：通過\n## [2026-12-25] 又一筆\n"
                 "涵蓋交接 commit：{oid}\n最終結論：通過", False, id="two-reports"),
])
def test_ship_requires_current_formal_approval(pair, body, previous):
    a, b, remote, _ = pair
    config(a)
    draft(a)
    flow(a, *ARGS)
    oid = git(a, "rev-parse", "HEAD")
    if previous:
        report(b, oid)
    append(b, REPORT, f"\n## [2026-12-25] 補驗\n{body.format(oid=oid)}\n")
    invalid = commit(b, REPORT)
    received = flow(a, "receive")
    status = flow(a, "status", "--offline")
    before = git(remote, "rev-parse", "laptop")
    blocked = flow(a, "ship", ok=False)
    assert git(remote, "rev-parse", "laptop") == before
    assert oid[:9] in blocked and oid[:9] in status
    assert all(invalid[:9] in s and "結論不明" in s for s in (received, status, blocked))
    assert "通過" not in status and "待修" in status.splitlines()[-1]
    assert "最終結論：通過" not in received
    # 明確的後續複驗仍可解除阻擋。
    report(b, oid)
    flow(a, "receive")
    flow(a, "ship")
    assert git(remote, "rev-parse", "laptop") == git(a, "rev-parse", "HEAD")


@pytest.mark.parametrize("example", [
    pytest.param('<span title="A > B">最終結論：需要修改</span>', id="html-verdict"),
    pytest.param('<span title="量 > 1000">## [2026-12-24] 示意</span>', id="html-heading"),
    pytest.param('<span title="量 > 1000">涵蓋交接 commit：{oid}</span>', id="html-coverage"),
    pytest.param('<span title="量 > 1000">最終結論：需要修改</span>', id="html-field"),
    pytest.param("曾寫過 ## [2026-12-24] 舊報告", id="inline-heading"),
    pytest.param("請查舊報告的涵蓋交接 commit：{oid}。", id="inline-coverage"),
    pytest.param("先前紀錄為「最終結論：需要修改」。", id="inline-verdict"),
])
def test_q96_duplicate_anywhere_invalidates_approval(pair, example):
    a, b, remote, _ = pair
    config(a)
    draft(a)
    flow(a, *ARGS)
    oid = git(a, "rev-parse", "HEAD")
    before = git(remote, "rev-parse", "laptop")
    report(b, oid, notes=example.format(oid=oid))
    invalid = git(b, "rev-parse", "HEAD")
    received = flow(a, "receive")
    status = flow(a, "status", "--offline")
    blocked = flow(a, "ship", ok=False)
    assert git(remote, "rev-parse", "laptop") == before
    assert oid[:9] in blocked and oid[:9] in status
    for output in (received, status, blocked):
        assert invalid[:9] in output and "結論不明" in output
    report(b, oid, notes="先前的涵蓋欄和結論欄已核對。")
    flow(a, "receive")
    flow(a, "ship")
    assert git(remote, "rev-parse", "laptop") == git(a, "rev-parse", "HEAD")


def test_q96_counts_occurrences_not_lines_and_requires_three_lines(pair):
    a, b, remote, _ = pair
    config(a)
    draft(a)
    flow(a, *ARGS)
    oid = git(a, "rev-parse", "HEAD")
    before = git(remote, "rev-parse", "laptop")
    for added in (f"## [日期] 抄錄 ## [前次]\n涵蓋交接 commit：{oid}\n最終結論：通過",
                  f"## [日期] 測試\n涵蓋交接 commit：{oid} 最終結論：通過"):
        append(b, REPORT, f"\n{added}\n")
        invalid = commit(b, REPORT)
        assert invalid[:9] in flow(a, "receive")
        assert "結論不明" in flow(a, "status", "--offline")
        assert oid[:9] in flow(a, "ship", ok=False)
        assert git(remote, "rev-parse", "laptop") == before


def test_example_fields_anywhere_in_commit_block_approval(pair):
    a, b, remote, _ = pair
    config(a)
    draft(a)
    flow(a, *ARGS)
    oid = git(a, "rev-parse", "HEAD")
    before = git(remote, "rev-parse", "laptop")
    valid = f"## [2026-12-25] 測試\n涵蓋交接 commit：{oid}\n最終結論：通過"
    for sample in (f"```text\n{valid}\n```", f"<blockquote>\n{valid}\n</blockquote>",
                   f"範例\n{valid}", f"{valid}\n~~~\n最終結論：需要修改\n~~~",
                   f"{valid}\n> - <span>`涵蓋交接 commit：{oid}`</span>",
                   f"{valid}\n  1. > `## [2026-12-25] 假標題`",
                   f"{valid}\n    最終結論：通過", f"{valid}\n<pre>最終結論：需要修改</pre>"):
        append(b, REPORT, f"\n{sample}\n")
        invalid = commit(b, REPORT)
        assert "結論不明" in flow(a, "receive")
        blocked = flow(a, "ship", ok=False)
        assert oid[:9] in blocked and invalid[:9] in blocked
        assert git(remote, "rev-parse", "laptop") == before


def test_merged_report_counts_once_invalid_commit_blocks_every_pending_handoff(pair):
    a, b, remote, _ = pair
    config(a)
    before = git(remote, "rev-parse", "laptop")
    draft(a, "一")
    flow(a, *ARGS)
    first = git(a, "rev-parse", "HEAD")
    draft(a, "二")
    flow(a, *ARGS)
    second = git(a, "rev-parse", "HEAD")
    report(b, first + "、" + second)
    append(a, "獨立文件", "x")
    commit(a, "獨立文件")
    assert "通過" in flow(a, "receive")
    assert len(git(a, "rev-parse", "HEAD^1", "HEAD^2").splitlines()) == 2
    assert "缺報告" not in flow(a, "status", "--offline")
    append(b, REPORT, "\n一筆沒有編號的追加\n")
    invalid = commit(b, REPORT)
    append(a, "獨立文件", "y")
    commit(a, "獨立文件")
    assert invalid[:9] in flow(a, "receive")
    blocked = flow(a, "ship", ok=False)
    assert all(x[:9] in blocked for x in (first, second, invalid))
    report(b, second)
    flow(a, "receive")
    blocked = flow(a, "ship", ok=False)
    assert first[:9] in blocked and invalid[:9] in blocked and second[:9] not in blocked
    assert git(remote, "rev-parse", "laptop") == before
    report(b, first, notes="🟡 待桌電驗")
    flow(a, "receive")
    assert "待桌電驗" in flow(a, "ship")
    assert git(remote, "rev-parse", "laptop") == git(a, "rev-parse", "HEAD")
    assert "缺報告" not in flow(a, "status", "--offline")


def test_unclosed_example_cannot_hide_later_rejection(pair):
    a, b, remote, _ = pair
    config(a)
    draft(a)
    flow(a, *ARGS)
    oid = git(a, "rev-parse", "HEAD")
    report(b, oid, notes="```text\n漏了結尾")
    report(b, oid, "需要修改")
    flow(a, "receive")
    before = git(remote, "rev-parse", "laptop")
    assert oid[:9] in flow(a, "ship", ok=False)
    assert git(remote, "rev-parse", "laptop") == before
    append(b, REPORT, "```\n")
    report(b, oid)
    # 同一個提交內在標題之前補圍欄，依 §9.6 仍是不合格的報告。
    assert "結論不明" in flow(a, "receive")
    assert oid[:9] in flow(a, "ship", ok=False)
    assert git(remote, "rev-parse", "laptop") == before
    report(b, oid)
    flow(a, "receive")
    flow(a, "ship")


def test_pushed_legacy_reports_excluded_and_new_template_accepted(pair):
    a, b, remote, _ = pair
    config(a)
    draft(a, "已推舊任務")
    old = commit(a, TASK)
    append(a, REPORT, f"\n## [2026-12-23] 已完成 ({old})\n既有格式\n")
    commit(a, REPORT)
    git(a, "push", "-q", "origin", "laptop")
    draft(a, "新任務")
    flow(a, *ARGS)
    oid = git(a, "rev-parse", "HEAD")
    template = (ROOT / "CLAUDE-debugger.md").read_text(encoding="utf-8")
    example = template.split("### 回報格式", 1)[1].split("```text\n", 1)[1].split("```", 1)[0]
    body = example.replace("YYYY-MM-DD", "2026-12-25").replace("交接單的完整 SHA", oid)
    append(b, REPORT, "\n" + body.replace("需要修改", "通過"))
    commit(b, REPORT)
    assert "通過" in flow(a, "receive")
    assert old[:9] not in flow(a, "status", "--offline")
    flow(a, "ship")
    assert git(remote, "rev-parse", "laptop") == git(a, "rev-parse", "HEAD")


def test_handoff_recovers_committed_tree_and_does_not_requeue(pair):
    a, b, _, log = pair
    config(a)
    draft(a)
    append(b, "暫停", "x")
    flow(a, *ARGS, ok=False)
    path = Path(git(a, "rev-parse", "--absolute-git-dir")) / "tracker-handoff.json"
    saved = json.loads(path.read_text(encoding="utf-8"))
    oid = saved.pop("commit")
    path.write_text(json.dumps(saved), encoding="utf-8")
    (b / "暫停").unlink()
    flow(a, *ARGS)
    assert git(a, "rev-parse", "HEAD") == oid
    flow(a, *ARGS)
    assert len(log.read_text(encoding="utf-8").splitlines()) == 1


def test_revision_notification_does_not_grant_coverage(pair):
    a, b, remote, log = pair
    config(a)
    base = git(a, "rev-parse", "HEAD")
    draft(a)
    flow(a, *ARGS)
    first = git(a, "rev-parse", "HEAD")
    report(b, first, "需要修改")
    flow(a, "receive")
    before = git(a, "rev-parse", "HEAD")
    draft(a, "R1")
    for invalid in (first[:9], base, before, "f" * 40):
        assert "原交接" in flow(a, *ARGS, "--revision-of", invalid, ok=False)
        assert git(a, "rev-parse", "HEAD") == before
        assert not git(a, "diff", "--cached", "--name-only")
    args = (*ARGS, "--revision-of", first)
    append(b, "暫停", "x")
    flow(a, *args, ok=False)
    second = git(a, "rev-parse", "HEAD")
    assert second != before and git(b, "rev-parse", "HEAD") == before
    (b / "暫停").unlink()
    assert "原交接參數" in flow(a, *ARGS, ok=False)
    flow(a, *args)
    flow(a, *args)
    assert git(a, "rev-parse", "HEAD") == git(b, "rev-parse", "HEAD") == second
    _, line = log.read_text(encoding="utf-8").splitlines()
    message = json.loads(line)[-1]
    assert f"涵蓋交接 commit：{first}、{second}" in message
    assert "只驗修正點" in message and f"涵蓋交接 commit：{second}" in message
    report(b, second)
    flow(a, "receive")
    assert first[:9] in flow(a, "ship", ok=False)
    assert git(remote, "rev-parse", "laptop") == base
    report(b, first + "、" + second)
    flow(a, "receive")
    flow(a, "ship")
    assert git(remote, "rev-parse", "laptop") == git(a, "rev-parse", "HEAD")

    draft(a, "已推送不可再關聯")
    assert "尚未推送" in flow(a, *args, ok=False)


@pytest.mark.parametrize("verdict", [None, "通過"])
def test_revision_requires_rejected_original(pair, verdict):
    a, b, _, log = pair
    config(a)
    draft(a)
    flow(a, *ARGS)
    first = git(a, "rev-parse", "HEAD")
    if verdict:
        report(b, first, verdict)
        flow(a, "receive")
    draft(a, "修訂")
    assert "需要修改" in flow(a, *ARGS, "--revision-of", first, ok=False)
    assert len(log.read_text(encoding="utf-8").splitlines()) == 1
