"""頁首換新（2026-12-05 Cody：12/01 修好頁首，每週籌碼頁跟歷史存檔沒重產，一直是舊的）。"""
from pathlib import Path

from export.page_shell import page_version, refresh_pages, refresh_shell, stale_pages
from export.report_styles import PAGE_CSS as REPORT_CSS
from export.ui_theme import CSS_END, CSS_START, SHARED_CSS, UI_VERSION, render_topbar

OLD_CSS = ":root{--ui-bg:#080B12}\n.ui-topbar{padding:0}"
OLD_HEADER = ('<header class="ui-topbar"><div class="ui-topbar-inner"><div class="ui-brand"><span class="ui-kicker">TW SECTOR TRACKER</span>'
              '<h1 class="ui-title">每週籌碼</h1></div><div class="ui-date"><strong>收盤快照</strong><span>2026-11-27（週五）｜更新 11/28 20:35</span></div>'
              '<nav class="ui-nav" aria-label="主要功能"><a class="ui-nav-link active" href="weekly.html" aria-current="page">每週籌碼</a></nav>'
              '</div></header><script>(function(){})();</script>')
BODY = "<main><p>大戶增加 507 檔</p><script>var keep=1;</script></main>"


def _page(css: str, header: str) -> str:
    return f"<html><head><style>{css}.page{{color:red}}</style></head><body>{header}{BODY}</body></html>"


def test_topbar_carries_version_and_css_has_markers():
    assert f'data-ui="{UI_VERSION}"' in render_topbar("每週籌碼", "weekly.html", "2026-11-27")
    assert SHARED_CSS.startswith(CSS_START) and SHARED_CSS.endswith(CSS_END)


def test_legacy_page_gets_new_shell_and_keeps_content():
    """沒有標記的舊頁：用歷史版本樣式比對後整段換掉；頁名、日期、所在頁照原頁，內容不動。"""
    new = refresh_shell(_page(OLD_CSS, OLD_HEADER), legacy_css=(OLD_CSS,))
    assert new is not None and page_version(new) == UI_VERSION
    assert SHARED_CSS in new and OLD_CSS not in new and ".page{color:red}" in new
    assert "<h1 class=\"ui-title\">每週籌碼</h1>" in new and "更新 11/28 20:35" in new
    # 每週籌碼 2026-12-06 併進每日報告、導覽拿掉：舊週報頁換新後導覽也沒有它，其他頁照常
    assert 'href="weekly.html"' not in new and 'href="index.html"' in new and 'href="report.html"' in new
    assert new.endswith(f"{BODY}</body></html>") and refresh_shell(new) == new      # 再換一次不變


def test_marked_page_refreshes_without_history_and_unknown_css_is_reported():
    marked = _page(CSS_START + "old" + CSS_END, OLD_HEADER)
    assert SHARED_CSS in refresh_shell(marked)
    assert refresh_shell(_page(OLD_CSS, OLD_HEADER)) is None                    # 認不出舊樣式：不亂改
    assert refresh_shell("<html><body>no header</body></html>", (OLD_CSS,)) is None


def test_refresh_pages_covers_archives_and_reports_failures(tmp_path: Path):
    docs = tmp_path / "docs"
    (docs / "weekly").mkdir(parents=True)
    (docs / "reports").mkdir()
    (docs / "weekly.html").write_text(_page(CSS_START + "x" + CSS_END, OLD_HEADER), encoding="utf-8")
    (docs / "weekly" / "2026-11-27.html").write_text(_page(OLD_CSS, OLD_HEADER), encoding="utf-8")
    (docs / "reports" / "2026-11-02.html").write_text(_page(":root{--other}", OLD_HEADER), encoding="utf-8")
    (docs / "heat.html").write_text("<html>沒有共用頁首</html>", encoding="utf-8")
    assert len(stale_pages(docs)) == 3
    done, failed = refresh_pages(docs, (OLD_CSS,))
    assert len(done) == 2 and [p.name for p in failed] == ["2026-11-02.html"]
    assert [p.name for p in stale_pages(docs)] == ["2026-11-02.html"]


def test_push_html_refreshes_shell_before_git_add():
    import inspect
    import main
    src = inspect.getsource(main._push_html)
    assert src.index("refresh_pages()") < src.index('subprocess.run(["git", "add"]')


def test_refresh_pages_installs_new_nav_on_archives(tmp_path):
    files = [("reports/2026-11-02.html", "report.html"), ("weekly/2026-11-06.html", "weekly.html")]
    for suffix, active in files:
        path = tmp_path / suffix
        path.parent.mkdir(exist_ok=True)
        path.write_text(_page(CSS_START + "x" + CSS_END, OLD_HEADER.replace("weekly.html", active)), encoding="utf-8")
    done, failed = refresh_pages(tmp_path)
    assert done == [tmp_path / suffix for suffix, _ in files] and not failed
    for path, (_, active) in zip(done, files):
        html = path.read_text(encoding="utf-8")   # Windows 預設編碼不是 UTF-8
        assert page_version(html) == UI_VERSION
        assert 'class="ui-tools-menu"' in html
        assert 'data-root="../"' in html
        if active == "weekly.html":       # 每週籌碼 12/06 併進每日報告，導覽已沒有它
            assert 'href="../weekly.html"' not in html
        else:
            assert f'href="../{active}" aria-current="page"' in html
        assert BODY in html


def test_refresh_archive_respects_existing_html_base(tmp_path):
    archive = tmp_path / "weekly" / "2026-11-06.html"
    archive.parent.mkdir()
    archive.write_text(_page(CSS_START + "x" + CSS_END, OLD_HEADER).replace('<head>', '<head><base href="../">'), encoding="utf-8")
    assert refresh_pages(tmp_path) == ([archive], [])
    html = archive.read_text(encoding="utf-8")
    assert '<base href="../">' in html and 'data-root=""' in html
    # 舊週報的頁首採相同相對路徑，工具選單連往每日報告。
    assert 'href="index.html"' in html and 'href="../index.html"' not in html


def test_refresh_replaces_report_styles_and_keeps_archive_body(tmp_path):
    old_report_styles = "\n.rp{max-width:980px;margin:0 auto}.tone.bull{color:var(--ui-up)}\n"
    body = '<main><select id="day"><option selected>2026-11-27</option></select></main><script>var keep=1;</script>'
    no_active = render_topbar("每週籌碼", "weekly.html", "2026-11-27").replace(UI_VERSION, "old", 1)
    marked = REPORT_CSS.replace("max-width:980px", "max-width:890px", 1)
    for name, styles, header in (
        ("weekly/2026-11-27.html", old_report_styles, no_active),
        ("reports/2026-11-27.html", old_report_styles, OLD_HEADER.replace("weekly.html", "report.html")),
        ("reports/2026-11-28.html", marked, OLD_HEADER.replace("weekly.html", "report.html")),
    ):
        path = tmp_path / name
        path.parent.mkdir(exist_ok=True)
        path.write_text(f'<style>{CSS_START}old{CSS_END}{styles}</style>{header}{body}', encoding="utf-8")
    redirect = '<meta http-equiv="refresh" content="0;url=reports/2026-11-28.html#weekly">'
    (tmp_path / "weekly.html").write_text(redirect, encoding="utf-8")

    done, failed = refresh_pages(tmp_path)

    assert len(done) == 3 and not failed
    for path in done:
        html = path.read_text(encoding="utf-8")
        assert f'<style>{SHARED_CSS}{REPORT_CSS}</style>' in html
        assert html.endswith(body)
        assert page_version(html) == UI_VERSION
    assert refresh_pages(tmp_path) == ([], [])
    assert (tmp_path / "weekly.html").read_text(encoding="utf-8") == redirect
