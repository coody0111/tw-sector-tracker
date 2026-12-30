"""籌碼分析頁整理（docs/design/specs/2026-12-30-chips-polish.md）。"""
import re
from datetime import date

from export import chips_generator as chips
from export.kell_plan_view import KELL_PLAN_CSS
from export.stock_chips_view import STOCK_VIEW_CSS
from export.ui_theme import PINNED_HEAD_JS
from screener.institutional import SCAN_LOOKBACK
from tests.test_chips_generator import _sh_row

SIZES = {12, 13, 14, 16, 18, 24}


def _page(tmp_path, **kw):
    out = tmp_path / "chips.html"
    chips.generate(date(2026, 12, 30), {"甲": {"foreign_streak": 2, "foreign_net_today": 100}},
                   {"chips_date": "2026-12-30"}, output_path=str(out), **kw)
    return out.read_text(encoding="utf-8")


def _live_css():
    """headline 區塊沒有接進頁面，不檢查。"""
    a, b = chips._CSS.index("/* 以下 hero/pick-row"), chips._CSS.index(".detail-empty{")
    return chips._CSS[chips._CSS.index("*{box-sizing"):a] + chips._CSS[b:]


def test_only_agreed_sizes_and_weights():
    view = STOCK_VIEW_CSS[STOCK_VIEW_CSS.index(".skv{"):]
    for css in (_live_css(), view, KELL_PLAN_CSS):
        px = {round(float(v) * (16 if u == "rem" else 1), 1) for v, u in re.findall(r"font-size:([\d.]+)(rem|px)", css)}
        assert px - {4.2} <= SIZES, px - SIZES      # 4.2 是走勢圖座標單位，畫出來約 13.7px
        assert set(re.findall(r"font-weight:(\d+)", css)) <= {"400", "500", "700"}


def test_long_tables_get_pinned_header(tmp_path):
    html = _page(tmp_path)
    assert "querySelectorAll('.hx-scroller')" in PINNED_HEAD_JS      # 要跟外框的 class 同名才接得上
    assert html.count(PINNED_HEAD_JS) == 1 and "'table-shell hx-wrap'" in html and "scroller.className='hx-scroller'" in html
    assert html.index("'table-shell hx-wrap'") < html.index(PINNED_HEAD_JS)      # 外框先建好才找得到
    assert "overflow:hidden" not in re.search(r"\.chips-section,\.chips-section-half\{[^}]*\}", html)[0]
    assert "position:sticky" not in re.search(r"\.chips-toolbar\{[^}]*\}", html)[0]      # 會蓋住固定表頭


def test_cumulative_column_says_how_many_days():
    """連買 8 日、累計卻是負的：累計看的是近 40 個交易日，不是連買期間。"""
    row = {"stock_id": "6241", "stock_name": "鑫永洋", "foreign_streak": 8, "foreign_net": 22_000, "cum_foreign": -236_761}
    html = chips._inst_streak_table([row], "foreign_streak", "foreign_net", "cum_foreign", "外資")
    assert f"<th>近 {SCAN_LOOKBACK} 日外資累計</th>" in html and "<th>外資累計</th>" not in html


def test_daily_scan_uses_the_labelled_window():
    import inspect
    import main
    assert "lookback=SCAN_LOOKBACK" in inspect.getsource(main._generate_chips_page)


def test_holder_dates_have_no_time(tmp_path):
    html = _page(tmp_path, shareholder_data=[_sh_row("1001", 5.0, date="2026-12-24 00:00:00")])
    assert "資料日 2026-12-24）" in html and "2026-12-24 00:00:00" not in html


def test_trend_labels_only_first_and_last():
    trend = [{"date": f"2026-12-{d:02d}", "lv12_15_pct": 50 + d} for d in (4, 11, 18, 24)]
    html = chips._holder_table([{**_sh_row("1001", 5.0), "trend": trend}])
    assert "12/04" in html and "12/24" in html and "12/11" not in html


def test_summary_is_one_line_and_keeps_numbers(tmp_path):
    html = _page(tmp_path)
    line = re.search(r"<p class='chips-summary'>(.*?)</p>", html, re.S)[1]
    assert re.findall(r"<b>(\d+)</b>", line) == ["1", "1", "0"] and "ui-page-summary\'" not in html
