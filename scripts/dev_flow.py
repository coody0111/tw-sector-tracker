"""兩台共用的開工、交接、驗收與發佈工具。在對應 worktree 執行。

  python scripts/dev_flow.py status [--offline]
  python scripts/dev_flow.py start 任務 檔案…
  python scripts/dev_flow.py handoff -m 訊息 [--trailer 行] [--revision-of 原交接完整SHA] debug-tasks.md 檔案…
  python scripts/dev_flow.py receive
  python scripts/dev_flow.py ship                   筆電 laptop → origin/laptop
  python scripts/dev_flow.py publish [--rebuild]    桌電 dev → master，保留排程鎖與健康檢查

筆電用 git config --local tracker.debuggerThread / tracker.developerThread 指定 UUID。
先在 debug-tasks.md 追加「## [日期] 筆電：任務」及實際產出。筆電報告每次提交只追加一份，
標題後依序頂格寫「涵蓋交接 commit：雜湊、雜湊」「最終結論：通過」或「最終結論：需要修改」。
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import uuid
from datetime import date
from pathlib import Path

DEV = Path(__file__).resolve().parents[1]
MASTER = None  # 測試可指定；正式執行時用分支查 worktree
TASK = "TW-Sector-DailyClose"
LOCK_POLL, LOCK_START_WAIT, LOCK_MAX_WAIT = 10, 120, 3600
NOTES, REPORT = "debug-tasks.md", "bug-reports.md"
DEBUG_BRANCH = {"dev": "debug", "laptop": "laptop-debug"}
_DEADLINE = None


class FlowError(RuntimeError):
    pass


def run(args: list, cwd: Path | None = None, check: bool = True, *, raw=False) -> str:
    kwargs = {}
    if _DEADLINE is not None:  # status 包含全部 Git 呼叫，共用期限，不等登入或持有 index 鎖。
        left = _DEADLINE - time.monotonic()
        if left <= 0:
            raise FlowError("狀態查詢逾時")
        kwargs.update(timeout=min(left, 2.5) if "ls-remote" in args else left,
                      env=dict(os.environ, GIT_OPTIONAL_LOCKS="0", GIT_TERMINAL_PROMPT="0",
                               GCM_INTERACTIVE="never", GIT_NO_LAZY_FETCH="1"),
                      stdin=subprocess.DEVNULL)
    try:
        p = subprocess.run(args, cwd=cwd, capture_output=True, text=True, encoding="utf-8",
                           errors="replace", **kwargs)
    except subprocess.TimeoutExpired as exc:
        raise FlowError("狀態查詢逾時") from exc
    if check and p.returncode != 0:
        # 不把 remote URL、認證或本機絕對路徑帶進 SessionStart。
        if _DEADLINE is not None:
            raise FlowError("Git 查詢失敗")
        raise FlowError(f"失敗：{' '.join(map(str, args))}\n{((p.stdout or '') + (p.stderr or '')).strip()}")
    out = p.stdout or ""
    return out if raw else out.strip()


def git(repo: Path | str, *args, check: bool = True) -> str:
    if isinstance(repo, str):
        repo = worktree(repo)
    return run(["git", "-C", str(repo), *args], check=check)


def raw_git(*args) -> str:
    return run(["git", "-C", str(DEV), *args], raw=True)


def worktree(branch: str) -> Path:
    # 不用 -z：git 2.36 才有，桌電 Windows 是 2.35（2026-12-24 合筆電，status／start 全失敗）。
    listing = raw_git("worktree", "list", "--porcelain")
    for record in listing.replace("\r\n", "\n").split("\n\n"):
        fields = dict(line.partition(" ")[::2] for line in record.split("\n") if line)
        if fields.get("branch") == "refs/heads/" + branch and "prunable" not in fields:
            path = Path(fields["worktree"])
            if path.is_dir() and git(path, "branch", "--show-current") == branch:
                return path
    raise FlowError(f"找不到有效的 {branch} worktree，請核對 git worktree list")


def require(*allowed: str) -> str:
    branch = git(DEV, "branch", "--show-current")
    if branch not in allowed:
        raise FlowError(f"請在 {' 或 '.join(allowed)} 工作區執行（目前 {branch or 'detached HEAD'}）")
    return branch


def _require_dev() -> None:
    require("dev")


def _clean(repo, label):
    dirty = git(repo, "status", "-s", "--untracked-files=normal")
    if dirty:
        raise FlowError(f"{label} 有未 commit 的變更，請先處理：\n{dirty}")
    _require_idle(repo, label)


def _require_idle(repo, label):
    directory = Path(git(repo, "rev-parse", "--absolute-git-dir"))
    for state in ("MERGE_HEAD", "CHERRY_PICK_HEAD", "REVERT_HEAD", "rebase-merge", "rebase-apply"):
        if (directory / state).exists():
            raise FlowError(f"{label} 尚有 {state}，先完成既有操作")


def _sync_debug(branch="dev") -> None:
    debug = DEBUG_BRANCH[branch]
    _clean(debug, debug)
    git(debug, "merge", "--ff-only", branch)


def _merge_debug(branch):
    debug = DEBUG_BRANCH[branch]
    try:
        out = git(DEV, "merge", "--no-edit", debug)
    except FlowError as exc:
        conflicted = git(DEV, "diff", "--name-only", "--diff-filter=U", check=False)
        if conflicted:
            raise FlowError(f"{branch} merge {debug} 有衝突，留在原地，請人工處理：\n{conflicted}") from exc
        raise
    return out.splitlines()[-1] if out else ""


def _check_report_delta(branch):
    debug = DEBUG_BRANCH[branch]
    _clean(debug, debug)
    base = git(DEV, "merge-base", "HEAD", debug)
    changed = git(DEV, "diff", "--name-only", "-z", base, debug)
    if changed and (changed != REPORT + "\0" or not raw_git("show", f"{debug}:{REPORT}").startswith(
            raw_git("show", f"{base}:{REPORT}"))):
        raise FlowError(f"{debug} 含非追加報告變更，先人工核對 {REPORT} 與其他檔案")


def receive() -> str:
    branch = require("dev", "laptop")
    out = _merge_debug(branch)
    _sync_debug(branch)
    return out


def _files(files):
    if not files:
        raise FlowError("要指定這次改的檔（不准 git add .）")
    result = []
    for name in files:
        path = Path(name.replace("\\", "/"))
        if (not path.parts or path.is_absolute() or ".." in path.parts or ":" in name or
                any(c in name for c in "*?[]\n\r") or (DEV / path).is_dir() or
                DEV not in (DEV / path).resolve().parents):
            raise FlowError(f"必須逐一指定 repo 內的檔案：{name}")
        result.append(path.as_posix())
    return sorted(set(result))


def start(task, files):
    branch = require("laptop", "dev")
    _files(files)
    if not task.strip():
        raise FlowError("請指定任務名稱")
    _clean(DEV, branch)
    _check_report_delta(branch)
    git(DEV, "fetch", "origin")
    if branch == "laptop":
        _merge_debug(branch)
        git(DEV, "merge", "--no-edit", "origin/master")
        _sync_debug(branch)
    else:
        git(DEV, "merge", "--no-edit", "master")
        remote = git(DEV, "rev-parse", "--verify", "--quiet", "refs/remotes/origin/laptop", check=False)
        if remote and git(DEV, "rev-list", "--max-count=1", "HEAD.." + remote):
            print("筆電有新 commit，請先審再合 origin/laptop，未自動合入。")
    print(f"{branch} 已完成開工同步，任務 {task}。J1 尚未接 wip。")


def commit_message(msg: str, trailers: list[str]) -> str:
    msg = msg.strip()
    if not msg:
        raise FlowError("commit 訊息是空的")
    return msg + ("\n\n" + "\n".join(t.strip() for t in trailers if t.strip()) if trailers else "") + "\n"


def _recipient(override, key):
    value = override or git(DEV, "config", "--local", "--get-all", "tracker." + key, check=False)
    try:
        return str(uuid.UUID(value))
    except ValueError as exc:
        raise FlowError(f"請在本機設定唯一 tracker.{key} 或指定對話 UUID，不猜收件人") from exc


def _journal():
    return Path(git(DEV, "rev-parse", "--absolute-git-dir")) / "tracker-handoff.json"


def _save(path, state):
    with tempfile.NamedTemporaryFile("w", dir=path.parent, encoding="utf-8", delete=False) as tmp:
        json.dump(state, tmp, ensure_ascii=False)
    os.replace(tmp.name, path)


def _queue(path, state):
    head = state["commit"]
    debugger, developer = state["threads"]
    if original := state.get("revision_of"):
        coverage = (f"請合驗原交接 {original} 與本次修正，核對原任務其餘要求。"
                    f"完整合驗才寫「涵蓋交接 commit：{original}、{head}」，"
                    f"只驗修正點就寫「涵蓋交接 commit：{head}」。依實證選擇涵蓋範圍，勿推定原案通過")
    else:
        coverage = f"請填「涵蓋交接 commit：{head}」"
    message = (f"請獨立驗證 {NOTES} 最後的『{state['title']}』，交接 {head}，laptop-debug 已同步。"
               f"報告一份一提交，標題後第二行頂格寫涵蓋欄。{coverage}。第三行頂格寫「最終結論：通過」或「最終結論：需要修改」。"
               f"提交 {REPORT} 後停止 Git 並通知 Developer {developer}。")
    if state.get("queue"):
        return f"已入列 {state['queue']}，不重送，送達尚待確認"
    if state.get("sending"):
        raise FlowError(f"上次入列結果不明，請先確認 {debugger} 的佇列與交接 {head}，不自動重送")
    state["sending"] = True
    _save(path, state)
    try:
        # Windows 的 codex 是 codex.cmd，CreateProcess 不看 PATHEXT，要先找完整路徑（2026-12-24）。
        p = subprocess.run([shutil.which("codex") or "codex", "queue", "--resume", "--thread", debugger, "--message", message],
                           cwd=DEV, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=25)
    except OSError:
        state.pop("sending")
        _save(path, state)
        raise
    except subprocess.TimeoutExpired as exc:
        raise FlowError("通知逾時，先核對佇列，勿重送") from exc
    result = p.stdout + "\n" + p.stderr
    match = re.search(r"Queued message ([\w-]+) for thread " + re.escape(debugger) + r"\b", result, re.I)
    if not match:
        raise FlowError(f"無法確認入列，先核對 {debugger} 的佇列與交接 {head}，勿重送")
    state["queue"] = match[1]
    _save(path, state)
    warning = "，喚醒有警告" if p.returncode or p.stderr.strip() else ""
    return f"已入列 {match[1]}{warning}，不代表已送達或已驗證"


def _has_output(body):
    """接受既有的含來源小標或單行說明，下一個小標不能充當內容。"""
    reading = False
    for line in body.splitlines():
        line = line.strip()
        if not line:
            continue
        if re.match(r"^(?:[-*]\s+)?實際產出[：:]\s*\S", line):
            return True
        if line.startswith("#"):
            reading = bool(re.match(r"^#{3,6}\s+.*實際產出", line))
        elif reading:
            return True
        elif line.rstrip("：:") == "實際產出":
            reading = True
    return False


def _check_note(branch):
    if (DEV / NOTES).is_symlink():
        raise FlowError(f"{NOTES} 不可為符號連結")
    old = raw_git("show", "HEAD:" + NOTES) if git(DEV, "ls-tree", "--name-only", "HEAD", "--", NOTES) else ""
    new = (DEV / NOTES).read_text(encoding="utf-8")
    if not new.startswith(old):
        raise FlowError(f"{NOTES} 只可在尾端追加")
    added = new[len(old):].lstrip("\n")
    titles = re.findall(r"^## \[\d{4}-\d{2}-\d{2}\][ \t]*([^\n]+)$", added, re.M)
    body = added.partition("\n")[2]
    if (len(titles) != 1 or not added.startswith("## [") or not _has_output(body) or
            (old and not old.endswith("\n") and not new[len(old):].startswith("\n"))):
        raise FlowError(f"請先在 {NOTES} 末尾追加一則交接及非空的實際產出")
    if branch == "laptop" and not re.match(r"筆電：\s*\S", titles[0]):
        raise FlowError(f"{NOTES} 請使用「## [日期] 筆電：任務名稱」")
    return titles[0]


def handoff(msg: str, files: list[str], trailers: list[str], debugger_thread=None, developer_thread=None,
            revision_of=None) -> str:
    branch = require("dev", "laptop")
    files = _files(files)
    message = commit_message(msg, trailers)
    pre = git(DEV, "diff", "--cached", "--name-only", "--no-renames", "-z")
    extra = set(pre.rstrip("\0").split("\0") if "\0" in pre else pre.splitlines()) - set(files)
    if extra:
        raise FlowError("已經有其他 staged 的檔，先處理：\n" + "\n".join(sorted(extra)))
    if NOTES not in files:
        raise FlowError(f"請指定事先寫好的 {NOTES}")
    if REPORT in files:
        raise FlowError("交接不可提交 Debugger 報告")
    _require_idle(DEV, branch)
    threads = []
    if branch == "laptop":
        threads = [_recipient(debugger_thread, "debuggerThread"), _recipient(developer_thread, "developerThread")]
        if threads[0] == threads[1]:
            raise FlowError("Developer 與 Debugger 必須是不同對話，請核對 tracker 設定")
    path = _journal()
    state = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    head = git(DEV, "rev-parse", "HEAD")
    key = [branch, files, message, threads]
    if revision_of is not None:
        if branch != "laptop" or not re.fullmatch("[a-f0-9]{40}", revision_of):
            raise FlowError("筆電修訂請指定原交接完整 SHA")
        key.append(revision_of)
    # commit 完成但狀態尚未落盤時，核對原父節點、索引樹和訊息，不能猜已完成。
    if state.get("key") == key and not state.get("commit") and state.get("base") != head:
        if (git(DEV, "rev-parse", "HEAD^") != state["base"] or
                git(DEV, "rev-parse", "HEAD^{tree}") != state["tree"] or
                git(DEV, "log", "-1", "--format=%B") != message.strip()):
            raise FlowError("工作區已前進，請先確認上一筆交接 commit")
        state["commit"] = head
        _save(path, state)
    retry = state.get("commit") == head and not git(DEV, "status", "--porcelain", "--", *files)
    if retry:
        if state.get("key") != key:
            raise FlowError("請用原交接參數重試，或先追加新交接")
        if state.get("queue") or state.get("sending"):
            return f"{head} {_queue(path, state)}"
    else:
        if revision_of is not None:
            revs = "refs/remotes/origin/laptop..HEAD"
            tasks = _handoffs(revs)
            if revision_of not in tasks:
                raise FlowError("原交接必須是尚未推送的筆電交接")
            decisions, _ = _review(revs, tasks)
            if decisions.get(revision_of, (None,))[0] != "需要修改":
                raise FlowError("原交接尚無明確的需要修改結論")
        title = _check_note(branch)
        worktree(DEBUG_BRANCH[branch])
        git(DEV, "add", "--", *files)
        state = dict(base=head, key=key, title=title, threads=threads, revision_of=revision_of,
                     tree=git(DEV, "write-tree"))
        _save(path, state)
        with tempfile.TemporaryDirectory() as d:
            tmp = Path(d) / "msg.txt"
            tmp.write_text(message, encoding="utf-8")
            git(DEV, "commit", "-q", "-F", str(tmp))
        head = state["commit"] = git(DEV, "rev-parse", "HEAD")
        _save(path, state)
    _sync_debug(branch)
    if branch == "laptop":
        return f"{head} {_queue(path, state)}"
    return f"{head} SendMessage：請驗 {NOTES} 最後的『{state['title']}』，commit {head}，debug 已同步。"


# 報告以交接 commit 對應，不靠標題相似度或全文搜尋「通過」。
_LAPTOP_NOTE = re.compile(r"^## \[[^\]\n]+\][ \t]*筆電[：:]")
_COVERAGE = "涵蓋交接 commit："
_VERDICT = "最終結論："
_HASH = re.compile(r"[0-9a-f]{7,40}", re.I)


def _handoffs(revs, laptop=True):
    """列出範圍內新增交接所在的提交。合併只引入既有歷史，不重算一次。"""
    log = raw_git("log", "--reverse", "--topo-order", "--full-history", "--no-merges", "--format=%H",
                  "-p", "-U0", "--no-renames", "--no-ext-diff", revs, "--", NOTES)
    found = {}
    for line in log.splitlines():
        if re.fullmatch("[a-f0-9]{40}", line):
            oid = line
        elif line.startswith("+## [") and (not laptop or _LAPTOP_NOTE.match(line[1:])):
            found.setdefault(oid, []).append(line[1:])
    return found


def _report_version(rev):
    entry = git(DEV, "ls-tree", rev, "--", REPORT)
    return entry.split()[2] if entry else None


def _report_changes(revs):
    """逐筆取原提交的追加內容，不將合併帶入的內容另算成一份報告。"""
    history = git(DEV, "log", "--full-history", "--reverse", "--topo-order",
                  "--format=%H %P", revs, "--", REPORT)
    if not history:
        return
    previous = _report_version(revs.split("..")[0])
    for row in history.splitlines():
        oid, *parents = row.split()
        current = _report_version(oid)
        if len(parents) > 1 and current == previous:
            continue
        # 並行報告分岔或在 merge 內另行改寫時，不能依時間戳推斷哪份有效。
        if len(parents) != 1 or _report_version(parents[0]) != previous or not current:
            yield oid, None
        else:
            before = raw_git("cat-file", "blob", previous) if previous else ""
            after = raw_git("cat-file", "blob", current)
            added = after[len(before):]
            separate = not before or before.endswith("\n") or added.startswith("\n")
            yield oid, added if after.startswith(before) and separate else None
        previous = current


def _parse_report(added, targets):
    """§9.6 每次新增恰好一份報告，只採用最前面的三個非空行。"""
    if added is None:
        raise ValueError("報告變更無法確認為單一提交的尾端追加")
    # Q96：整筆新增原文計次，行中引用和同一行內的重複也算。
    for marker, name in (("## [", "報告標題"), (_COVERAGE, "涵蓋欄"), (_VERDICT, "結論欄")):
        count = added.count(marker)
        if count != 1:
            rows = sum(marker in line for line in added.split("\n"))
            raise ValueError(f"{name}應恰好出現一次，實得 {rows} 行、共 {count} 次")
    lines = [line for line in added.split("\n") if line.strip()]
    if len(lines) < 3:
        raise ValueError("標題、涵蓋欄與結論欄必須各自獨立一行")
    if not lines[0].startswith("## ["):
        raise ValueError("首個非空行必須是頂格報告標題")
    if not lines[1].startswith(_COVERAGE) or not lines[2].startswith(_VERDICT):
        raise ValueError("標題後必須頂格依序寫涵蓋交接 commit 與最終結論")
    verdict = lines[2][len(_VERDICT):].strip()
    if verdict not in ("通過", "需要修改"):
        raise ValueError("最終結論的值不符合規格")
    covered = set()
    for token in re.split(r"\s*[,，、]\s*|\s+", lines[1][len(_COVERAGE):].strip()):
        matches = [oid for oid in targets if oid.startswith(token.lower())]
        if not _HASH.fullmatch(token) or len(matches) != 1:
            raise ValueError("涵蓋編號無法唯一對應未推送交接")
        covered.add(matches[0])
    issues = [line for line in lines[3:] if not line.lstrip().startswith(">")
              and ("🔴" in line or "🟡" in line)]
    return covered, verdict, issues


def _review(revs, targets):
    decisions = {}
    summary = "尚無未推送的報告"
    for report, added in _report_changes(revs):
        try:
            covered, verdict, issues = _parse_report(added, targets)
            summary = "\n".join([f"報告 {report[:9]}　最終結論：{verdict}", *issues])
        except ValueError as exc:
            # 不合格的追加可能是任一交接的補驗，所有待推交接都必須重新取得明確結論。
            covered = targets
            summary = verdict = f"結論不明，報告 {report[:9]} 需要修改：{exc}"
            issues = []
        for task in covered:
            decisions[task] = (verdict, issues)
    return decisions, summary


def _last_report(branch):
    if branch == "laptop":
        revs = "refs/remotes/origin/laptop..HEAD"
        return _review(revs, _handoffs(revs))[1]
    # 桌電只顯示最近一次追加的摘要，未套用筆電推送條件。
    patch = raw_git("log", "-1", "--no-merges", "--format=", "-p", "-U0", "--no-ext-diff",
                    "--no-color", "HEAD", "--", REPORT)
    lines = [s[1:] for s in patch.splitlines() if s.startswith("+") and not s.startswith("+++ ")]
    if not lines:
        return "尚無報告"
    return "\n".join(s for s in lines if s.startswith("## [") or
                     any(k in s for k in ("結論", "🔴", "🟡", "🟢", "✅", "通過", "待修")))


def ship():
    require("laptop")
    _clean(DEV, "laptop")
    _clean("laptop-debug", "laptop-debug")
    if git(DEV, "rev-list", "--max-count=1", "HEAD..laptop-debug"):
        raise FlowError("尚有未收的報告，請先 receive")
    git(DEV, "fetch", "origin", "refs/heads/laptop:refs/remotes/origin/laptop")
    base = git(DEV, "rev-parse", "refs/remotes/origin/laptop")
    head = git(DEV, "rev-parse", "HEAD")
    if base == head:
        print("origin/laptop 已同步")
        return
    if git(DEV, "merge-base", head, base) != base:
        raise FlowError("origin/laptop 有未合入的提交，請先人工核對")
    revs = f"{base}..{head}"
    tasks = _handoffs(revs)
    added = raw_git("diff", "--no-ext-diff", "-U0", revs, "--", NOTES)
    titles = [x[1:] for x in added.splitlines() if x.startswith("+") and _LAPTOP_NOTE.match(x[1:])]
    if not tasks or sorted(titles) != sorted(x for names in tasks.values() for x in names):
        raise FlowError("無法逐筆對應筆電交接，請核對 debug-tasks.md 的新增紀錄與合併歷史")
    decisions, _ = _review(revs, tasks)
    blocked = []
    for oid, names in tasks.items():
        verdict, issues = decisions.get(oid, ("缺報告", []))
        for item in issues:
            print(f"{oid[:9]} {item}")
        if verdict != "通過":
            blocked.append(f"{oid[:9]} {names[0]}：{verdict}")
    if blocked:
        raise FlowError("報告尚未全部通過，請補驗或追加明確結論：\n" + "\n".join(blocked))
    # 僅推已檢查的提交；不推其他 ref，也不自動解決遠端分歧。
    _clean(DEV, "laptop")
    git(DEV, "push", "origin", head + ":refs/heads/laptop")
    remote = git(DEV, "ls-remote", "--exit-code", "origin", "refs/heads/laptop")
    if remote.split()[0] != head:
        raise FlowError("遠端 SHA 與已驗提交不同，請人工核對 origin/laptop")
    print(f"已核對 origin/laptop {head}")


def _due():
    try:
        with (DEV / "research/due.csv").open(encoding="utf-8-sig", newline="") as f:
            return [row["topic"] for row in csv.DictReader(f, strict=True)
                    if not row["done"].strip() and date.fromisoformat(row["due"].strip()) <= date.today()]
    except (OSError, UnicodeError, ValueError, KeyError, csv.Error, AttributeError):
        return ["警告，due.csv 無法讀取或格式錯誤"]


def _remote_status(branch):
    other = "master" if branch.startswith("laptop") else "laptop"
    remote = git(DEV, "ls-remote", "--exit-code", "origin", f"refs/heads/{other}")
    sha = remote.split()[0]
    local = git(DEV, "rev-parse", "--verify", "--quiet", f"refs/remotes/origin/{other}", check=False)
    if not local or sha != local:
        return f"origin/{other} 與本機紀錄不同，請先 fetch 核對"
    count = git(DEV, "rev-list", "--count", f"HEAD..{sha}")
    return f"origin/{other} 有 {count} 筆本分支尚未合入"


def status(offline=False):
    global _DEADLINE
    _DEADLINE = time.monotonic() + 8
    next_step = "請檢查 Git 工作區後重跑 status"
    try:
        branch = git(DEV, "branch", "--show-current")
        dirty = git(DEV, "status", "--porcelain", "--untracked-files=normal")
        print(f"目前分支 {branch or 'detached HEAD'}，" + ("有未 commit 的變更" if dirty else "工作區乾淨"))
        if branch in DEBUG_BRANCH:
            print(f"Developer 分支，對應 {DEBUG_BRANCH[branch]}")
            next_step = "先核對未提交變更" if dirty else "核對規格後執行 start"
        elif branch in DEBUG_BRANCH.values():
            next_step = "Debugger 核對待驗交接，不執行 Developer 指令"
        else:
            next_step = "此分支不可開工，請到 dev 或 laptop worktree"
        print("研究到期：" + ("、".join(_due()) or "無"))
        print("wip 尚未接入（J2）。Codex 卡訊監看尚未接入（J3）。")
        journal = _journal()
        if journal.exists():
            state = json.loads(journal.read_text(encoding="utf-8"))
            if state.get("sending") and not state.get("queue"):
                print("警告：上次入列結果不明，需人工確認")
            elif state.get("queue"):
                print(f"上次訊息 {state['queue']} 僅確認入列")
        if branch.startswith("laptop"):
            revs = "refs/remotes/origin/laptop..HEAD"
            pending = _handoffs(revs)
            if not pending:
                print("沒有未推送的筆電交接")
            else:
                last = next(reversed(pending))
                reviews, _ = _review(revs, pending)
                for oid in pending:
                    decision, issues = reviews.get(oid, ("缺報告", []))
                    if oid != last and decision == "通過":
                        continue
                    label = "最後交接" if oid == last else "先前交接"
                    print(f"{label} {oid[:9]}：{decision}")
                    for issue in issues:
                        print(issue[:180])
                    if branch in DEBUG_BRANCH and decision != "通過":
                        next_step = "先核對 Debugger 報告和待修項目"
        else:
            tasks = _handoffs("HEAD", laptop=False)
            if tasks:
                print(f"最後交接 {next(reversed(tasks))[:9]}，請核對桌電報告")
                print(_last_report(branch))
            else:
                print("尚無交接紀錄")
        if branch in DEBUG_BRANCH and git(DEV, "rev-list", "--max-count=1",
                                         "HEAD.." + DEBUG_BRANCH[branch], check=False):
            next_step = "核對 Debugger 已停 Git 後執行 receive"
        try:
            print("遠端：" + ("離線模式，未查詢" if offline else _remote_status(branch)))
        except (FlowError, IndexError, OSError):
            print("警告：遠端狀態未知，離線或查詢失敗")
    except (FlowError, ValueError, OSError, AttributeError):
        print("警告：本機狀態未能完整讀取，請人工核對")
    finally:
        _DEADLINE = None
    print("下一步：" + next_step)


def wait_lock_free(lock: Path, max_wait: int = LOCK_MAX_WAIT, sleep=time.sleep) -> None:
    waited = 0
    while lock.exists():
        if waited >= max_wait:
            raise FlowError(f"排程鎖 {lock} 等了 {max_wait} 秒還在")
        sleep(LOCK_POLL)
        waited += LOCK_POLL


def publish(rebuild: bool = False) -> list[str]:
    _require_dev()
    master = MASTER or worktree("master")
    lock = master / "logs" / "scheduler.lock"
    wait_lock_free(lock)
    staged = git(master, "diff", "--cached", "--name-only")
    if staged:
        raise FlowError(f"master 有非預期的 staged 變更，先找 Cody：\n{staged}")
    git(master, "fetch", "origin")
    for ref in ("origin/master", "dev"):
        try:
            git(master, "merge", "--no-edit", ref)
        except FlowError as e:
            if git(master, "diff", "--name-only", "--diff-filter=U", check=False):
                git(master, "merge", "--abort", check=False)
                raise FlowError(f"master merge {ref} 衝突，已 abort，找 Cody")
            raise FlowError(f"master merge {ref} 失敗（不是衝突，多半是 master 有未 commit 的改動），找 Cody：\n{e}")
    git(master, "push", "-q")
    git(master, "fetch", "origin")
    ahead = git(master, "log", "--oneline", "origin/master..master")
    if ahead:
        raise FlowError(f"push 後 origin/master..master 不是空的，重跑 publish：\n{ahead}")
    lines = [f"已發佈：{git(master, 'log', '--oneline', '-1')}"]
    if rebuild:
        run(["powershell", "-NoProfile", "-Command", f'Start-ScheduledTask -TaskName "{TASK}"'])
        waited = 0
        while not lock.exists() and waited < LOCK_START_WAIT:
            time.sleep(2)
            waited += 2
        if not lock.exists():
            raise FlowError(f"觸發 {TASK} 後 {LOCK_START_WAIT} 秒排程鎖都沒出現，排程可能沒起來，查工作排程器")
        wait_lock_free(lock)
        git(master, "fetch", "origin")
        lines.append(f"重跑完：{git(master, 'log', '--oneline', '-1')}")
        health = run([sys.executable, "scripts/healthcheck.py"], cwd=master, check=False)
        lines += [ln for ln in health.splitlines() if "頁首" in ln]
    return lines


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("status").add_argument("--offline", action="store_true")
    st = sub.add_parser("start")
    st.add_argument("task")
    st.add_argument("files", nargs="+")
    h = sub.add_parser("handoff")
    h.add_argument("-m", "--message", required=True)
    h.add_argument("--trailer", action="append", default=[])
    h.add_argument("--debugger-thread")
    h.add_argument("--developer-thread")
    h.add_argument("--revision-of", help="筆電複驗時指定已退件的原交接完整 SHA")
    h.add_argument("files", nargs="+")
    sub.add_parser("receive")
    sub.add_parser("ship")
    sub.add_parser("publish").add_argument("--rebuild", action="store_true")
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            # 編碼跟系統（PowerShell 管線／存檔才不會亂碼）；SessionStart hook 要 UTF-8，
            # 由 .claude/settings.json 的 PYTHONIOENCODING=utf-8 指定（2026-12-25 Cody 選 A）。
            stream.reconfigure(errors="replace")
    a = ap.parse_args(argv)
    try:
        if a.cmd == "status":
            status(a.offline)
        elif a.cmd == "start":
            start(a.task, a.files)
        elif a.cmd == "handoff":
            print(handoff(a.message, a.files, a.trailer, a.debugger_thread, a.developer_thread, a.revision_of))
        elif a.cmd == "receive":
            branch = require("dev", "laptop")
            _clean(DEV, branch)
            _check_report_delta(branch)
            print(receive())
            print(_last_report(branch))
        elif a.cmd == "ship":
            ship()
        else:
            print("\n".join(publish(a.rebuild)))
    except (FlowError, OSError, ValueError) as exc:
        print(f"{a.cmd} 失敗：{exc}\n下一步：核對 status 與上列原因，排除後再重跑。", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
