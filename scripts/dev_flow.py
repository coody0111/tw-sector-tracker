"""Developer 交接／發佈流程（2026-12-22 Cody：「重複的執行操作三次請寫成腳本來減少 token 使用量」）。

只在桌電 dev 資料夾跑（tw-sector-tracker-dev，dev 分支）；照 CLAUDE.md「完成任務後」「收到回報後」「發佈到 master」。

  python scripts/dev_flow.py handoff -m "feat: ..." --trailer "Co-Authored-By: ..." FILE [FILE ...]
      git add 指定檔 → commit → 確認 debug worktree 乾淨 → debug merge --ff-only dev；印出 commit hash
      （傳訊給 Debugger 仍由 agent 用 SendMessage 做）
  python scripts/dev_flow.py receive
      dev merge debug（Debugger 報告）→ debug merge --ff-only dev
  python scripts/dev_flow.py publish [--rebuild]
      等排程鎖 → master：fetch → merge origin/master → merge dev → push → 確認 origin/master..master 是空的；
      --rebuild：再觸發 TW-Sector-DailyClose、等它跑完、印 healthcheck 頁首版本
任何一步失敗就停（exit 1），不在 master 解衝突（merge 衝突會 abort）。
"""
from __future__ import annotations

import argparse
import subprocess
import sys
import tempfile
import time
from pathlib import Path

DEV = Path(__file__).resolve().parents[1]
DEBUG = DEV.parent / "tw-sector-tracker-debug"
MASTER = DEV.parent / "tw-sector-tracker"
TASK = "TW-Sector-DailyClose"
LOCK_POLL, LOCK_START_WAIT, LOCK_MAX_WAIT = 10, 120, 3600


class FlowError(RuntimeError):
    pass


def run(args: list, cwd: Path | None = None, check: bool = True) -> str:
    p = subprocess.run(args, cwd=cwd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    # 回傳只用 stdout：stderr 的 CRLF warning 之類會被當成資料（Debugger 12/22：master 有本地改動時
    # `diff --diff-filter=U` 的 warning 被當成衝突檔）。stderr 只放進錯誤訊息。
    if check and p.returncode != 0:
        raise FlowError(f"失敗：{' '.join(map(str, args))}\n{((p.stdout or '') + (p.stderr or '')).strip()}")
    return (p.stdout or "").strip()


def git(repo: Path, *args, check: bool = True) -> str:
    return run(["git", "-C", str(repo), *args], check=check)


def commit_message(msg: str, trailers: list[str]) -> str:
    """標題＋空行＋trailer（每行一個）；沒有 trailer 就只有標題。"""
    msg = msg.strip()
    if not msg:
        raise FlowError("commit 訊息是空的")
    return msg + ("\n\n" + "\n".join(t.strip() for t in trailers if t.strip()) if trailers else "") + "\n"


def _require_dev() -> None:
    branch = git(DEV, "branch", "--show-current")
    if branch != "dev":
        raise FlowError(f"要在 dev 資料夾跑（現在分支：{branch}）")


def _sync_debug() -> None:
    dirty = git(DEBUG, "status", "-s")
    if dirty:
        raise FlowError(f"debug worktree 有未 commit 的變更，先問 Cody：\n{dirty}")
    git(DEBUG, "merge", "--ff-only", "dev")


def handoff(msg: str, files: list[str], trailers: list[str]) -> str:
    _require_dev()
    if not files:
        raise FlowError("要指定這次改的檔（不准 git add .）")
    pre = set(git(DEV, "diff", "--cached", "--name-only").splitlines())
    extra = pre - {f.replace("\\", "/") for f in files}
    if extra:
        raise FlowError("dev 已經有其他 staged 的檔，不會一起 commit，先處理：\n" + "\n".join(sorted(extra)))
    git(DEV, "add", "--", *files)
    if not git(DEV, "diff", "--cached", "--name-only"):
        raise FlowError("沒有東西可以 commit")
    with tempfile.TemporaryDirectory() as d:
        tmp = Path(d) / "msg.txt"
        tmp.write_text(commit_message(msg, trailers), encoding="utf-8")
        git(DEV, "commit", "-q", "-F", str(tmp))
    _sync_debug()
    return git(DEV, "log", "--oneline", "-1")


def receive() -> str:
    _require_dev()
    try:
        out = git(DEV, "merge", "--no-edit", "debug")
    except FlowError as e:
        conflicted = git(DEV, "diff", "--name-only", "--diff-filter=U", check=False)
        if conflicted:
            raise FlowError(f"dev merge debug 有衝突（留在 dev 沒 abort；append 檔兩段都留再 commit）：\n{conflicted}")
        raise e
    _sync_debug()
    return out.splitlines()[-1] if out else ""


def wait_lock_free(lock: Path, max_wait: int = LOCK_MAX_WAIT, sleep=time.sleep) -> None:
    waited = 0
    while lock.exists():
        if waited >= max_wait:
            raise FlowError(f"排程鎖 {lock} 等了 {max_wait} 秒還在")
        sleep(LOCK_POLL)
        waited += LOCK_POLL


def publish(rebuild: bool = False) -> list[str]:
    _require_dev()
    lock = MASTER / "logs" / "scheduler.lock"
    wait_lock_free(lock)
    staged = git(MASTER, "diff", "--cached", "--name-only")
    if staged:
        raise FlowError(f"master 有非預期的 staged 變更，先找 Cody：\n{staged}")
    git(MASTER, "fetch", "origin")
    for ref in ("origin/master", "dev"):
        try:
            git(MASTER, "merge", "--no-edit", ref)
        except FlowError as e:
            if git(MASTER, "diff", "--name-only", "--diff-filter=U", check=False):
                git(MASTER, "merge", "--abort", check=False)
                raise FlowError(f"master merge {ref} 衝突，已 abort，找 Cody")
            raise FlowError(f"master merge {ref} 失敗（不是衝突，多半是 master 有未 commit 的改動），找 Cody：\n{e}")
    git(MASTER, "push", "-q")
    git(MASTER, "fetch", "origin")
    ahead = git(MASTER, "log", "--oneline", "origin/master..master")
    if ahead:
        raise FlowError(f"push 後 origin/master..master 不是空的，重跑 publish：\n{ahead}")
    lines = [f"已發佈：{git(MASTER, 'log', '--oneline', '-1')}"]
    if rebuild:
        run(["powershell", "-NoProfile", "-Command", f'Start-ScheduledTask -TaskName "{TASK}"'])
        waited = 0
        while not lock.exists() and waited < LOCK_START_WAIT:
            time.sleep(2)
            waited += 2
        if not lock.exists():
            raise FlowError(f"觸發 {TASK} 後 {LOCK_START_WAIT} 秒排程鎖都沒出現，排程可能沒起來，查工作排程器")
        wait_lock_free(lock)
        git(MASTER, "fetch", "origin")
        lines.append(f"重跑完：{git(MASTER, 'log', '--oneline', '-1')}")
        health = run([sys.executable, "scripts/healthcheck.py"], cwd=MASTER, check=False)
        lines += [ln for ln in health.splitlines() if "頁首" in ln]
    return lines


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    h = sub.add_parser("handoff")
    h.add_argument("-m", "--message", required=True)
    h.add_argument("--trailer", action="append", default=[])
    h.add_argument("files", nargs="+")
    sub.add_parser("receive")
    p = sub.add_parser("publish")
    p.add_argument("--rebuild", action="store_true")
    for stream in (sys.stdout, sys.stderr):          # Windows 主控台 cp950 印不出 🟡 之類的字，別讓 commit 完才當掉
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    a = ap.parse_args(argv)
    try:
        if a.cmd == "handoff":
            print(handoff(a.message, a.files, a.trailer))
        elif a.cmd == "receive":
            print(receive())
        else:
            print("\n".join(publish(a.rebuild)))
    except FlowError as e:
        print(e, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
