"""興櫃均價圖（export/stock_chart_js.py market:'emerging'，spec 2026-12-18-emerging-stocks.md §4）。用 Node 跑。"""
import shutil
import subprocess

import pytest

from export.stock_chart_js import STOCK_CHART_JS
from export.stock_chips_view import CHIPS_RENDER_JS

HARNESS = r"""
const assert = require('node:assert/strict');
const written = {}, added = [];
const series = (name) => ({setData:d => written[name] = d, priceScale:()=>({applyOptions(){}}), priceToCoordinate:v=>v,
  createPriceLine:()=>({applyOptions(){}})});
let lines = 0;
const chart = {addSeries:(kind, opts, pane) => {
    let key = kind;
    if (pane === 1) key = kind === 'hist' ? 'osc' : (lines++ % 2 ? 'sig' : 'dif');
    else if (kind === 'line') key = 'avgLine';
    added.push(key); written[key + 'Opts'] = opts; return series(key); },
  panes:()=>[{getHeight:()=>300},{setHeight(){}}], subscribeCrosshairMove(){}, subscribeClick(){},
  timeScale:()=>({fitContent(){}, timeToCoordinate:()=>null}), applyOptions(){}, remove(){}};
const window = {LightweightCharts:{createChart:()=>{lines=0; return chart}, CandlestickSeries:'candle', BarSeries:'bar',
  HistogramSeries:'hist', LineSeries:'line', ColorType:{Solid:0}, CrosshairMode:{Normal:0},
  createSeriesMarkers:()=>({setMarkers:m=>written.markers=m})}, matchMedia:()=>({matches:false})};
const document = {documentElement:{}};
const getComputedStyle = () => ({getPropertyValue:n=>n});
const location = {protocol:'https:'};
const el = () => ({textContent:'', hidden:false, style:{}, dataset:{}, setAttribute(k,v){this[k]=v}, addEventListener(t,f){this['on'+t]=f}});
const btn = (k, v) => Object.assign(el(), {dataset:{[k]:v}, disabled:false});
const periods = ['day','wk','mo'].map(p => btn('chartPeriod', p));
const months = [3,6,9,12].map(m => btn('chartMonths', String(m)));
const nodes = {plot:Object.assign(el(), {isConnected:true, clientWidth:500, clientHeight:400}), status:el(), history:el(),
  period:el(), volume:el(), event:el(), legend:el(), ranges:Object.assign(el(), {querySelectorAll:()=>months})};
const root = {querySelector:q => { const m = /data-chart="(\w+)"/.exec(q); return m ? nodes[m[1]] || null : null; },
  querySelectorAll:q => q.includes('chart-period') ? periods : []};
const days = Array.from({length:250}, (_, i) => new Date(Date.UTC(2025, 11, 1 + i)).toISOString().slice(0, 10));
const avg = days.map((d, i) => [d, 110 + i % 7, 90 + i % 5, 100 + (i % 11) - i * 0.02, 1000 + i]);
const wk = days.filter((_, i) => i % 5 === 0).map((d, i) => [d, 120, 80, 100 + i % 9, 5000]);
const wkWarm = Array.from({length:52}, (_, i) => 90 + i % 13);
(async () => {
  await renderStockKChart(root, {market:'emerging', payload:{market:'emerging', avg, wk, mo:[], wk_warm:wkWarm, mo_warm:[]}});
  assert.ok(added.includes('bar') && added.includes('avgLine') && !added.includes('candle'));   // 不畫 K 棒
  assert.equal(written.barOpts.openVisible, false);
  assert.equal(written.histOpts.lastValueVisible, false);
  assert.equal(written.histOpts.priceLineVisible, false);
  assert.equal(nodes.volume.textContent,'最新量 1,249 股');
  const shown = written.bar;
  assert.equal(shown.length, 180);                                     // 預設 9 個月
  assert.ok(shown.every(p => p.open === p.close && !('color' in p)));  // 開＝收＝均價，只看得到高低區間
  assert.deepEqual(written.avgLine.map(p => p.value), shown.map(p => p.close));
  assert.equal(shown.at(-1).high, avg.at(-1)[1]);
  assert.equal(shown.at(-1).close, avg.at(-1)[3]);
  const want = computeMacd(avg.map(r => r[3]), 12, 26, 9).slice(-180);
  assert.deepEqual(written.dif.map(p => p.value), want.map(r => r ? r.dif : undefined));
  assert.match(nodes.period.textContent, /成交均價/);
  assert.match(nodes.period.textContent, /興櫃沒有開盤、收盤價/);
  periods[1].onclick();
  assert.equal(written.bar.length, wk.length);
  assert.equal(nodes.volume.textContent,'最新量 5,000 股');
  const wantWk = computeMacd(wkWarm.concat(wk.map(r => r[3])), 12, 26, 9).slice(-wk.length);
  assert.deepEqual(written.dif.map(p => p.value), wantWk.map(r => r ? r.dif : undefined));
  assert.match(nodes.period.textContent, /成交均價.*最後一根：本週進行中/);
  assert.equal(periods[2].disabled, true);                              // 沒有月線資料
})().catch(e => { console.error(e); process.exitCode = 1; });
"""


def test_emerging_chart_draws_average_line_and_range_bars():
    node = shutil.which("node")
    if not node:
        pytest.skip("需要 Node")
    r = subprocess.run([node, "-"], input=CHIPS_RENDER_JS + STOCK_CHART_JS + HARNESS, text=True,
                       encoding="utf-8", capture_output=True)
    assert r.returncode == 0, r.stderr


VIEW_HARNESS = r"""
const assert = require('node:assert/strict');
const p = {market:'emerging', stock_id:'4573', name:'高明鐵', exchange:'ESB', sector:'', close:349.63, change_pct:10.45,
  asof:{price:'2026-12-17', holder:'2026-12-11'}, avg:[], wk:[], mo:[], holder:{weeks:[
    {date:'2026-12-04', pct:44.0, pct1000:30, chg:null, chg1000:null, cnt:17, cnt_chg:null},
    {date:'2026-12-11', pct:44.9304, pct1000:31, chg:0.93, chg1000:1, cnt:17, cnt_chg:0}]}, summary:{w4:null}, signals:[]};
const html = renderStockView(p, []);
assert.match(html, /高明鐵/);
assert.match(html, /4573 · 興櫃/);
assert.match(html, /均價 2026-12-17/);
assert.match(html, /大戶每週增減/);                                   // 集保有就顯示
for (const item of ['三大法人', '融資融券', '董監持股', '分點']) assert.ok(html.includes(item), item);
assert.match(html, /興櫃沒有這項資料/);
assert.doesNotMatch(html, /主族群/);
assert.doesNotMatch(html, /skv-sig-h/);                                // 沒有價量籌碼對照區
"""


def test_emerging_stock_view_shows_holder_and_says_what_is_missing():
    from export.stock_chips_view import STOCK_VIEW_JS
    node = shutil.which("node")
    if not node:
        pytest.skip("需要 Node")
    env = ("const window = {addEventListener(){}}; const location = {hash:'', protocol:'https:'};"
           "const document = {getElementById:()=>null, body:{classList:{contains:()=>false}}};")
    r = subprocess.run([node, "-"], input=env + CHIPS_RENDER_JS + STOCK_CHART_JS + STOCK_VIEW_JS + VIEW_HARNESS,
                       text=True, encoding="utf-8", capture_output=True)
    assert r.returncode == 0, r.stderr


def test_stock_view_watchlist_button_toggles_shared_watchlist():
    """個股頁加「＋自選」：興櫃不在首頁，網頁上只能從個股頁加（2026-12-18）。跟首頁同一個 localStorage key。"""
    from export.stock_chips_view import STOCK_VIEW_JS
    node = shutil.which("node")
    if not node:
        pytest.skip("需要 Node")
    harness = r"""
const assert = require('node:assert/strict');
const store = {'tw-sector-watchlist-v1': '["2330"]'};
global.localStorage = {getItem:k => k in store ? store[k] : null, setItem:(k, v) => { store[k] = v; }};
const p = {market:'emerging', stock_id:'4573', name:'高明鐵', close:1, change_pct:0, asof:{}, holder:{weeks:[]}, summary:{}};
const html = renderStockView(p, []);
assert.match(html, /data-skv-watch="4573"/);
const button = {dataset:{skvWatch:'4573'}, textContent:'', classList:{toggle(){}}, attrs:{}, setAttribute(k, v){this.attrs[k]=v},
  addEventListener(t, f){this.click = f}};
_skvBindWatch({querySelectorAll:() => [button]});
assert.equal(button.textContent, '＋自選');
button.click();
assert.deepEqual(JSON.parse(store['tw-sector-watchlist-v1']), ['2330', '4573']);
assert.equal(button.textContent, '★ 已在自選'); assert.equal(button.attrs['aria-pressed'], 'true');
button.click();
assert.deepEqual(JSON.parse(store['tw-sector-watchlist-v1']), ['2330']);
const listed = renderStockView({stock_id:'2330', name:'台積電', exchange:'TWSE', close:1, change_pct:0, asof:{},
  holder:{weeks:[]}, summary:{}, signals:[], inst:{days:[]}, margin:{days:[]}}, []);
assert.match(listed, /data-skv-watch="2330"/);
"""
    env = ("const window = {addEventListener(){}}; const location = {hash:'', protocol:'https:'};"
           "const document = {getElementById:()=>null, body:{classList:{contains:()=>false}}};")
    r = subprocess.run([node, "-"], input=env + CHIPS_RENDER_JS + STOCK_CHART_JS + STOCK_VIEW_JS + harness,
                       text=True, encoding="utf-8", capture_output=True)
    assert r.returncode == 0, r.stderr
