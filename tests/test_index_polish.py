"""首頁整理（docs/design/specs/2026-12-29-index-polish.md）：字級、粗細、圓角、版面順序與狀態來源。"""
import re
from datetime import date

import pandas as pd
import pytest

from export import heat_section, index_generator
from export.index_generator import _CSS, _REGIME_TIERS, _market_regime_html, generate

FONT_PX = {12, 13, 14, 16, 18, 24}
WEIGHTS = {"400", "500", "700", "inherit"}
RADII = {"0", "6px", "8px", "999px", "2px", "var(--ui-radius)", "6px 0 0 6px", "0 6px 6px 0"}   # 2px 只用在圖表長條
INDEX_CSS = _CSS + heat_section.HEAT_SECTION_CSS + index_generator.INDEX_CARD_CSS

HEAT = {"date": "2026-12-29", "sectors": [
    {"sector": "甲", "score": 90.0, "status": "上攻中"},
    {"sector": "乙", "score": 50.0, "status": None},
]}


def _px(value, unit):
    return float(value) * (16 if unit == "rem" else 1)


def _page(tmp_path, heat=HEAT, regime=None):
    out = tmp_path / "index.html"
    perf = [{"meta_name": n, "avg_change_pct": p, "up_count": 1, "down_count": 0}
            for n, p in (("甲", 3.0), ("乙", 1.0), ("丙", -1.0))]
    uni = pd.DataFrame({"stock_id": ["1", "2", "3"], "stock_name": ["a", "b", "c"], "meta_sector": ["甲", "乙", "丙"]})
    windows = {"甲": {"streak_today": 3, "last_week_pct_today": 1.0, "this_week_pct_today": 6.0}}
    generate(date(2026, 12, 30), perf, uni, {}, {}, pd.DataFrame(), windows, market_regime=regime,
             heat=heat, output_path=str(out))
    return out


def _tile(html, name):
    return re.search(rf'<article class="heat-tile"[^>]*data-meta-name="{name}".*?</article>', html, re.S)[0]


def test_index_css_uses_only_the_agreed_scale():
    sizes = {_px(v, u) for v, u in re.findall(r"font-size:([0-9.]+)(px|rem)", INDEX_CSS)}
    sizes |= {_px(v, u) for v, u in re.findall(r"font:[^;}]*?([0-9.]+)(px|rem)", INDEX_CSS)}
    assert sizes <= FONT_PX
    assert not re.search(r"font-size:[0-9.]+em", INDEX_CSS)
    assert set(re.findall(r"font-weight:([^;}]+)", INDEX_CSS)) <= WEIGHTS
    assert set(re.findall(r"border-radius:([^;}]+)", INDEX_CSS)) <= RADII


def test_index_css_has_no_dead_or_duplicate_rules():
    for name in ("vol-turnover", "vt-table", "section-rule", "maint-badge", "event-head", "badge-weak"):
        assert f".{name}" not in INDEX_CSS
    top_level = re.sub(r"@media[^{]*\{(?:[^{}]*\{[^{}]*\})*[^{}]*\}", "", _CSS)
    for selector in (".heatgrid", ".heat-tile", ".heat-tile:hover", ".ht-name"):
        assert len(re.findall(rf"(?:^|\}}|\n){re.escape(selector)}\s*\{{", top_level)) == 1, selector
    hover = re.search(r"\.heat-tile:hover\{([^}]*)\}", _CSS)[1]
    assert "transform" not in hover and "shadow" not in hover


def test_page_has_no_max_width_and_regime_comes_first(tmp_path):
    regime = {"tier": "小漲", "taiex_change_pct": 0.8, "up_count": 700, "total": 1000, "breadth_ratio": 0.7}
    html = _page(tmp_path, regime=regime).read_text(encoding="utf-8")
    assert html.index('class="market-regime"') < html.index('id="heat-title"') < html.index('id="heatgrid"')
    for selector in (r"\.page-shell", r"\.data-error"):
        assert "max-width" not in re.search(selector + r"\{([^}]*)\}", _CSS)[1]


@pytest.mark.parametrize("tier", list(_REGIME_TIERS))
def test_every_regime_tip_is_kept_and_marked_untested(tier):
    html = _market_regime_html({"tier": tier, "taiex_change_pct": 1.0})
    assert _REGIME_TIERS[tier]["tip"] in html
    assert "未回測" in html


def test_tiles_show_main_table_status_after_generate_and_after_patch(tmp_path):
    out = _page(tmp_path)
    html = out.read_text(encoding="utf-8")
    assert "上攻中" in _tile(html, "甲")
    assert re.search(r'signal-chip status[^>]*>—<', _tile(html, "乙"))
    assert re.search(r'signal-chip status[^>]*>—<', _tile(html, "丙"))
    assert "signal-chip tier" not in html and "超強" not in _tile(html, "甲")

    newer = {"date": "2026-12-30", "sectors": [{"sector": "甲", "score": 80.0, "status": "拉回中"}]}
    assert heat_section.patch_index(newer, str(out))
    patched = out.read_text(encoding="utf-8")
    assert "拉回中" in _tile(patched, "甲") and "上攻中" not in patched
    assert patched.count("<!--tile-heat-->") == 3


def test_heat_formula_is_written_once_and_tooltip_matches(tmp_path):
    html = _page(tmp_path).read_text(encoding="utf-8")
    assert "百分位平均" not in html
    assert heat_section.HEAT_FORMULA in _tile(html, "甲")
    assert heat_section.HEAT_FORMULA in re.search(r'class="hx-lead">(.*?)</p>', html, re.S)[1]


def test_volume_columns_stay_red_and_green(tmp_path):
    """2026-12-30 Cody 看過對照圖後決定：量 3／5／7 日維持紅綠，主表與側欄一致。"""
    row = heat_section._row("甲", None, {"rank": 1, "pct": 1.0, "volume": {3: 12.0, 5: -7.0, 7: None}}, "", {})
    cells = re.findall(r'<td class="r tabular" data-sort-value="[^"]+">([^<]*(?:<span[^>]*>[^<]*</span>)?)</td>', row)
    assert cells[:2] == ['<span class="up">+12%</span>', '<span class="down">−7%</span>']
    js = _page(tmp_path).read_text(encoding="utf-8").split("function _volumeChangeTd", 1)[1].split("function renderStockListItem", 1)[0]
    assert "--up" in js and "--down" in js


def test_table_header_can_be_pinned_under_the_topbar(tmp_path):
    html = _page(tmp_path).read_text(encoding="utf-8")
    assert 'class="hx-scroller"' in html and "hx-pin" in html
    from export.ui_theme import PINNED_HEAD_JS
    assert re.search(r"\.hx-pin\{[^}]*top:[^;]*var\(--ui-sticky-top\)", html)
    assert html.count(PINNED_HEAD_JS) == 1   # 只有樣式、沒有程式的話表頭不會出現


def test_draft_momentum_filter_is_labelled(tmp_path):
    html = _page(tmp_path).read_text(encoding="utf-8")
    assert re.search(r"動能（草案）</span>\s*<select id=\"tierFilter\"", html)
