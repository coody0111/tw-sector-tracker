"""兩台共用的開工、交接、驗收與發佈工具。在對應 worktree 執行。

  python scripts/dev_flow.py status [--offline]
  python scripts/dev_flow.py start 任務 檔案…
  python scripts/dev_flow.py handoff -m 訊息 [--trailer 行] debug-tasks.md 檔案…
  python scripts/dev_flow.py receive
  python scripts/dev_flow.py ship                   筆電 laptop → origin/laptop
  python scripts/dev_flow.py publish [--rebuild]    桌電 dev → master，保留排程鎖與健康檢查

筆電用 git config --local tracker.debuggerThread / tracker.developerThread 指定 UUID。
先在 debug-tasks.md 追加「## [日期] 筆電：任務」及實際產出。報告分段追加到 bug-reports.md，
每段用獨立兩行「涵蓋交接 commit：雜湊、雜湊」「最終結論：通過」或「最終結論：需要修改」。
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import re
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
    listing = raw_git("worktree", "list", "--porcelain", "-z")
    for record in listing.split("\0\0"):
        fields = dict(line.partition(" ")[::2] for line in record.split("\0"))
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
    message = (f"請獨立驗證 {NOTES} 最後的『{state['title']}』，交接 {head}，laptop-debug 已同步。"
               f"報告請分行寫「涵蓋交接 commit：{head}」與「最終結論：通過」或「最終結論：需要修改」。"
               f"提交 {REPORT} 後停止 Git 並通知 Developer {developer}。")
    if state.get("queue"):
        return f"已入列 {state['queue']}，不重送，送達尚待確認"
    if state.get("sending"):
        raise FlowError(f"上次入列結果不明，請先確認 {debugger} 的佇列與交接 {head}，不自動重送")
    state["sending"] = True
    _save(path, state)
    try:
        p = subprocess.run(["codex", "queue", "--resume", "--thread", debugger, "--message", message],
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


def handoff(msg: str, files: list[str], trailers: list[str], debugger_thread=None, developer_thread=None) -> str:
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
        title = _check_note(branch)
        worktree(DEBUG_BRANCH[branch])
        git(DEV, "add", "--", *files)
        state = dict(base=head, key=key, title=title, threads=threads, tree=git(DEV, "write-tree"))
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
_COVERAGE = re.compile(r"^涵蓋(?:哪些)?交接\s*commits?\s*[：:]\s*(.+)$", re.I)
_HASH = re.compile(r"[0-9a-f]{7,40}", re.I)


def _handoffs(revs, laptop=True):
    """列出範圍內新增交接所在的提交。合併只引入既有歷史，不重算一次。"""
    log = raw_git("log", "--reverse", "--full-history", "--no-merges", "--format=%H",
                  "-p", "-U0", "--no-renames", "--no-ext-diff", revs, "--", NOTES)
    found = {}
    for line in log.splitlines():
        if re.fullmatch("[a-f0-9]{40}", line):
            oid = line
        elif line.startswith("+## [") and (not laptop or _LAPTOP_NOTE.match(line[1:])):
            found.setdefault(oid, []).append(line[1:])
    return found


def _reports(text):
    """先跳過 Markdown 範例，避免範例內的標題切斷真正的報告。"""
    sections = []
    closing = None
    quoted = False
    for line in text.splitlines():
        if closing:
            if closing.search(line):
                closing = None
            continue
        if line.startswith(("    ", "\t")) or re.match(r"^ {1,3}\t", line):
            continue
        stripped = line.lstrip()
        if stripped.startswith(">"):
            quoted = True
            continue
        # Markdown 引用後未另起段落的文字仍可能是引用的續行。
        if not stripped or stripped.startswith("#"):
            quoted = False
        block = re.sub(r"^(?:[-+*]|\d+[.)])\s+", "", stripped)
        opening = re.match(r"^(`{3,}|~{3,})", block)
        if opening:
            marker = opening[1]
            closing = re.compile(rf"^ {{0,3}}{marker[0]}{{{len(marker)},}}[ \t]*$")
            quoted = False
            continue
        tag = re.match(r"<(blockquote|pre|code)\b", block, re.I)
        if tag or block.startswith("<!--"):
            end = re.compile(rf"</{tag[1]}\s*>" if tag else "-->", re.I)
            if not end.search(block):
                closing = end
            continue
        if not stripped or quoted:
            continue
        if line.startswith("## ["):
            sections.append([])
        if sections:
            sections[-1].append(line)
    # 未閉合的範例可能吞掉較新的補驗，無法安全沿用先前任何結論。
    return sections, closing is not None


def _review(text, targets):
    """只接受明確的編號、結論。後續涵蓋同一筆的報告覆蓋之前一筆。"""
    latest = {}
    sections, unfinished = _reports(text)
    if unfinished:
        return {oid: ("報告範例未閉合，請補上結尾並明列複驗結論", []) for oid in targets}
    for section in sections:
        lines = [line.replace("**", "") for line in section]
        fields = [match[1] for line in lines if (match := _COVERAGE.match(line.strip()))]
        linked = set()
        uncertain = set()
        for value in fields:
            tokens = re.split(r"[,，、；;／/\s]+", value.replace("`", "").strip())
            if not all(_HASH.fullmatch(t) for t in tokens):
                # 新報告提到已驗 commit 但格式不明時，不沿用上一份綠燈。
                uncertain.update(k for k in targets for t in _HASH.findall(value) if k.startswith(t.lower()))
                continue
            for token in tokens:
                matches = [k for k in targets if k.startswith(token.lower())]
                if len(matches) == 1:
                    linked.add(matches[0])
                else:
                    uncertain.update(matches)
        # 舊欄名、清單和自由文字中的編號只能撤銷先前通過，不能用來核准。
        # 明確列了涵蓋範圍時，正文中的其他基線或對照版本不算驗收對象。
        references = lines[:1] if linked else lines
        for line in references:
            for token in _HASH.findall(line):
                uncertain.update(k for k in targets if k.startswith(token.lower()))
        if not linked and not uncertain:
            continue
        conclusions = [m[1].strip() for line in lines
                       if (m := re.fullmatch(r"最終結論\s*[：:]\s*(.+)", line.strip()))]
        issues = [s.strip() for s in lines if "🔴" in s or "🟡" in s]
        for oid in linked | uncertain:
            result = "舊格式或結論不明，請追加明確涵蓋範圍與最終結論"
            if oid in linked and len(fields) == len(conclusions) == 1:
                result = conclusions[0]
            latest[oid] = (result, issues)
    return latest


def _approved(result):
    return result.strip("✅🟢 \t。") == "通過"


def _report_text():
    return raw_git("show", "HEAD:" + REPORT) if git(DEV, "ls-tree", "--name-only", "HEAD", "--", REPORT) else ""


def _last_report():
    sections, unfinished = _reports(_report_text())
    if unfinished:
        return "報告範例未閉合，請補上結尾並明列複驗結論"
    if not sections:
        return "尚無報告"
    lines = sections[-1]
    return "\n".join(s for i, s in enumerate(lines)
                     if i == 0 or any(k in s for k in ("結論", "🔴", "🟡", "🟢", "✅", "通過", "待修")))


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
    decisions = _review(_report_text(), tasks)
    blocked = []
    for oid, names in tasks.items():
        verdict, issues = decisions.get(oid, ("缺報告", []))
        for item in issues:
            print(f"{oid[:9]} {item}")
        if not _approved(verdict):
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
        tasks = _handoffs("HEAD", branch.startswith("laptop"))
        if tasks:
            last = next(reversed(tasks))
            # 後一筆已驗收不代表前一筆也放行。只追溯尚未推送的筆電交接。
            pending = {}
            if branch.startswith("laptop") and git(
                    DEV, "rev-parse", "--verify", "--quiet", "refs/remotes/origin/laptop", check=False):
                pending = _handoffs("refs/remotes/origin/laptop..HEAD")
            pending.setdefault(last, tasks[last])
            reviews = _review(_report_text(), pending)
            for oid in pending:
                decision, issues = reviews.get(oid, ("缺報告", []))
                if oid != last and _approved(decision):
                    continue
                label = "最後交接" if oid == last else "先前交接"
                print(f"{label} {oid[:9]}：{decision}")
                for issue in issues:
                    print(issue[:180])
                if branch in DEBUG_BRANCH and not _approved(decision):
                    next_step = "先核對 Debugger 報告和待修項目"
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
    h.add_argument("files", nargs="+")
    sub.add_parser("receive")
    sub.add_parser("ship")
    sub.add_parser("publish").add_argument("--rebuild", action="store_true")
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    a = ap.parse_args(argv)
    try:
        if a.cmd == "status":
            status(a.offline)
        elif a.cmd == "start":
            start(a.task, a.files)
        elif a.cmd == "handoff":
            print(handoff(a.message, a.files, a.trailer, a.debugger_thread, a.developer_thread))
        elif a.cmd == "receive":
            branch = require("dev", "laptop")
            _clean(DEV, branch)
            _check_report_delta(branch)
            print(receive())
            print(_last_report())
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
