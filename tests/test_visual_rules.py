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
from export.stock_chart_js import STOCK_CHART_CSS, STOCK_CHART_JS
from export.stock_chips_view import CHIPS_RENDER_JS, STOCK_CARD_CSS, STOCK_CARD_JS, STOCK_VIEW_CSS, STOCK_VIEW_HTML, STOCK_VIEW_JS
from export.ui_theme import SHARED_CSS
from recommend.report import build_report
from tests.test_chips_generator import _SAMPLE_SH_ROW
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


def _assert_allowed_accent(page):
    allowed = {'.ui-nav-link.active', '.ui-tools-btn.active', '.btn-primary', '.hx-score'}
    text_only = {'.margin-maint-alert', '.ui-settle-item.soon'}
    for selectors, declarations in _rules(page):
        declarations = re.sub(r'--ui-accent\s*:\s*#f0b429\s*(?:;|$)', '', declarations)
        if not _ACCENT.search(declarations) or set(selectors) <= allowed:
            continue
        for prop, value in re.findall(r'([\w-]+)\s*:\s*([^;]+)', declarations):
            if _ACCENT.search(value):
                assert prop == "color" and set(selectors) <= text_only, (selectors, declarations)
    assert not any(_ACCENT.search(style) for style in _inline_styles(page))


def test_accent_only_on_allowed_selectors(page):
    _assert_allowed_accent(page)


@pytest.mark.parametrize("violation", [
    '<style>.skv-sig.on{background:var(--ui-accent)}</style>',
    '<style>.skv-sig.on .dot{background:var(--ui-accent)}</style>',
    '<style>.sc-sig{border-color:var(--ui-accent)}</style>',
    '<style>.skv-sig:not(.on) b{color:var(--ui-accent)}</style>',
])
def test_accent_guard_detects_unapproved_signal_paint(violation):
    with pytest.raises(AssertionError):
        _assert_allowed_accent(violation)


def _assert_neutral_paint(page):
    def check(declarations, allow_direction=False):
        for prop, paint in _DIRECTION_PAINT.findall(declarations):
            if not (allow_direction and prop in ("background", "background-color")):
                assert not _DIRECTION.search(paint), paint

    allowed = {'.heat-tile', '.sc-bars i.sc-bar-up', '.sc-bars i.sc-bar-down',
               '.hc-divbar span.up', '.hc-divbar span.down', '.chip-ratio-fill.up'}
    for selectors, declarations in _rules(page):
        check(declarations, allow_direction=set(selectors) <= allowed)
    tiles = re.compile(r'<article class="heat-tile"[^>]*>')
    heat_table = re.compile(r'<table class="hx-table">.*?</table>', re.S)
    cells = re.compile(r"<td\b[^>]*>")
    for tile in tiles.findall(page):
        for style in _inline_styles(tile):
            check(style, allow_direction=True)
    for table in heat_table.findall(page):
        for cell in cells.findall(table):
            for style in _inline_styles(cell):
                check(style, allow_direction=True)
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
    '<style>.sc-bars i.sc-bar-up{border-color:var(--ui-up)}</style>',
    '<style>.sc-bars i{background:var(--ui-up)}</style>',
])
def test_direction_color_guard_detects_paint_outside_exceptions(violation):
    with pytest.raises(AssertionError):
        _assert_neutral_paint(violation)


def _run_chip_view_js(checks):
    node = shutil.which("node")
    if node is None:
        pytest.skip("需要 Node 執行頁面 JavaScript")
    env = """
const assert = require('node:assert/strict');
const window = {addEventListener(){}};
const document = {body:{classList:{contains:()=>false}}};
const location = {hash:''};
"""
    result = subprocess.run([node, "-"], input=env + CHIPS_RENDER_JS + STOCK_CHART_JS + STOCK_CARD_JS + STOCK_VIEW_JS + checks,
                            text=True, encoding="utf-8", capture_output=True)
    assert result.returncode == 0, result.stderr


def test_chip_bars_paint_by_direction():
    for css in (STOCK_VIEW_CSS, STOCK_CARD_CSS):
        rules = {selector: style for selectors, style in _rules(f"<style>{css}</style>") for selector in selectors}
        assert "background:var(--ui-up)" in rules[".sc-bars i.sc-bar-up"]
        assert "background:var(--ui-down)" in rules[".sc-bars i.sc-bar-down"]
        assert "background:var(--ui-muted)" in rules[".sc-bars i.sc-bar-flat"]
    _run_chip_view_js("""
const bars = scBars([10,-7,0,null],44,['買超','賣超','持平','缺值'],'籌碼增減');
assert.deepEqual(Array.from(bars.matchAll(/class="sc-bar-(up|down|flat|missing)"/g),x=>x[1]),['up','down','flat','missing']);
assert.doesNotMatch(scColumns([100,90],44,[],'融資餘額'), /sc-bar-up|sc-bar-down/);
const mini = renderStockChipsMini({inst:{days:[{foreign:100,trust:-20},{foreign:0,trust:20}]}});
assert.match(mini, /sc-bar-up/);
assert.match(mini, /sc-bar-down/);
assert.match(mini, /sc-bar-flat/);
""")


def test_complete_chips_direction_bars():
    for value, direction in ((1.0, "up"), (-1.0, "down"), (0.0, "flat")):
        row = {**_SAMPLE_SH_ROW, "week_chg": value}
        card = chips_generator._holder_card_html(row, 1, 2.0)
        assert f'<span class="{direction}" style="width:{abs(value) * 25:.1f}%"' in card
    assert "chip-ratio-fill up' style='width:50%'" in chips_generator._ratio_bar(0.5)
    assert "chip-ratio-fill flat' style='width:0%'" in chips_generator._ratio_bar(0.0)
    rules = {selector: style for selectors, style in _rules(f"<style>{chips_generator._CSS}</style>")
             for selector in selectors}
    for direction, color in (("up", "up"), ("down", "down"), ("flat", "muted")):
        assert f"background:var(--ui-{color})" in rules[f".hc-divbar span.{direction}"]
    assert "background:var(--ui-up)" in rules[".chip-ratio-fill.up"]
    assert "background:var(--ui-muted)" in rules[".chip-ratio-fill"]


def test_stock_views_ignore_legacy_signal_states():
    source = STOCK_CARD_JS + STOCK_VIEW_JS
    assert not re.search(r"\.on\b|['\"]亮['\"]|未亮", source)
    _run_chip_view_js(r"""
const signals=[{on:true,name:'融資追高',detail:'融資 +5.0%'},{on:false,name:'大戶吃貨',detail:'大戶 +0.25 百分點'}];
const comparison = _skvSignals({signals});
assert.match(comparison, /價量籌碼對照/);
assert.match(comparison, /觀察用 · 門檻未回測/);
assert.match(comparison, /融資追高<\/b><p>融資 \+5\.0%/);
assert.match(comparison, /大戶吃貨<\/b><p>大戶 \+0\.25 百分點/);
assert.doesNotMatch(comparison, /未亮|>亮<|class="dot"|skv-sig on/);
assert.doesNotMatch(renderStockChipsMini({stock_id:'2330',signals}), /融資追高|觀察用/);
const stock={stock_id:'2330',sector:'晶圓代工'};
const row={stock_id:'2330',name:'台積電',signals:['margin_chase']};
const peers=_skvPeers(stock,[row]);
assert.match(peers, /台積電/);
assert.doesNotMatch(peers, /燈號|融資追高|skv-peer-signals/);
assert.equal([...peers.matchAll(/<th[ >]/g)].length, [...peers.matchAll(/<td[ >]/g)].length);
""")


def test_low_financing_maintenance_uses_accent():
    assert re.search(r'\.margin-maint-alert\s*\{[^}]*color:var\(--ui-accent\)', STOCK_VIEW_CSS)
    _run_chip_view_js("""
for (const ratio of [129,130,131,null]) {
  const margin={maintenance_est:ratio,days:[{date:'2026-12-10',margin:100,short:2}]};
  assert.equal(_skvMargin({margin}).includes('margin-maint-alert'), ratio === 129);
  assert.equal(renderStockChipsMini({margin}).includes('margin-maint-alert'), ratio === 129);
}
""")


def test_index_and_chips_share_one_chart_program(homepage, tmp_path):
    path = tmp_path / "chips.html"
    chips_generator.generate(date(2026, 12, 16), {"族群": {"foreign_net_today": 100}}, {}, output_path=str(path))
    for page in (homepage, path.read_text(encoding="utf-8")):
        assert page.count(STOCK_CHART_JS) == page.count(STOCK_CHART_CSS) == 1
        assert page.count("LightweightCharts.createChart(") == 1
        assert page.count("lightweight-charts@5.2.0") == 1
        assert 'href="https://www.tradingview.com/"' in page


def test_stock_view_reuses_payload_and_releases_chart_on_switch_or_exit():
    _run_chip_view_js("""
const view = {};
let active = false, removed = 0, disconnected = 0;
document.getElementById = () => view;
document.body.classList = {
  add(){active=true}, remove(){active=false}, contains(){return active}
};
window.scrollTo = () => {};
const fetched = [], rendered = [];
global.fetch = async path => {
  fetched.push(path);
  const id = path.split('/')[1].split('.')[0];
  return {ok:true, json:async()=>id==='_sectors' ? {} : {stock_id:id,name:'<公司>',close:100,ohlcv:[[id]]}};
};
renderStockKChart = (root, {payload}) => {
  assert.equal(root,view);
  rendered.push(payload.ohlcv[0][0]);
  _stockChart = {remove(){removed++}};
  _stockChartResizeObserver = {disconnect(){disconnected++}};
};
async function run() {
  for (const id of ['6669','6176']) {
    location.hash = '#stock='+id;
    await showStockView(id);
    const html = view.innerHTML, top=html.indexOf('class="tv-chart-shell"');
    assert.ok(top > html.indexOf('class="skv-head"') && top < html.indexOf('價量籌碼對照'));
    assert.ok(html.includes('圖表技術由 TradingView 提供') && !html.includes('<公司>'));
  }
  assert.deepEqual(rendered, ['6669','6176']);
  assert.deepEqual(fetched, ['stocks/6669.json','stocks/_sectors.json','stocks/6176.json']);
  assert.equal(removed,1);
  assert.equal(disconnected,1);
  hideStockView();
  assert.equal(removed,2);
  assert.equal(disconnected,2);
}
run().catch(error => {console.error(error);process.exitCode=1;});
""")


def test_stock_view_fetch_failure_distinguishes_file_and_website():
    _run_chip_view_js("""
const view = {};
document.getElementById = () => view;
document.body.classList.add = () => {};
location.hash = '#stock=2330';
global.fetch = async () => { throw new Error('fetch failed'); };
async function run() {
  location.protocol = 'file:';
  await showStockView('2330');
  assert.match(view.innerHTML, /本機開檔讀不到 6～12 個月的長歷史，網站上正常。/);
  location.protocol = 'https:';
  await showStockView('2330');
  assert.match(view.innerHTML, /找不到「2330」的籌碼資料，請用上方搜尋框查其他個股/);
}
run().catch(error => { console.error(error); process.exitCode = 1; });
""")


def test_pattern_inst_streak_colors(tmp_path):
    path = tmp_path / "patterns.html"
    rows = [{**_SAMPLE[0], "inst_streak_foreign": 3, "inst_streak_trust": 2},
            {**_SAMPLE[1], "inst_streak_foreign": -3, "inst_streak_trust": -2}]
    patterns_generator.generate(date(2026, 12, 4), rows, str(path))
    html = path.read_text(encoding="utf-8")
    for label, direction in (("外資+3日", "up"), ("投信+2日", "up"), ("外資-3日", "down"), ("投信-2日", "down")):
        assert re.search(rf"color:var\(--ui-{direction}\)[^>]*>{re.escape(label)}<", html)
    assert "#F0BB55" not in html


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

def test_research_language_on_every_page(page):
    banned = r"已驗證|表現(?:相對|也)?最[好差]|長期正期望|沒有預測力|參考價值較高"
    assert not re.findall(banned, page)


def test_old_stock_payload_uses_current_comparison_names_and_basis():
    _run_chip_view_js(r"""
const p = {signals:['price_up_inst_sell','price_up_holder_down','margin_chase','holder_accumulate']
    .map(key=>({key,name:'舊名',detail:'原數字'})),summary:{r10:-5.66},
    asof:{inst:'2026-12-17',price:'2026-12-18',holder:'2026-12-11'}};
const html = _skvSignals(p);
for (const label of ['10 日股價 vs 法人淨額','10 日股價 vs 大戶占比','融資佔比百分位','4 週大戶占比變化',
                     '還原價','2026-12-17','2026-12-11','−5.7%']) assert.ok(html.includes(label),label);
assert.equal(html.match(/原數字/g).length,4);
assert.doesNotMatch(html,/舊名/);
const fallback = _skvSignals({...p,adj_missing:true});
assert.match(fallback,/原始價/);
assert.doesNotMatch(fallback,/還原價/);
assert.ok(_SKV_COLS.some(([k,v])=>k==='w4' && v==='4 週大戶占比變化'));
""")
