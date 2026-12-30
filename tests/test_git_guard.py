import ast
import subprocess
from pathlib import Path

import pytest

from scripts.git_guard import (
    forbidden_paths, handoffs_missing_live_output, is_append_only, master_non_docs, pre_commit, pre_push,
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


REAL_EVIDENCE = "### 實證\n- 官方收盤 vs 正式檔：1,975 檔，0 檔不同；2330 都是 2140\n"


@pytest.mark.parametrize("body,ok", [
    (REAL_EVIDENCE, True),
    ("### 實證（真資料）\n- 全套 pytest：2073 passed\n- 手算 3040 近 10 日 −17.8%，頁面相同\n", True),
    ("實證：無（只改文件）\n", True),
    ("### ✅ 驗證通過\n- 都正常\n", False),                                        # 沒寫
    ("### 實證\n\n### 結論\n- 官方比對 100 檔\n", False),                          # 標題底下是空的
    ("### 實證\n- 全套 pytest：2073 passed, 1 skipped\n- 編譯通過\n- run.log 沒有錯誤\n", False),
    ("### 實證\n- py_compile OK\n- 結束碼 0\n- 沒報錯\n", False),
    ("### ✅ 驗證通過\n- 這次沒有附實證：之後補\n", False),                          # 內文提到不算
])
def test_reports_missing_evidence(body, ok):
    """2026-12-30 Cody：別拿編譯、log 敷衍，要有實證證明沒錯才算數。"""
    old = "## [1] 舊報告\n"
    assert reports_missing_evidence(old, old + "\n## [2] 報告 - 新的\n\n" + body) == ([] if ok else ["## [2] 報告 - 新的"])


def test_pre_commit_blocks_report_without_evidence(repo, capsys):
    _stage(repo, "bug-reports.md", "## [2] 報告 - 新的\n\n### ✅ 驗證通過\n- 全套 pytest 通過\n")
    assert pre_commit() == 1
    assert "報告沒有實證：## [2] 報告 - 新的" in capsys.readouterr().out
    _stage(repo, "bug-reports.md", "## [2] 報告 - 新的\n\n" + REAL_EVIDENCE)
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
