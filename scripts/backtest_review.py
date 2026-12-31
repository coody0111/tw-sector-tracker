"""筆電 Claude Dev 回測入口。每次執行獨立存證，Orca 收件不算驗證通過。"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys
import unicodedata
import uuid
from contextlib import contextmanager

ROOT = Path(__file__).resolve().parents[1]
ORCA = "/Applications/Orca.app/Contents/Resources/bin/orca"
ROLES = {
    "pm": ("Codex PM", "codex", "laptop"),
    "dev": ("Claude Dev", "claude", "laptop"),
    "debug": ("Claude Debugger", "claude", "laptop-debug"),
    "verify": ("Codex Verifier", "codex", "laptop-verify"),
    "review": ("Codex Dev", "codex", "laptop"),
}
DUTY = {
    "debug": "依規格驗程式、交易時序、進出場、成本、同棒觸價、持倉與回歸。只驗不改。",
    "verify": "從原始資料獨立重算，不沿用受驗計算。核對交易數、勝率、報酬、回撤、樣本、統計分級與偏差。",
    "review": "前兩關已通過。從目標獨立推導，審查策略、資料定義、未來資訊、倖存者偏差與驗收反例。",
}


SCOPES = ("full", "n3-trial")
TRIAL_CHECKS = {
    "debug": "交易規則與邊界",
    "verify": "自寫算法逐筆核對訊號、買賣日期、價格、沒買原因",
    "review": "策略假設與資料時序",
}
TRIAL_FORMAT = "；比對=<筆數>；差異=<筆數>；故意放錯=<抓到或沒抓到>"
TRIAL_PROOF = re.compile(r"；比對=([1-9][0-9]*)；差異=(0|[1-9][0-9]*)；故意放錯=(抓到|沒抓到)")
BLOCKERS = ("缺資料", "版本不符", "未授權", "無法核對")


def scope_of(data):
    scope = data.get("scope")
    if scope not in SCOPES:
        raise ValueError("批次範圍缺失或不明，不可推定完整核對")
    # 任務編號由英數組成。全形先正規化，底線、空白與標點都能分隔編號。
    name = unicodedata.normalize("NFKC", Path(data["log"]).name).upper()
    if scope != "n3-trial" and "N3" in re.findall(r"[A-Z0-9]+", name):
        raise ValueError("N3 筆電只可用 --scope n3-trial")
    return scope


def validate_trial(role, result, evidence):
    if result == "blocked" and evidence in BLOCKERS:
        return
    prefix = TRIAL_CHECKS[role]
    match = TRIAL_PROOF.fullmatch(evidence.removeprefix(prefix))
    if not evidence.startswith(prefix) or not match or result not in ("pass", "fail"):
        raise ValueError(f"限縮核對請填 {prefix}{TRIAL_FORMAT}；受阻填{'、'.join(BLOCKERS)}之一")
    total, diff, caught = match.groups()
    if int(diff) > int(total):
        raise ValueError("差異超過比對筆數")
    if result == "pass" and (diff != "0" or caught != "抓到"):
        raise ValueError("通過須逐項核對、差異為零且抓到故意放錯的值")


def git(*args):
    return subprocess.check_output(["git", *args], encoding="utf-8").strip()


def orca(*args):
    raw = subprocess.check_output([ORCA, "agent", *args, "--environment", "local", "--json"],
                                  encoding="utf-8", timeout=20)
    reply = json.loads(raw)
    if not reply.get("ok"):
        raise ValueError(str(reply.get("error")))
    return reply["result"]


def recipients():
    paths = {}
    for block in git("worktree", "list", "--porcelain").split("\n\n"):
        branch = re.search(r"^branch refs/heads/(.+)$", block, re.M)
        if branch:
            paths[branch[1]] = block.splitlines()[0].removeprefix("worktree ")
    agents = orca("list")["agents"]
    selected = {}
    for key, (title, provider, branch) in ROLES.items():
        matches = [a for a in agents if a.get("hostId") == "local" and a.get("kind") == "chat"
                   and a.get("agent") == provider and branch in paths
                   and a.get("worktreeId", "").partition("::")[2] == paths[branch]
                   and re.match(re.escape(title) + r"(?:[｜ ]|$)", a.get("title") or "")]
        if len(matches) != 1:
            raise ValueError(f"{branch} 的 {title} 找到 {len(matches)} 個，請 PM 核對角色")
        selected[key] = matches[0]["orcaSessionId"]
    if len(set(selected.values())) != len(ROLES):
        raise ValueError("角色不可共用對話")
    return selected


def digest(path):
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


@contextmanager
def locked(folder):
    import fcntl  # Mac 筆電限定
    with (folder / "lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def save(folder, data):
    tmp = folder / "state.tmp"
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(folder / "state.json")


def dispatch(folder, data):
    """呼叫端持鎖。先記下送出中，回應遺失時不可自動重送。"""
    reports = data["reports"]
    scope = scope_of(data)
    trial = scope == "n3-trial"
    if trial:
        for role, row in reports.items():
            validate_trial(role, row["result"], row["evidence"])
    cli = f"python3 -B {shlex.quote(str(ROOT / 'scripts/backtest_review.py'))}"
    run = folder.name
    info = (f"回測 {run}，版本 {data['head']}，工作紀錄 {data['log']}，產出 {data['output']}。"
            f"用 {cli} status {run} 查產出雜湊及各關證據。不得推送、發布或擴張回測授權。")
    info += f" 本批 --scope {scope}。"
    if trial:
        info += ("筆電試跑，非結論。只核對訊號、買賣日期、價格、沒買原因及規則檢查，"
                 "只報筆數與檢查結果，禁止計算或寫出任何績效與統計評等。重跑必須沿用 n3-trial。")
    jobs = [("start", "pm", "本批應派兩路驗證。請追蹤收件與缺件，不重派。")]
    for role in ("debug", "verify", "review"):
        if role == "review" and not all(reports.get(k, {}).get("result") == "pass" for k in ("debug", "verify")):
            break
        if role not in reports:
            duty = DUTY[role]
            proof = "證據與反例"
            guide = "填實際比對、差異及故意放錯結果，不含機敏資料。"
            if trial:
                if role == "verify":
                    duty = "從原始資料獨立" + TRIAL_CHECKS[role] + "，不可沿用受驗算法。"
                proof = TRIAL_CHECKS[role] + TRIAL_FORMAT
                guide = ("替換尖括號為實際值，通過限正整數筆、零差異且抓到反例。"
                         f"blocked 只填{'、'.join(BLOCKERS)}之一。")
            jobs.append((role, role, duty +
                         "核對指定版本與產出，可用 git show 讀指定提交，勿換分支。無法核對、缺資料或無授權請報 blocked。"
                         f"在自己的工作區執行 {cli} report {run} {role} pass '{proof}'，"
                         "依實證將 pass 換為 fail 或 blocked。" + guide))
    results = [r["result"] for r in reports.values()]
    if "fail" in results:
        jobs.append(("fix", "dev", "驗證退件。依各關證據修正，在授權內用原入口重跑，使用新批次，舊結果不可採用。"))
        jobs.append(("failed", "pm", "已退件，追蹤修正與新批次複驗。"))
    elif "blocked" in results:
        for role, report in reports.items():
            if report["result"] == "blocked":
                jobs.append(("blocked-" + role, "pm", f"{role} 驗證受阻，請查證據協調排除並請原角色續驗。"))
    elif results == ["pass"] * 3:
        jobs.append(("passed", "pm", "三方已回報通過。請核對三份證據、彙整並回報 Cody，仍不等於核准採用或發布。"))
    for event, role, text in jobs:
        if event in data["sent"]:
            continue
        data["sent"][event] = None
        save(folder, data)
        try:
            reply = orca("send", "orca_session_id:" + data["roles"][role], info + text)
        except (OSError, ValueError, subprocess.SubprocessError):
            print(f"{event} 送達不明，請 PM 核對收件", file=sys.stderr)
            continue
        data["sent"][event] = reply
        save(folder, data)
    if None in data["sent"].values():
        raise ValueError("有通知送達不明，先由 PM 核對收件，勿重送")


def start(log, output, command, store, scope):
    if output.is_symlink() or output.exists():
        raise ValueError("每批須指定尚不存在的新產出檔")
    log, output = log.resolve(), output.resolve()
    if Path.cwd().resolve() != ROOT or git("branch", "--show-current") != "laptop":
        raise ValueError("只可從 laptop 根目錄啟動")
    if not log.is_file() or log.parent != ROOT / "docs/design/worklog" or log.suffix != ".md":
        raise ValueError("請指定本專案工作紀錄")
    if not command or output == log:
        raise ValueError("需指定回測指令與獨立產出")
    scope_of({"log": str(log), "scope": scope})
    roles = recipients()
    head = git("rev-parse", "HEAD")
    subprocess.run(command, check=True, env={**os.environ, "BACKTEST_REVIEW_SCOPE": scope})
    if output.is_symlink() or not output.is_file():
        raise ValueError("本輪沒有新產出，不派驗")
    with output.open(encoding="utf-8-sig", errors="replace") as stream:
        if not any(chunk.strip() for chunk in iter(lambda: stream.read(65536), "")):
            raise ValueError("本輪產出空白，不派驗")
    if git("rev-parse", "HEAD") != head or git("branch", "--show-current") != "laptop":
        raise ValueError("執行期間版本改變，先核對結果")
    folder = store / uuid.uuid4().hex
    folder.mkdir(parents=True, mode=0o700)
    print("回測批次", folder.name, flush=True)
    data = dict(scope=scope, head=head, log=str(log), output=str(output), sha256=digest(output),
                roles=roles, reports={}, sent={})
    with locked(folder):
        save(folder, data)
        dispatch(folder, data)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    run = sub.add_parser("run")
    run.add_argument("--scope", required=True, choices=SCOPES)
    run.add_argument("log", type=Path)
    run.add_argument("output", type=Path)
    run.add_argument("command", nargs=argparse.REMAINDER)
    for action in ("report", "status", "resume"):
        p = sub.add_parser(action)
        p.add_argument("batch")
        if action == "report":
            p.add_argument("role", choices=DUTY)
            p.add_argument("result", choices=["pass", "fail", "blocked"])
            p.add_argument("evidence")
    sub.add_parser("check")
    args = parser.parse_args()
    store = Path(git("rev-parse", "--git-common-dir")).resolve() / "backtest-review"
    if store.parent != (ROOT / ".git").resolve():
        raise ValueError("請在同一筆電專案的工作區操作")
    if args.action == "check":
        print(", ".join(recipients()))
        return
    if args.action == "run":
        start(args.log, args.output, args.command, store, args.scope)
        return
    if not re.fullmatch("[0-9a-f]{32}", args.batch):
        raise ValueError("批次編號不合法")
    folder = store / args.batch
    with locked(folder):
        data = json.loads((folder / "state.json").read_text(encoding="utf-8"))
        if args.action == "status":
            print(json.dumps(data, ensure_ascii=False, indent=2))
            return
        if args.action == "report":
            record(data, args.role, args.result, args.evidence)
            if data["sent"][args.role] is None:
                data["sent"][args.role] = {"confirmedByReport": True}
            save(folder, data)
        dispatch(folder, data)


def record(data, role, result, evidence):
    if git("branch", "--show-current") != ROLES[role][2]:
        raise ValueError("工作區錯誤")
    reports = data["reports"]
    if not evidence.strip() or evidence.strip() == "證據與反例":
        raise ValueError("請填實際證據")
    if role not in data["sent"] or reports.get(role, {}).get("result") in ("pass", "fail"):
        raise ValueError("尚未派驗或已結案")
    if scope_of(data) == "n3-trial":
        validate_trial(role, result, evidence)
    if result == "pass" and git("rev-parse", "--verify", data["head"] + "^{commit}") != data["head"]:
        raise ValueError("查無受驗提交")
    if result == "pass" and (not Path(data["output"]).is_file() or digest(Path(data["output"])) != data["sha256"]):
        raise ValueError("產出已改變，不可通過")
    reports[role] = {"result": result, "evidence": evidence}


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        sys.exit(f"回測交接未完成：{exc}")
