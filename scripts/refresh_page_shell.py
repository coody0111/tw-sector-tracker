"""把 docs/ 底下頁首不是最新版的頁面換新（含 12/05 以前、樣式沒有標記的頁面）。

舊頁面的共用樣式沒有起訖標記，用 git 歷史裡每一版 export/ui_theme.py 的 SHARED_CSS 逐一比對，完全相同才換。
只改頁首與共用樣式，內容不動。用法（master 資料夾）：python scripts/refresh_page_shell.py [--dry-run] [--docs <資料夾>]
"""
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from export.page_shell import refresh_pages, refresh_shell, stale_pages  # noqa: E402


def legacy_css() -> tuple:
    revs = subprocess.run(["git", "-C", str(ROOT), "log", "--format=%H", "--", "export/ui_theme.py"],
                          capture_output=True, text=True, check=True).stdout.split()
    out = []
    for rev in revs:
        src = subprocess.run(["git", "-C", str(ROOT), "show", f"{rev}:export/ui_theme.py"],
                             capture_output=True, text=True, encoding="utf-8", check=True).stdout
        ns: dict = {}
        try:
            exec(compile(src, f"ui_theme@{rev[:8]}", "exec"), ns)
        except Exception:
            continue
        css = ns.get("SHARED_CSS")
        if isinstance(css, str) and css not in out:
            out.append(css)
    return tuple(out)


def main(argv: list[str]) -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    docs = Path(argv[argv.index("--docs") + 1]) if "--docs" in argv else ROOT / "docs"
    css = legacy_css()
    if "--dry-run" in argv:
        pages = stale_pages(docs)
        bad = [p for p in pages if refresh_shell(p.read_text(encoding="utf-8"), css) is None]
        print(f"要換 {len(pages)} 頁，換不了 {len(bad)} 頁：{[str(p.relative_to(docs)) for p in bad]}")
        return 1 if bad else 0
    done, failed = refresh_pages(docs, css)
    print(f"換好 {len(done)} 頁，換不了 {len(failed)} 頁：{[str(p.relative_to(docs)) for p in failed]}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
