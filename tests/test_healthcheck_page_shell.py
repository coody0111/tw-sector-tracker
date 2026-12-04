"""healthcheck 頁首版本：驗收看上線的實際檔案（2026-12-05 Cody）。"""
from pathlib import Path

from export.ui_theme import render_topbar
from scripts.healthcheck import check_page_shell


def test_page_shell_warns_on_stale_pages_and_passes_when_current(tmp_path: Path):
    docs = tmp_path / "docs"
    (docs / "weekly").mkdir(parents=True)
    (docs / "index.html").write_text(render_topbar("族群總覽", "index.html"), encoding="utf-8")
    assert check_page_shell(docs)["status"] == "ok"
    (docs / "weekly" / "2026-11-27.html").write_text('<header class="ui-topbar"><h1 class="ui-title">x</h1></header>',
                                                     encoding="utf-8")
    r = check_page_shell(docs)
    assert r["status"] == "warn" and "weekly" in r["detail"] and "refresh_page_shell" in r["next_step"]
    assert check_page_shell(tmp_path / "none")["status"] == "ok"
