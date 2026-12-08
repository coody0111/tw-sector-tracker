import re
import shutil
import subprocess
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
    returns = {"測試族群": 2.0, "下跌族群": -6.0, "持平族群": 0.0}
    universe = pd.DataFrame([{"stock_id": str(1000 + i), "stock_name": "測試股", "meta_sector": sector}
                             for i, sector in enumerate(returns)])
    performance = [{"meta_name": sector, "avg_change_pct": pct, "up_count": int(pct > 0),
                    "down_count": int(pct < 0), "flat_count": int(pct == 0)} for sector, pct in returns.items()]
    heat = {"date": "2026-12-03", "sectors": [{"sector": "測試族群", "score": 98, "n": 5}]}
    path = tmp_path / "index.html"
    generate(date(2026, 12, 4), performance, universe, {}, {}, universe.assign(close=100, change_pct=2.0), {},
             cum_data=[{"meta_name": "測試族群", "cum21": -9.0}], heat=heat, output_path=str(path))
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
                        r'|rgba?\(\s*(?:255,90,95|34,197,94|230,67,47|55,178,92|127,29,29|6,78,59)'
                        .replace(',', r'\s*,\s*'))
_DIRECTION_PAINT = re.compile(r'((?:background|border|box-shadow|fill|stroke)[\w-]*)\s*:\s*([^;]+)')


def _inline_styles(page):
    yield from (match[2].lower() for match in re.finditer(r'\bstyle=(["\'])(.*?)\1', page, re.S))


def test_accent_only_on_allowed_selectors(page):
    allowed = {'.ui-nav-link.active', '.ui-tools-btn.active', '.btn-primary', '.hx-score'}
    for selectors, declarations in _rules(page):
        declarations = re.sub(r'--ui-accent\s*:\s*#f0b429\s*(?:;|$)', '', declarations)
        if _ACCENT.search(declarations):
            assert set(selectors) <= allowed, declarations
    assert not any(_ACCENT.search(style) for style in _inline_styles(page))


def _assert_neutral_paint(page):
    def check(declarations, allow_heat=False):
        for prop, paint in _DIRECTION_PAINT.findall(declarations):
            if not (allow_heat and prop in ("background", "background-color")):
                assert not _DIRECTION.search(paint), paint

    for selectors, declarations in _rules(page):
        check(declarations, allow_heat=selectors == [".heat-tile"])
    tiles = re.compile(r'<article class="heat-tile"[^>]*>')
    heat_table = re.compile(r'<table class="hx-table">.*?</table>', re.S)
    cells = re.compile(r"<td\b[^>]*>")
    for tile in tiles.findall(page):
        for style in _inline_styles(tile):
            check(style, allow_heat=True)
    for table in heat_table.findall(page):
        for cell in cells.findall(table):
            for style in _inline_styles(cell):
                check(style, allow_heat=True)
    other_paint = heat_table.sub(lambda match: cells.sub("", match[0]), tiles.sub("", page))
    for style in _inline_styles(other_paint):
        check(style)


def test_up_down_colors_not_used_as_backgrounds(page):
    _assert_neutral_paint(page)


@pytest.mark.parametrize("violation", [
    '<style>.other-card{background:rgba(255, 90, 95,.2)}</style>',
    '<p style="background:var(--ui-down)">資料</p>',
    '<article class="heat-tile" style="border-color:var(--ui-up)">族群</article>',
    '<table class="hx-table"><tr><td><a style="background:var(--ui-up)">族群</a></td></tr></table>',
])
def test_direction_color_guard_detects_paint_outside_exceptions(violation):
    with pytest.raises(AssertionError):
        _assert_neutral_paint(violation)


def test_heat_tiles_have_fixed_cap_background(homepage):
    tiles = {re.search(r'data-meta-name="([^"]+)"', tag)[1]: tag
             for tag in re.findall(r'<article class="heat-tile"[^>]*>', homepage)}
    assert "rgba(255,90,95,0.14)" in tiles["測試族群"]
    assert "rgba(34,197,94,0.25)" in tiles["下跌族群"]
    assert "rgba(138,150,163,0.03)" in tiles["持平族群"]


def test_tile_period_updates_return_and_tint_without_sorting(homepage):
    node = shutil.which("node")
    if node is None:
        pytest.skip("需要 Node 執行頁面 JavaScript")
    script = homepage.split("const SECTOR_TINT_CAPS =", 1)[1].split("function _matchesSectorFilters(", 1)[0]
    result = subprocess.run([node, "-"], input=(
        "const assert = require('node:assert/strict');\n"
        "const SECTOR_TINT_CAPS =" + script + """
const label = {style:{}};
const tile = {dataset:{metaName:'測試族群'},style:{},querySelector:()=>label};
const select = {value:'cum21'};
const document = {getElementById:()=>select,querySelectorAll:()=>[tile]};
const CARD_META = {'測試族群':{pct:2,cum21:-9}};
applySectorTilePeriod();
assert.equal(label.textContent, '-9.00%');
assert.equal(tile.style.backgroundColor, 'rgba(34,197,94,0.14)');
select.value = 'cum7';
applySectorTilePeriod();
assert.equal(label.textContent, '—');
assert.equal(tile.style.backgroundColor, '');
select.value = 'pct';
applySectorTilePeriod();
assert.equal(label.textContent, '+2.00%');
assert.equal(tile.style.backgroundColor, 'rgba(255,90,95,0.14)');
"""), text=True, encoding="utf-8", capture_output=True)
    assert result.returncode == 0, result.stderr


def test_mobile_heat_grid_has_no_intrinsic_column_minimum(homepage):
    rules = re.findall(r'@media\s*\(max-width:\s*520px\)\s*\{\s*\.heatgrid\s*\{([^}]*)\}', homepage)
    assert len(rules) == 1
    assert re.search(r'grid-template-columns:\s*minmax\(0,\s*1fr\)\s*(?:;|$)', rules[0])


def test_candles_use_up_down_colors(homepage):
    candles = homepage.split("addSeries(LightweightCharts.CandlestickSeries", 1)[1].split("});", 1)[0]
    for prop, direction in (("upColor", "up"), ("wickUpColor", "up"),
                            ("downColor", "down"), ("wickDownColor", "down")):
        assert f"{prop}: color('--ui-{direction}')" in candles
    volume = homepage.split("volumes.setData(", 1)[1].split(")));", 1)[0]
    assert "'--ui-up'" not in volume and "'--ui-down'" not in volume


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
