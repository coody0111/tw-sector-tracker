"""git hook 守門（2026-11-26）：把 CLAUDE.md 裡靠自律的 git 規則改成 commit／push 當下直接擋。

githooks/pre-commit、githooks/pre-push 是轉接檔，實際規則在這裡：
- pre-commit
  1. 不能 commit .env（.env.example 可以）、data/ 底下除三份分類表以外的檔案。
  2. master 只收排程產出的 docs/（11/04：在 master 改程式，被排程一起推上網）。
     發佈用的 `git merge dev` 不經過 pre-commit，不受影響。
  3. debug-tasks.md、bug-reports.md 只能往最下面加（09/02：交接插到最上面，好幾天沒人驗）。
     合併中（MERGE_HEAD）不檢查：兩邊各自 append，合起來本來就不是單純接在後面。
  4. debug-tasks.md 新加的交接要有「實際產出」（2026-12-06：收盤摘要單元測試全過，用真 DB 組一次才看到 ETF 沒名字、
     成交值少乘 1000、倍數用詞錯）。只改文件／流程的交接寫「實際產出：無（只改文件）」。
  5. bug-reports.md 新加的報告，實證五格（拿什麼比／比了幾筆／差幾筆／實際數字／故意放錯）都要填（2026-12-30 Cody：
     別拿編譯、log 敷衍，要有實證證明沒錯才算數）。只改文件的寫「實證：無（只改文件）」。
- pre-push：dev、debug、laptop-debug 不能 push（未驗證的程式不進 public repo）。

安裝（每台電腦一次，三個 worktree 共用）：git config core.hooksPath githooks
真的要破例：commit／push 加 --no-verify，並告訴 Cody 為什麼。
"""
from __future__ import annotations  # Mac 內建 python3 是 3.9，`str | None` 要延後解析

import re
import subprocess
import sys
from pathlib import PurePosixPath

APPEND_ONLY = ("debug-tasks.md", "bug-reports.md")
CLASSIFICATION_FILES = {"data/stock_universe.csv", "data/sector_overrides.csv", "data/sector_secondary.csv"}
NO_PUSH_BRANCHES = {"dev", "debug", "laptop-debug"}
BYPASS_HINT = "真的要破例：加 --no-verify，並告訴 Cody 為什麼。"


def _git(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", *args], capture_output=True)


def forbidden_paths(paths: list[str]) -> list[str]:
    bad = []
    for p in paths:
        name = PurePosixPath(p).name
        if (p.startswith("data/") and p not in CLASSIFICATION_FILES) or (name.startswith(".env") and name != ".env.example"):
            bad.append(p)
    return bad


def master_non_docs(branch: str | None, paths: list[str]) -> list[str]:
    if branch != "master":
        return []
    return [p for p in paths if not p.startswith("docs/")]


def is_append_only(old: str | None, new: str | None) -> bool:
    if old is None:
        return True
    if new is None:
        return False
    return new.replace("\r\n", "\n").startswith(old.replace("\r\n", "\n"))


LIVE_OUTPUT = "實際產出"


def _added_sections(old: str | None, new: str | None) -> list[str]:
    """append 檔這次新加的段落（`## [` 開頭，不含這四個字元本身）。"""
    if new is None:
        return []
    added = new.replace("\r\n", "\n")[len((old or "").replace("\r\n", "\n")):]
    return ("\n" + added).split("\n## [")[1:]


def handoffs_missing_live_output(old: str | None, new: str | None) -> list[str]:
    """debug-tasks.md 這次新加的交接裡沒寫「實際產出」的標題。"""
    return ["## [" + s.splitlines()[0] for s in _added_sections(old, new) if LIVE_OUTPUT not in s]


# 實證欄位：正面表列、每格都要填（12-30 第一版用黑名單擋「pytest／log」字眼，換個說法就繞過，還誤擋真的有比對的）
_KINDS = ("官方資料", "另外算", "正式資料複本", "線上頁面", "實際操作")
EVIDENCE_FIELDS = {
    "拿什麼比": (re.compile("|".join(_KINDS)), "要寫明是" + "／".join(_KINDS) + "哪一種"),
    "比了幾筆": (re.compile(r"[1-9]"), "要有數字，不能是 0"),
    "差幾筆": (re.compile(r"\d"), "要有數字，沒差寫 0"),
    "實際數字": (re.compile(r"\d"), "至少一個實際的值"),
    "故意放錯": (re.compile(r"^(?!\s*(?:無|沒有|未做)\s*(?:→|->)).*\S.*(?:→|->)\s*\S"), "寫成「放了什麼 → 結果」"),
}
DOCS_ONLY = re.compile(r"^(?:[-*]\s+)?實證[：:]\s*無[（(]只改文件[）)]$", re.MULTILINE)
_FIELD_LINE = re.compile(r"^(?:[-*]\s+|\d+[.、]\s*)?(" + "|".join(EVIDENCE_FIELDS) + r")[^：:]*[：:](.*)$")
_REPORT_TITLE = re.compile(r"^#{1,6}\s*(?:\[?\s*20\d\d-\d\d-\d\d\s*\]?\s*)?(?:筆電)?報告")
# 沒驗就老實寫「未驗（原因）」，不逼人硬湊數字；但有未驗的格子就不能下「通過」的結論
_UNVERIFIED = re.compile(r"^\s*未驗\s*[（(]\s*[^\s（()）]")
_PASSED = re.compile(r"^[ \t]*(?:[-*]\s+\[[xX]\]\s*可以繼續|最終結論[：:]\s*通過)", re.MULTILINE)


_COUNT = re.compile(
    r"\s*([0-9]{1,3}(?:,[0-9]{3})+|[0-9]+)\s*"
    r"[筆檔項頁列組次個件家天日欄種條張]?\s*(?:（.*）|\(.*\))?\s*"
)
_DETECTED = re.compile(r"\s*(?:有抓到|成功攔截|核對有報)(?:[，,。；;、\s]|$)")


def _missing_fields(section: str) -> list[str]:
    fields = [m.groups() for line in section.splitlines()
              if (m := _FIELD_LINE.match(line.strip().replace("**", "")))]
    if not fields and DOCS_ONLY.search(section):
        return []
    done, unverified = set(), set()
    seen_counts = set()
    counts = {}
    problems = []
    passed = _PASSED.search(section.replace("**", ""))
    for name, value in fields:
        if name in ("比了幾筆", "差幾筆"):
            if name in seen_counts:
                problems.append(f"{name}重複，請合計後填一次")
                continue
            seen_counts.add(name)
        if _UNVERIFIED.match(value):
            unverified.add(name)
        elif EVIDENCE_FIELDS[name][0].search(value):
            if name in ("比了幾筆", "差幾筆"):
                count = _COUNT.fullmatch(value)
                if not count:
                    problems.append(f"{name}請填單一非負整數，例如 1,975 筆（補充放括號）")
                else:
                    try:
                        counts[name] = int(count[1].replace(",", ""))
                    except ValueError:
                        problems.append(f"{name}數字過長，請確認筆數")
            if name == "故意放錯" and passed:
                result = re.split(r"→|->", value, maxsplit=1)[1]
                if not _DETECTED.match(result):
                    problems.append("故意放錯後確實攔截才可通過，請寫「改動 → 有抓到，具體結果」，漏抓請選需要修改")
            done.add(name)
    if "比了幾筆" in counts and not counts["比了幾筆"]:
        problems.append("比了幾筆必須大於 0")
    if len(counts) == 2 and counts["差幾筆"] > counts["比了幾筆"]:
        problems.append("差幾筆不能超過比了幾筆")
    bad = [f"{name}（{hint}；沒驗就寫「未驗（原因）」）" for name, (_, hint) in EVIDENCE_FIELDS.items()
           if name not in done | unverified]
    if (left := [n for n in EVIDENCE_FIELDS if n in unverified]) and passed:
        bad.append(f"{'、'.join(left)}還沒驗，結論不能是通過／可以繼續")
    return bad + problems


def reports_missing_evidence(old: str | None, new: str | None) -> list[str]:
    """bug-reports.md 這次新加的報告裡，實證欄位沒填齊的標題＋缺哪幾格。"""
    return [f"## [{s.splitlines()[0]}｜缺：{'、'.join(bad)}" for s in _added_sections(old, new) if (bad := _missing_fields(s))]


def malformed_report_titles(old: str | None, new: str | None) -> list[str]:
    """這次新加的內容不是以「## [日期]」開頭、或有報告標題沒照格式：認不出是報告就檢查不到，一律擋。"""
    if new is None:
        return []
    added = new.replace("\r\n", "\n")[len((old or "").replace("\r\n", "\n")):]
    lines = [ln for ln in added.splitlines() if ln.strip()]
    return [ln for n, ln in enumerate(lines)
            if not ln.startswith("## [") and (n == 0 or _REPORT_TITLE.match(ln))]


def pushed_protected_branches(stdin_lines: list[str]) -> list[str]:
    # pre-push 的 stdin 每行：<local ref> <local sha> <remote ref> <remote sha>
    # 兩邊都看：`push origin debug:master` 是把沒驗過的 debug 推進 master，一樣要擋
    bad = []
    for line in stdin_lines:
        parts = line.split()
        if len(parts) != 4:
            continue
        for ref in (parts[0], parts[2]):
            if ref.removeprefix("refs/heads/") in NO_PUSH_BRANCHES:
                bad.append(ref.removeprefix("refs/heads/"))
    return bad


def _show(spec: str) -> str | None:
    r = _git("show", spec)
    return r.stdout.decode("utf-8", errors="replace") if r.returncode == 0 else None


def pre_commit() -> int:
    r = _git("symbolic-ref", "--short", "-q", "HEAD")
    branch = r.stdout.decode().strip() or None
    # -z：中文／含空白的檔名不會被 quotePath 包成 "docs/\344..."（不然 master 的 docs/中文.html 被誤擋、data/中文.csv 被放過）
    out = _git("diff", "--cached", "--name-only", "-z", "--diff-filter=ACMRD").stdout.decode("utf-8")
    paths = [p for p in out.split("\0") if p]
    errors = []
    if bad := forbidden_paths(paths):
        errors.append("❌ 不能 commit 機敏檔或資料：" + "、".join(bad))
        errors.append("   → `git restore --staged <檔案>` 拿掉；.env 跟 data/（三份分類表除外）只留在本機。")
    if bad := master_non_docs(branch, paths):
        errors.append("❌ master 資料夾只收排程產出的 docs/，這些不是：" + "、".join(bad))
        errors.append("   → 程式改在 ../tw-sector-tracker-dev（dev），Debugger ✅ 後照「發佈到 master」merge 進來。")
    if _git("rev-parse", "-q", "--verify", "MERGE_HEAD").returncode != 0:
        for name in APPEND_ONLY:
            if name in paths and not is_append_only(_show(f"HEAD:{name}"), _show(f":{name}")):
                errors.append(f"❌ {name} 只能往檔案最下面加，這次改到了既有內容（或刪掉了檔案）。")
                errors.append(f"   → `git diff --cached {name}` 看改了哪裡，把新段落移到最後面。")
        if "debug-tasks.md" in paths and (bad := handoffs_missing_live_output(_show("HEAD:debug-tasks.md"),
                                                                             _show(":debug-tasks.md"))):
            errors.append("❌ 交接沒寫「實際產出」：" + "、".join(bad))
            errors.append("   → 用 master 真的 DB／網站跑一次，把實際的訊息或頁面重點貼進交接（只改文件就寫「實際產出：無（只改文件）」）。")
        if "bug-reports.md" in paths:
            old, new = _show("HEAD:bug-reports.md"), _show(":bug-reports.md")
            if bad := malformed_report_titles(old, new):
                errors.append("❌ 報告標題要寫成「## [YYYY-MM-DD] 報告 - 任務名稱」，這些不是：" + "、".join(bad))
            if bad := reports_missing_evidence(old, new):
                errors.append("❌ 報告沒有實證：\n   " + "\n   ".join(bad))
                errors.append("   → 照 CLAUDE-debugger.md 範本填滿「### 實證」五格。pytest／編譯／log 沒報錯不算"
                              "（只改文件就寫「實證：無（只改文件）」）。")
    if errors:
        print("\n".join(errors + [BYPASS_HINT]))
        return 1
    return 0


def pre_push(stdin_lines: list[str]) -> int:
    if bad := pushed_protected_branches(stdin_lines):
        print("❌ 這些分支不 push：" + "、".join(sorted(set(bad))))
        print("   → dev／debug 只在本機；發佈是在 master 資料夾 merge dev 後 push master。筆電只 push laptop。")
        print(BYPASS_HINT)
        return 1
    return 0


def main(argv: list[str]) -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    if argv[1:2] == ["pre-commit"]:
        return pre_commit()
    if argv[1:2] == ["pre-push"]:
        return pre_push(sys.stdin.read().splitlines())
    print("用法：python scripts/git_guard.py pre-commit|pre-push")
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
