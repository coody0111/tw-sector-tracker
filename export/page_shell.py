"""已經產好的頁面換成最新的共用頁首與樣式（2026-12-05 Cody：「錯誤的執行不要一直再犯」）。

12/01 修好頁首高度（ui_theme 加 border-box），但每週籌碼頁一週才產一次、docs/reports／docs/weekly 的歷史存檔
產完就不再動，結果每週籌碼頁跟 26 份存檔一直是 72px 的舊頁首。這裡在每次推網頁前把頁首版本（<header data-ui>）
不是最新的頁面換新：<style> 裡 CSS_START～CSS_END 之間換成目前的 SHARED_CSS，頁首照原頁的頁名／日期／所在頁重產。
報告頁另外換共用報告樣式，保留原始正文及日期選單。12/05 以前產的頁沒有標記，要用 scripts/refresh_page_shell.py 帶 git 歷史版本的樣式換一次。
"""
import logging
import re
from pathlib import Path

from export import report_styles
from export.ui_theme import CSS_END, CSS_START, SHARED_CSS, UI_VERSION, topbar_html

logger = logging.getLogger(__name__)

PAGE_GLOBS = ("*.html", "reports/*.html", "weekly/*.html")
DOCS_DIR = Path("docs")   # 呼叫時才讀；測試在 conftest 改成暫存資料夾，免得改到工作目錄的 docs/
_HEADER = re.compile(r'<header class="ui-topbar"[^>]*>.*?</header><script>.*?</script>', re.S)
_MARKED_CSS = re.compile(re.escape(CSS_START) + r".*?" + re.escape(CSS_END), re.S)
_MARKED_REPORT_CSS = re.compile(
    re.escape(report_styles.CSS_START) + r".*?" + re.escape(report_styles.CSS_END), re.S)
# 舊存檔在共用頁首樣式之後只有這一段報告樣式。
_LEGACY_REPORT_CSS = re.compile(rf"(?<={re.escape(CSS_END)})\s*\.rp\{{max-width:980px;[^<]*?(?=</style>)")
_VERSION = re.compile(r'<header class="ui-topbar"(?: data-ui="([^"]*)")?')


def page_version(html: str) -> str | None:
    """頁首版本；沒有共用頁首回 None，舊頁首（還沒有 data-ui）回空字串。"""
    m = _VERSION.search(html)
    return None if m is None else m.group(1) or ""


def refresh_shell(html: str, legacy_css: tuple = (), root: str | None = None) -> str | None:
    """換成最新頁首與共用樣式；認不出舊樣式（沒標記、也不是 legacy_css 任一版）或找不到頁首回 None。"""
    if not _HEADER.search(html):
        return None
    if _MARKED_CSS.search(html):
        html = _MARKED_CSS.sub(lambda _: SHARED_CSS, html, count=1)
    else:
        old = next((c for c in sorted(legacy_css, key=len, reverse=True) if c and c in html), None)
        if old is None:
            return None
        html = html.replace(old, SHARED_CSS, 1)
    if _MARKED_REPORT_CSS.search(html):
        html = _MARKED_REPORT_CSS.sub(lambda _: report_styles.PAGE_CSS, html, count=1)
    else:
        html = _LEGACY_REPORT_CSS.sub(lambda _: report_styles.PAGE_CSS, html, count=1)
    header = _HEADER.search(html).group(0)
    title = re.search(r'<h1 class="ui-title">(.*?)</h1>', header, re.S)
    active = re.search(r'<a (?:class="ui-nav-link active"|role="menuitem") href="([^"]+)" aria-current="page"', header)
    active_page = active.group(1).rsplit("/", 1)[-1] if active else ""
    date = re.search(r'<div class="ui-date">.*?</div>', header, re.S)
    if root is None:
        previous_root = re.search(r'<div class="ui-search-box"[^>]* data-root="((?:\.\./)*)"', header)
        root = previous_root.group(1) if previous_root else ""
    if re.search(r'<base\s+[^>]*href\s*=', html, re.I):
        root = ""
    new = topbar_html(title.group(1) if title else "", active_page,
                      date.group(0) if date else '<div class="ui-date"></div>', root=root)
    return _HEADER.sub(lambda _: new, html, count=1)


def stale_pages(docs: Path) -> list[Path]:
    """有共用頁首、但版本不是目前 UI_VERSION 的頁面。"""
    out = []
    for pattern in PAGE_GLOBS:
        for p in sorted(Path(docs).glob(pattern)):
            v = page_version(p.read_text(encoding="utf-8"))
            if v is not None and v != UI_VERSION:
                out.append(p)
    return out


def refresh_pages(docs: Path | None = None, legacy_css: tuple = ()) -> tuple[list[Path], list[Path]]:
    """把版本不是最新的頁面換新（docs 預設 DOCS_DIR），回傳 (換好的, 換不了的)。換不了的記 warning，healthcheck 也會列出來。"""
    docs = DOCS_DIR if docs is None else docs
    done, failed = [], []
    for p in stale_pages(docs):
        root = "../" * len(p.relative_to(docs).parts[:-1])
        new = refresh_shell(p.read_text(encoding="utf-8"), legacy_css, root=root)
        if new is None:
            failed.append(p)
            continue
        p.write_text(new, encoding="utf-8")
        done.append(p)
    if failed:
        logger.warning("頁首換不了新版（認不出舊樣式）：%s；跑 python scripts/refresh_page_shell.py",
                       "、".join(str(p) for p in failed))
    return done, failed
