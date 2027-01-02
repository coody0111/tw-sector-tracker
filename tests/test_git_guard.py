import ast
import subprocess
from pathlib import Path

import pytest

from scripts.git_guard import (
    EVIDENCE_FIELDS, forbidden_paths, handoffs_missing_live_output, is_append_only, malformed_report_titles,
    master_non_docs, pre_commit, pre_push,
    pushed_protected_branches, reports_missing_evidence,
)


ROOT = Path(__file__).resolve().parents[1]


def test_hooks_are_executable_in_git():
    hooks = ("githooks/pre-commit", "githooks/pre-push")
    listing = subprocess.check_output(["git", "ls-files", "-s", "--", *hooks], cwd=ROOT, text=True)
    entries = [line.split() for line in listing.splitlines()]
    assert sorted((path, mode, stage) for mode, _, stage, path in entries) == [
        (path, "100755", "0") for path in hooks
    ]


def test_git_guard_parses_on_python39():
    guard = ROOT / "scripts" / "git_guard.py"
    tree = ast.parse(guard.read_text(encoding="utf-8"), filename=str(guard), feature_version=(3, 9))
    assert any(
        isinstance(node, ast.ImportFrom) and node.module == "__future__"
        and any(imported.name == "annotations" for imported in node.names)
        for node in tree.body
    ), "Python 3.9 needs postponed evaluation of union type annotations"


def test_forbidden_paths_blocks_env_and_data_but_not_example():
    paths = [".env", "config/.env.local", ".env.example", "data/screener.db", "docs/data/x.json", "main.py"]
    assert forbidden_paths(paths) == [".env", "config/.env.local", "data/screener.db"]


def test_master_only_allows_docs():
    paths = ["docs/index.html", "docs/weekly/2026-11-20.html", "main.py", "debug-tasks.md"]
    assert master_non_docs("master", paths) == ["main.py", "debug-tasks.md"]
    assert master_non_docs("dev", paths) == []
    assert master_non_docs(None, paths) == []  # detached HEAD（rebase 中）不管


@pytest.mark.parametrize("old,new,ok", [
    (None, "## a\n", True),                     # 新檔
    ("## a\n", "## a\n## b\n", True),           # 接在後面
    ("## a\r\n", "## a\n## b\n", True),         # 只差換行符號
    ("## a\n", "## b\n## a\n", False),          # 插到最上面（09/02 的雷）
    ("## a\n- [ ] x\n", "## a\n- [x] x\n", False),  # 改到舊內容
    ("## a\n", None, False),                    # 刪檔
])
def test_is_append_only(old, new, ok):
    assert is_append_only(old, new) is ok


def test_pushed_protected_branches():
    z = "0" * 40
    lines = [
        f"refs/heads/master {z} refs/heads/master {z}",
        f"refs/heads/laptop {z} refs/heads/laptop {z}",
        f"refs/heads/dev {z} refs/heads/dev {z}",
        f"refs/heads/x {z} refs/heads/laptop-debug {z}",
    ]
    assert pushed_protected_branches(lines) == ["dev", "dev", "laptop-debug"]
    assert pre_push(lines) == 1
    assert pre_push(lines[:2]) == 0


def test_pushed_protected_branches_blocks_debug_into_master():
    z = "0" * 40
    assert pushed_protected_branches([f"refs/heads/debug {z} refs/heads/master {z}"]) == ["debug"]


# ---- pre_commit 整合：在 tmp 建真的 git repo ----

def _git(repo, *args):
    subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True)


@pytest.fixture
def repo(tmp_path, monkeypatch):
    _git(tmp_path, "init", "-q", "-b", "dev")
    _git(tmp_path, "config", "user.email", "t@t")
    _git(tmp_path, "config", "user.name", "t")
    (tmp_path / "debug-tasks.md").write_text("## [1] 舊交接\n", encoding="utf-8")
    _git(tmp_path, "add", ".")
    _git(tmp_path, "commit", "-q", "-m", "init")
    monkeypatch.chdir(tmp_path)
    return tmp_path


def _stage(repo, name, text):
    p = repo / name
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")
    _git(repo, "add", name)


def test_pre_commit_allows_append(repo):
    _stage(repo, "debug-tasks.md", "## [1] 舊交接\n\n## [2] 新交接\n- 實際產出：無（只改文件）\n")
    assert pre_commit() == 0


def test_handoffs_missing_live_output():
    old = "## [1] 舊交接\n"
    assert handoffs_missing_live_output(old, old + "\n## [2] 新交接\n### 改了什麼\n") == ["## [2] 新交接"]
    assert handoffs_missing_live_output(old, old + "\n## [2] 新交接\n- 實際產出（真 DB）：...\n") == []
    assert handoffs_missing_live_output(old, old + "補一行\n") == []          # 沒有新交接標題不管
    assert handoffs_missing_live_output(None, "## [1] a\n") == ["## [1] a"]


def test_pre_commit_blocks_handoff_without_live_output(repo, capsys):
    """2026-12-06：單元測試全過、用真資料組一次才看到三個錯；交接一定要附實際產出。"""
    _stage(repo, "debug-tasks.md", "## [1] 舊交接\n\n## [2] 新交接\n### 改了什麼\n")
    assert pre_commit() == 1
    assert "交接沒寫「實際產出」：## [2] 新交接" in capsys.readouterr().out


EVIDENCE = """### 實證
- 拿什麼比（官方資料／另外算／正式資料複本／線上頁面／實際操作）：官方資料，MI_INDEX 對正式資料複本
- 比了幾筆：1,975 檔
- 差幾筆：0
- 實際數字：2330 兩邊都是 2140
- 故意放錯：複本 2330 +20 改 +10 → 核對有報，結束碼 1，log 也有
"""


def _swap(name, value):
    return "\n".join(f"- {name}：{value}" if ln.startswith(f"- {name}") else ln for ln in EVIDENCE.splitlines())


@pytest.mark.parametrize("body", [
    EVIDENCE,
    EVIDENCE + "- 全套 pytest：2073 passed\n",
    EVIDENCE.replace("- 比了", "#### 細節\n1. 比了"),
    EVIDENCE.replace("- 差幾筆：", "**差幾筆**："),
    EVIDENCE.replace("→", "->"),
    EVIDENCE.replace("- 差幾筆", "### 2026-12-29 收盤比對\n- 差幾筆"),
    _swap("故意放錯", "未驗（這台沒有正式 DB）") + "\n### 結論\n- [x] 需要修改後再確認\n- [ ] 可以繼續下一個任務\n",
    "實證：無（只改文件）\n", "實證：無(只改文件)\n",
])
def test_report_with_evidence_passes(body):
    assert reports_missing_evidence("", "## [2] 報告 - 新的\n\n" + body) == []


@pytest.mark.parametrize("body", [
    "### ✅ 驗證通過\n- 都正常\n",
    "### 實證\n- 全套 pytest：2073 passed\n- 編譯通過\n- run.log 沒有錯誤\n",
    "### 實證\n- 全部測試通過\n- 測試 2073 項全過\n- 看過程式沒問題\n- build 成功\n",
    "### 實證\n```bash\npytest -q\n2073 passed\n```\n",
    "### 實證\n- 一切正常\n", "### 沒有實證\n", "實證：之後補\n", "實證：無\n",
    _swap("拿什麼比", "pytest"), _swap("拿什麼比", ""), _swap("比了幾筆", "很多"), _swap("差幾筆", "無"),
    _swap("實際數字", "正常"), _swap("故意放錯", "待補"), _swap("故意放錯", "改錯 →"),
    _swap("比了幾筆", "0 筆"), _swap("故意放錯", "無 → 無"), _swap("故意放錯", "未驗"), _swap("故意放錯", "未驗（）"),
    _swap("故意放錯", "未驗（沒有 DB）") + "\n### 結論\n- [x] 可以繼續下一個任務：🔴 0\n",
    "最終結論：通過\n" + _swap("差幾筆", "未驗（沒有 DB）"),
])
def test_report_without_real_evidence_is_blocked(body):
    """2026-12-30 Cody：別拿編譯、log 敷衍，要有實證證明沒錯才算數。"""
    assert reports_missing_evidence("", "## [2] 報告 - 新的\n\n" + body)


def test_debugger_template_is_blocked_until_filled():
    """範本原封不動貼上不能過；範本的欄位名稱要跟檢查一致。"""
    doc = (ROOT / "CLAUDE-debugger.md").read_text(encoding="utf-8")
    template = doc.split("## [YYYY-MM-DD] 報告 - 任務名稱", 1)[1].split("```", 1)[0]
    [msg] = reports_missing_evidence("", "## [YYYY-MM-DD] 報告 - 任務名稱" + template)
    for name in EVIDENCE_FIELDS:
        assert f"- {name}" in template and name in msg


@pytest.mark.parametrize("title,ok", [
    ("## [2026-12-30] 報告 - 新的", True), ("## 2026-12-30 報告 - 新的", False),
    ("### [2026-12-30] 報告 - 新的", False), ("補一行", False), ("## 報告 - 新的", False),
])
def test_unrecognised_report_title_is_blocked(title, ok):
    old = "## [1] 舊\n"
    assert (malformed_report_titles(old, old + "\n" + title + "\n" + EVIDENCE) == []) is ok
    both = old + "\n## [2026-12-29] 報告\n" + EVIDENCE + "\n### 2026-12-29 收盤比對\n## 報告 - 第二份\n"
    assert malformed_report_titles(old, both) == ["## 報告 - 第二份"]


def test_pre_commit_blocks_report_without_evidence(repo, capsys):
    _stage(repo, "bug-reports.md", "## [2] 報告 - 新的\n\n### ✅ 驗證通過\n- 全套 pytest 通過\n")
    assert pre_commit() == 1
    assert "## [2] 報告 - 新的｜缺：拿什麼比" in capsys.readouterr().out
    _stage(repo, "bug-reports.md", "### [2] 報告 - 新的\n\n" + EVIDENCE)
    assert pre_commit() == 1
    _stage(repo, "bug-reports.md", "## [2] 報告 - 新的\n\n" + EVIDENCE)
    assert pre_commit() == 0


def test_pre_commit_blocks_prepend(repo, capsys):
    _stage(repo, "debug-tasks.md", "## [2] 新交接\n\n## [1] 舊交接\n")
    assert pre_commit() == 1
    assert "debug-tasks.md 只能往檔案最下面加" in capsys.readouterr().out


def test_pre_commit_blocks_env_and_data(repo, capsys):
    _stage(repo, ".env", "TOKEN=x\n")
    _stage(repo, "data/a.csv", "x\n")
    assert pre_commit() == 1
    out = capsys.readouterr().out
    assert ".env" in out and "data/a.csv" in out


def test_pre_commit_master_only_docs(repo, capsys):
    _git(repo, "checkout", "-q", "-b", "master")
    _stage(repo, "docs/index.html", "<html></html>")
    assert pre_commit() == 0
    _stage(repo, "main.py", "print(1)\n")
    assert pre_commit() == 1
    assert "master 資料夾只收排程產出的 docs/" in capsys.readouterr().out


def test_pre_commit_chinese_filenames_not_quoted(repo, capsys):
    _git(repo, "checkout", "-q", "-b", "master")
    _stage(repo, "docs/週報 測試.html", "<html></html>")
    assert pre_commit() == 0
    _stage(repo, "data/中文.csv", "x\n")
    assert pre_commit() == 1
    assert "data/中文.csv" in capsys.readouterr().out


def test_pre_commit_skips_append_check_during_merge(repo):
    _stage(repo, "debug-tasks.md", "## [0] 另一邊\n## [1] 舊交接\n")
    head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=repo, capture_output=True, text=True).stdout.strip()
    # 直接寫檔（git merge 自己也是這樣）；新版 git 不准 update-ref 寫 MERGE_HEAD（CI 上的 ubuntu git 會擋）
    (repo / ".git" / "MERGE_HEAD").write_text(head + "\n", encoding="utf-8")
    assert pre_commit() == 0


def test_data_only_three_reviewed_sector_paths_are_allowed():
    allowed = ["data/stock_universe.csv", "data/sector_overrides.csv", "data/sector_secondary.csv"]
    blocked = ["data/stock_universe.csv.bak", "data/cache/sector_secondary.csv",
               "data/sector_overrides.CSV", "data/watchlist.csv", "data/.env", "data/screener.db"]
    assert forbidden_paths(allowed + blocked) == blocked


@pytest.mark.parametrize("count", ["1,976 筆", "-1", "1.5", "1,97", "0/1975"])
def test_invalid_difference_count(count):
    assert reports_missing_evidence("", "## [2] 報告\n" + _swap("差幾筆", count))


@pytest.mark.parametrize("decision", ["最終結論：通過", "- [x] 可以繼續下一個任務"])
@pytest.mark.parametrize("result", ["沒抓到", "沒報錯", "未攔截", "不知道", "沒抓到 → 有抓到"])
def test_passing_report_requires_detected_fault(decision, result):
    body = _swap("故意放錯", "改成 101 → " + result)
    assert reports_missing_evidence("", f"## [2] 報告\n{decision}\n{body}")


def test_evidence_outcome_and_counts_in_hook(repo):
    title = "## [2] 報告\n最終結論：通過\n"
    body = EVIDENCE.replace("1,975 檔", "1 筆").replace("核對有報，", "有抓到，")
    for text, expected in [
        (body.replace("差幾筆：0", "差幾筆：2"), 1),
        (body.replace("差幾筆：0", "差幾筆：1"), 0),
        (body.replace("有抓到", "沒抓到"), 1),
        (body, 0),
    ]:
        _stage(repo, "bug-reports.md", title + text)
        assert pre_commit() == expected
    _stage(repo, "bug-reports.md", title.replace("通過", "需要修改") + body.replace("有抓到", "沒抓到"))
    assert pre_commit() == 0


@pytest.mark.parametrize("body", [
    _swap("比了幾筆", "0（第 1 批）"),
    _swap("差幾筆", "2,000") + "\n實證：無（只改文件）",
    EVIDENCE + "- 差幾筆：1",
    EVIDENCE + "- 故意放錯：未驗（離線）\n最終結論：通過",
    _swap("故意放錯", "改成 101 -> 沒抓到") + "\n **最終結論：通過**",
])
def test_contradictory_evidence_is_blocked(body):
    assert reports_missing_evidence("", "## [2] 報告\n" + body)


def test_report_accepts_counts_with_notes_and_detected_fault():
    body = _swap("差幾筆", "0 筆（上市與上櫃）").replace("→ 核對有報", "-> 成功攔截")
    assert not reports_missing_evidence("", "## [2] 報告\n最終結論：通過\n" + body)


@pytest.mark.parametrize("decision", ["最終結論：通過", "- [x] 可以繼續下一個任務", "最終結論：需要修改"])
@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize("name, valid, extra", [
    ("比了幾筆", "1,000 筆", "0"),
    ("比了幾筆", "1,000 筆", ""),
    ("差幾筆", "0", "無"),
    ("差幾筆", "0", "未驗（缺資料）"),
])
def test_duplicate_count_rejected_before_validation(decision, reverse, name, valid, extra):
    first, second = (extra, valid) if reverse else (valid, extra)
    body = _swap(name, f"{first}\n- {name}：{second}")
    errors = reports_missing_evidence("", f"## [2] 報告\n{decision}\n{body}")
    assert any(f"{name}重複" in error for error in errors)
