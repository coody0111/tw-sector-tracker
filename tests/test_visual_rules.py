import re
from datetime import date

import pandas as pd
import pytest

from export.heat_section import _cell_style
from export.index_generator import generate
from export.ui_theme import SHARED_CSS


@pytest.fixture
def homepage(tmp_path):
    universe = pd.DataFrame([{"stock_id": "1000", "stock_name": "測試股", "meta_sector": "測試族群"}])
    performance = [{"meta_name": "測試族群", "avg_change_pct": 2.0, "up_count": 1, "down_count": 0, "flat_count": 0}]
    heat = {"date": "2026-12-03", "sectors": [{"sector": "測試族群", "score": 98, "n": 5}]}
    path = tmp_path / "index.html"
    generate(date(2026, 12, 4), performance, universe, {}, {}, universe.assign(close=100, change_pct=2.0), {},
             heat=heat, output_path=str(path))
    return path.read_text(encoding="utf-8")


def _rules(html):
    for stylesheet in re.findall(r'<style>(.*?)</style>', html, re.S):
        stylesheet = re.sub(r'/\*.*?\*/', '', stylesheet, flags=re.S)
        for selectors, declarations in re.findall(r'([^{}]+)\{([^{}]*)\}', stylesheet):
            yield [selector.strip() for selector in selectors.split(',')], declarations.lower()


def test_no_english_kickers_on_index(homepage):
    for label in ("SECTOR HEAT", "SECTOR RANKING", "RESEARCH QUEUE", 'class="eyebrow"', 'class="ui-kicker"'):
        assert label not in homepage


def test_accent_only_on_allowed_selectors(homepage):
    allowed = {'.ui-nav-link.active', '.ui-tools-btn.active', '.btn-primary', '.hx-score'}
    for selectors, declarations in _rules(homepage):
        declarations = re.sub(r'--ui-accent\s*:\s*#f0b429\s*(?:;|$)', '', declarations)
        if 'var(--ui-accent' in declarations or '#f0b429' in declarations:
            assert set(selectors) <= allowed


def test_up_down_colors_not_used_as_backgrounds(homepage):
    for _, declarations in _rules(homepage):
        for paint in re.findall(r'(?:background|border)[\w-]*\s*:\s*([^;]+)', declarations):
            assert not re.search(r'var\(--(?:ui-)?(?:up|down)\b|#ff5a5f|#22c55e', paint)
    tiles = re.findall(r'<article class="heat-tile"[^>]*>', homepage)
    assert tiles and all('background:' not in tile and 'border-top-color:' not in tile for tile in tiles)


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
