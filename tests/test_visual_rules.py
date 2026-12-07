import re
from datetime import date

import pandas as pd
import pytest

from export import chips_generator, momentum_generator, patterns_generator, recommend_generator
from export import report_generator, watchlist_generator
from export.heat_section import _cell_style
from export.index_generator import generate
from export.stock_chips_view import STOCK_VIEW_CSS, STOCK_VIEW_HTML
from export.ui_theme import SHARED_CSS
from recommend.report import build_report
from tests.test_daily_report import CHIPS, _payload as report_payload
from tests.test_momentum_generator import _sample_decision_row
from tests.test_patterns_generator import _SAMPLE
from tests.test_recommend_page import _payload as recommend_payload
from tests.test_weekly_chips import _weekly


@pytest.fixture
def homepage(tmp_path):
    universe = pd.DataFrame([{"stock_id": "1000", "stock_name": "測試股", "meta_sector": "測試族群"}])
    performance = [{"meta_name": "測試族群", "avg_change_pct": 2.0, "up_count": 1, "down_count": 0, "flat_count": 0}]
    heat = {"date": "2026-12-03", "sectors": [{"sector": "測試族群", "score": 98, "n": 5}]}
    path = tmp_path / "index.html"
    generate(date(2026, 12, 4), performance, universe, {}, {}, universe.assign(close=100, change_pct=2.0), {},
             heat=heat, output_path=str(path))
    return path.read_text(encoding="utf-8")


@pytest.fixture(params=[
    "index", "chips", "patterns", "watchlist", "report", "weekly", "recommend", "momentum", "stock",
])
def page(request, tmp_path):
    day = date(2026, 12, 4)
    path = str(tmp_path / f"{request.param}.html")
    if request.param == "index":
        return request.getfixturevalue("homepage")
    if request.param == "stock":
        # Same stylesheet and fragment as the chips.html#stock= route.
        return f"<style>{SHARED_CSS}{STOCK_VIEW_CSS}</style>{STOCK_VIEW_HTML}"
    if request.param == "chips":
        chips_generator.generate(day, {"測試族群": {"foreign_net_today": 100}}, {}, output_path=path)
    elif request.param == "patterns":
        patterns_generator.generate(day, _SAMPLE, path)
    elif request.param == "watchlist":
        stocks = pd.DataFrame([{"stock_id": "2330", "stock_name": "台積電", "close": 900, "change_pct": 2.0}])
        watchlist_generator.generate(day, stocks, stocks, output_path=path)
    elif request.param == "report":
        return report_generator.render(build_report(report_payload(), CHIPS), [])
    elif request.param == "weekly":
        report = build_report(report_payload(), CHIPS)
        return report_generator.render({**report, "weekly": _weekly()}, [])
    elif request.param == "recommend":
        return recommend_generator.render(recommend_payload())
    else:
        momentum_generator.generate(day, {"permission": "normal"}, [], [_sample_decision_row()],
                                    {}, [], output_path=path)
    return (tmp_path / f"{request.param}.html").read_text(encoding="utf-8")


def _rules(html):
    for stylesheet in re.findall(r'<style>(.*?)</style>', html, re.S):
        stylesheet = re.sub(r'/\*.*?\*/', '', stylesheet, flags=re.S)
        for selectors, declarations in re.findall(r'([^{}]+)\{([^{}]*)\}', stylesheet):
            yield [selector.strip() for selector in selectors.split(',')], declarations.lower()


def test_no_english_kickers(page):
    for label in ("SECTOR HEAT", "SECTOR RANKING", "RESEARCH QUEUE", "OLIVER-INSPIRED WATCHLIST", "做多候選 Screener"):
        assert label not in page
    assert not re.search(r'class=["\'][^"\']*\b(?:eyebrow|ui-kicker)\b', page)


_ACCENT = re.compile(r'var\(--(?:ui-)?accent\b|#(?:f0b429|f0bb55|d4a24e|e39a3b|c5a66a)|rgba?\((?:240,187,85|227,154,59)')
_DIRECTION = re.compile(r'var\(--(?:ui-)?(?:up|down)\b|#(?:ff5a5f|22c55e|e6432f|37b25c|4bbd82|ed756c)'
                        r'|rgba?\((?:230,67,47|55,178,92|127,29,29|6,78,59)')


def _inline_styles(page):
    yield from (match[2].lower() for match in re.finditer(r'\bstyle=(["\'])(.*?)\1', page, re.S))


def test_accent_only_on_allowed_selectors(page):
    allowed = {'.ui-nav-link.active', '.ui-tools-btn.active', '.btn-primary', '.hx-score'}
    for selectors, declarations in _rules(page):
        declarations = re.sub(r'--ui-accent\s*:\s*#f0b429\s*(?:;|$)', '', declarations)
        if _ACCENT.search(declarations):
            assert set(selectors) <= allowed, declarations
    assert not any(_ACCENT.search(style) for style in _inline_styles(page))


def test_up_down_colors_not_used_as_backgrounds(page):
    declarations = [rule for _, rule in _rules(page)] + list(_inline_styles(page))
    for rule in declarations:
        for paint in re.findall(r'(?:background|border|box-shadow|fill|stroke)[\w-]*\s*:\s*([^;]+)', rule):
            assert not _DIRECTION.search(paint), paint


def test_heat_tiles_do_not_use_solid_colors(homepage):
    tiles = re.findall(r'<article class="heat-tile"[^>]*>', homepage)
    assert tiles and all('background:' not in tile and 'border-top-color:' not in tile for tile in tiles)


def test_mobile_heat_grid_has_no_intrinsic_column_minimum(homepage):
    rules = re.findall(r'@media\s*\(max-width:\s*520px\)\s*\{\s*\.heatgrid\s*\{([^}]*)\}', homepage)
    assert len(rules) == 1
    assert re.search(r'grid-template-columns:\s*minmax\(0,\s*1fr\)\s*(?:;|$)', rules[0])


def test_heat_cell_tint_formula():
    from export.heat_section import HEAT_TINT_CAPS

    assert HEAT_TINT_CAPS == {"pct": 4, "cum3": 7, "cum5": 9, "cum7": 11, "cum14": 15, "cum21": 18}
    assert _cell_style(2, 4) == ' style="background:rgba(255,90,95,0.14)"'
    assert _cell_style(9, 18) == _cell_style(2, 4)
    assert _cell_style(-25, 18) == ' style="background:rgba(34,197,94,0.25)"'
    assert _cell_style(None, 4) == ''


def test_numbers_are_tabular():
    assert 'table,.num{font-variant-numeric:tabular-nums}' in SHARED_CSS


def test_heat_text_contrast_at_maximum_tint(homepage):
    def rgb(value):
        return tuple(int(value[index:index + 2], 16) for index in (0, 2, 4))

    def blend(first, second, ratio):
        return [left * ratio + right * (1 - ratio) for left, right in zip(first, second)]

    def luminance(color):
        srgb = [channel / 255 for channel in color]
        linear = [value / 12.92 if value <= .04045 else ((value + .055) / 1.055) ** 2.4 for value in srgb]
        return sum(value * weight for value, weight in zip(linear, (.2126, .7152, .0722)))

    palette = {key: rgb(value) for key, value in re.findall(r'--ui-(surface|text|up|down):#([\da-f]{6})', SHARED_CSS)}
    tint = float(re.search(r',([\d.]+)\)"', _cell_style(99, 4)).group(1))
    rules = {selector: rule for selectors, rule in _rules(homepage) for selector in selectors}
    gain_rule = rules.get('.hx-table td[style] .up', '')
    mix = re.search(r'color-mix\(in srgb,var\(--up\) (\d+)%,var\(--ui-text\)\)', gain_rule)
    gain = blend(palette['up'], palette['text'], int(mix.group(1)) / 100) if mix else palette['up']
    for direction, foreground in (('up', gain), ('down', palette['down'])):
        background = blend(palette[direction], palette['surface'], tint)
        assert (luminance(foreground) + .05) / (luminance(background) + .05) >= 4.5
