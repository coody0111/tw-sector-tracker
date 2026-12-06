from datetime import date, datetime

import pandas as pd

from export.ui_theme import NAV_PAGES, SHARED_CSS, render_topbar


def test_topbar_matches_index_layout():
    """2026-10-26 Cody：各分頁頁首照族群績效（index.html）：TW SECTOR TRACKER 小字＋頁名、日期靠右、導覽。"""
    html = render_topbar("個股推薦", "recommend.html", "2026-10-22", generated_at=datetime(2026, 10, 22, 15, 1))
    assert '<span class="ui-kicker">TW SECTOR TRACKER</span><h1 class="ui-title">個股推薦</h1>' in html
    assert html.index('class="ui-date"') < html.index('class="ui-nav"')
    # 右上跟 index.html 同格式：第一行狀態、第二行日期（週幾）時間
    assert '<div class="ui-date"><strong>收盤快照</strong><span>2026-10-22（週四）｜更新 10/22 15:01</span></div>' in html
    for href, label in NAV_PAGES:
        assert f'href="{href}"' in html and label in html
    assert "margin-left:auto" in SHARED_CSS.split(".ui-date{", 1)[1].split("}", 1)[0] and "--ui-serif" in SHARED_CSS   # 日期靠右


def test_watchlist_uses_shared_topbar_with_all_pages(tmp_path):
    from export.watchlist_generator import generate
    out = tmp_path / "w.html"
    generate(date(2026, 10, 22), pd.DataFrame([{"stock_id": "2330", "stock_name": "台積電", "meta_sector": "晶圓"}]),
             pd.DataFrame(), output_path=str(out))
    html = out.read_text(encoding="utf-8")
    assert 'class="ui-topbar"' in html and 'href="watchlist.html" aria-current="page"' in html
    assert 'href="recommend.html"' in html and ">族群總覽</a>" not in html   # 舊頁首的連結文字；空清單提示裡的「族群總覽」不算


def test_topbar_min_height_matches_index():
    """index.html 頁首＝上下 padding 10＋按鈕 32＝52（＋1px 底線）；共用頁首最低高度也要 52，不能比它高（2026-10-26 量到 57 vs 53）。"""
    assert "--ui-topbar-h:52px" in SHARED_CSS


def test_intraday_label_matches_index():
    html = render_topbar("籌碼分析", "chips.html", date(2026, 10, 27), "intraday", generated_at=datetime(2026, 10, 27, 10, 30))
    assert "<strong>盤中資料，尚未收盤確認</strong><span>2026-10-27（週二）｜更新 10/27 10:30</span>" in html


def test_all_pages_pass_data_mode_from_main():
    import inspect
    import main
    src = inspect.getsource(main.run)
    assert src.count('data_mode="intraday" if realtime else "close"') >= 4   # 籌碼、形態、逆轟、自選股


def test_index_header_uses_same_update_stamp():
    import inspect
    from export import index_generator
    src = inspect.getsource(index_generator.generate)
    # 2026-11-30 起族群頁直接用共用頁首，日期與「｜更新」字樣由 format_data_date 產生，不會再跟其他頁分岔
    assert "render_topbar(" in src and "｜更新" not in src


def test_heat_page_merged_into_index_not_in_nav():
    assert "heat.html" not in [h for h, _ in NAV_PAGES]          # 2026-11-02 熱度整合進族群績效


def test_topbar_is_border_box_on_every_page():
    """沒有全域 box-sizing reset 的頁面（report／weekly）按鈕會從 32px 變 44px、頁首 72px（2026-11-30 Cody）。
    頁首自己帶 border-box，不靠各頁的 reset。"""
    assert ".ui-topbar,.ui-topbar *,.ui-topbar *::before,.ui-topbar *::after{box-sizing:border-box}" in SHARED_CSS


# ── 全站表格自動排序（2026-12-03 Cody：「只要有欄位都要做好排序」，選「所有表格」）──────────────
# 要關掉某張表的排序：加 data-nosort，並在這裡登記理由。沒登記就加 data-nosort → 測試會擋。
NOSORT_ALLOWED: dict = {
    # 左右並排的「增加｜減少」對照表（融資、族群大戶）：一列是兩份名單各一名，點排序會打亂另一半（2026-12-05 Cody 選 A）
    "weekly_chips_generator.py": "左右並排對照表",
}

# weekly_chips_generator 2026-12-06 起只產每日報告裡的段落，不是獨立頁面
PAGE_GENERATORS = ("index_generator", "chips_generator", "patterns_generator", "momentum_generator",
                   "recommend_generator", "watchlist_generator", "report_generator")


def test_every_page_loads_sortable_tables_via_topbar():
    """每一頁都用 render_topbar，而它會帶上 SORTABLE_TABLE_JS——新頁面只要用共用頁首就自動有排序。"""
    import importlib
    import inspect
    from export.ui_theme import SORTABLE_TABLE_JS
    assert SORTABLE_TABLE_JS in render_topbar("x", "index.html", "2026-12-03")
    for name in PAGE_GENERATORS:
        src = inspect.getsource(importlib.import_module(f"export.{name}"))
        assert "render_topbar(" in src, f"{name} 沒用共用頁首，表格不會自動排序"


def test_nosort_only_with_registered_reason():
    from pathlib import Path
    used = sorted({p.name for p in Path("export").glob("*.py") if "data-nosort" in p.read_text(encoding="utf-8")
                   and p.name != "ui_theme.py"})
    assert used == sorted(NOSORT_ALLOWED), f"data-nosort 要登記在 NOSORT_ALLOWED（寫理由）：{used}"


def test_sortable_cell_values_parse_like_the_pages():
    """數字欄要讀得懂頁面上的格式；族群名稱、股號＋名稱、日期是文字（用 node 跑真的 JS）。"""
    import json
    import shutil
    import subprocess
    import pytest
    from export.ui_theme import SORTABLE_TABLE_JS
    node = shutil.which("node")
    if not node:
        pytest.skip("沒有 node")
    body = SORTABLE_TABLE_JS[SORTABLE_TABLE_JS.index("function cellValue(td){"):SORTABLE_TABLE_JS.index("function headerRow")]
    cases = {"+3.2%": 3.2, "−1,234 張": -1234, "1.2 億": 1.2e8, "—": None, "持平": 0, "▲14": 14, "▼3": -3,
             "#5": 5, "0.07（A）": 0.07, "+1.18 pp": 1.18, "+0.80R": 0.8, "10.5 萬張": 105000,
             "PCB 18 檔": "pcb 18 檔", "6925 意藍": "6925 意藍", "11-30 第 3 天": "11-30 第 3 天", "12/02": "12/02"}
    script = ("var EMPTY=/^[\s—─\-–]*$/;" + body
              + f"var cases={json.dumps(list(cases), ensure_ascii=False)};"
              + "console.log(JSON.stringify(cases.map(function(c){return cellValue({dataset:{},textContent:c})})));")
    out = subprocess.run([node, "-e", script], capture_output=True, text=True, encoding="utf-8", check=True).stdout
    assert dict(zip(cases, json.loads(out))) == cases


def test_sort_button_does_not_force_nowrap():
    """表頭按鈕跟著 th 換行；nowrap 會在手機上把逆轟策略主表從 366 撐到 411 px（Debugger 2026-12-03）。"""
    assert ".ui-sort{all:unset;cursor:pointer;white-space:inherit}" in SHARED_CSS
