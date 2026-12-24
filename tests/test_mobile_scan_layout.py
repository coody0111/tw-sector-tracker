"""Small-screen contracts for the scanner, sector summary and shared header."""
from export import momentum_generator, patterns_generator, ui_theme


def test_scan_filters_keep_the_five_labels_readable():
    css = patterns_generator._CSS
    assert ".tab-bar{display:grid;grid-template-columns:repeat(6,minmax(0,1fr))" in css
    assert ".tab-btn{grid-column:span 2" in css
    assert ".tab-btn:nth-child(n+4){grid-column:span 3}" in css
    assert ".tab-btn,.exch-btn{min-height:44px" in css


def test_momentum_sector_summary_can_wrap_long_names():
    css = momentum_generator._CSS
    assert ".sector-grid{display:grid;grid-template-columns:minmax(0,1fr)" in css
    assert ".sector-card{display:flex;flex-wrap:wrap" in css
    assert ".sector-card .state{margin-left:auto" in css


def test_settlement_strip_keeps_one_line_and_limits_focus_to_overflow():
    assert "overflow-x:auto;white-space:nowrap" in ui_theme.SHARED_CSS
    assert "b.scrollWidth>b.clientWidth" in ui_theme._SETTLE_JS
    assert "b.tabIndex=0" in ui_theme._SETTLE_JS
    assert "b.removeAttribute('tabindex')" in ui_theme._SETTLE_JS
    assert "ResizeObserver" in ui_theme._SETTLE_JS
