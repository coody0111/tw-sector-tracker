"""個股籌碼的頁面片段（規格 docs/design/specs/2026-11-27-stock-chips.md，樣稿 docs/design/mockups/2026-11-30-stock-chips/）。

- `CHIPS_RENDER_JS`：長條、折線、正負號格式。chips.html 與 index.html 共用一份。
- `STOCK_VIEW_*`：chips.html#stock=代號 的個股籌碼頁。
- `STOCK_CARD_*`：族群頁個股卡片裡的籌碼摘要。
資料都是點開才 fetch `stocks/<代號>.json`（export/stock_chips_data.py 產生），頁面本身不內嵌。
這裡全是一般字串（不是 f-string），插進頁面時當值帶入，大括號不用跳脫。
"""

import json

from export.formatting import PRICE_JS
from export.kell_plan_view import KELL_PLAN_CSS, KELL_PLAN_JS
from processors.stock_chips import SIGNAL_NAMES

CHIPS_RENDER_JS = PRICE_JS + r"""
// 日 K 與籌碼摘要共用個股卡片這一次讀取。
async function fetchStockChipsPayload(sid) {
  try {
    const res = await fetch('stocks/' + encodeURIComponent(sid) + '.json', {cache: 'no-cache'});
    return res.ok ? await res.json() : null;
  } catch (_) {
    return null;
  }
}

const SC_FILE_HISTORY_ERROR = '本機開檔讀不到 6～12 個月的長歷史，網站上正常。';

function scEsc(s) {
  return String(s ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
}
function scSigned(v, d) {
  if (v === null || v === undefined) return '—';
  const s = Math.abs(v).toFixed(d);
  return (v > 0 ? '+' : v < 0 ? '−' : '') + s;
}
function scLots(v) {
  if (v === null || v === undefined) return '—';
  return (v > 0 ? '+' : v < 0 ? '−' : '') + Math.abs(v).toLocaleString('en-US') + ' 張';
}
function scColor(v) {
  return v > 0 ? 'var(--ui-up)' : v < 0 ? 'var(--ui-down)' : 'var(--ui-ink-2)';
}
function scMaintenanceClass(value) {
  return Number.isFinite(value) && value < 130 ? 'margin-maint-alert' : '';
}
// 正負長條：正的往上、負的往下、null 是灰色細線（沒資料，不當 0）
function scBars(values, height, titles, label) {
  const nums = values.filter(v => v !== null && v !== undefined).map(Math.abs);
  const max = Math.max(...nums, 0) || 1;
  const half = height / 2;
  const cols = values.map((v, i) => {
    const t = titles && titles[i] ? ` title="${scEsc(titles[i])}"` : '';
    if (v === null || v === undefined) return `<span${t}><i class="sc-bar-missing" style="top:${half - 1}px;height:2px"></i></span>`;
    const h = Math.max(1, Math.abs(v) / max * (half - 2));
    const top = v >= 0 ? half - h : half;
    const direction = v > 0 ? 'up' : v < 0 ? 'down' : 'flat';
    return `<span${t}><i class="sc-bar-${direction}" style="top:${top.toFixed(1)}px;height:${h.toFixed(1)}px"></i></span>`;
  }).join('');
  return `<div class="sc-bars" role="img" aria-label="${scEsc(label || '')}" style="height:${height}px;grid-template-columns:repeat(${values.length},minmax(0,1fr))">`
    + `<b class="sc-zero" style="top:${half}px"></b>${cols}</div>`;
}
// 一般長條（只有正值，例如融資餘額）：從底部往上
function scColumns(values, height, titles, label) {
  const max = Math.max(...values.filter(v => v !== null && v !== undefined), 0) || 1;
  const cols = values.map((v, i) => {
    const t = titles && titles[i] ? ` title="${scEsc(titles[i])}"` : '';
    const h = v ? Math.max(1, v / max * (height - 2)) : 0;
    return `<span${t}><i style="top:${(height - h).toFixed(1)}px;height:${h.toFixed(1)}px;background:var(--ui-muted);opacity:.75"></i></span>`;
  }).join('');
  return `<div class="sc-bars" role="img" aria-label="${scEsc(label || '')}" style="height:${height}px;border-bottom:1px solid var(--ui-border);grid-template-columns:repeat(${values.length},minmax(0,1fr))">${cols}</div>`;
}
function scLine(values, height, label, paint = 'var(--ui-muted)') {
  const pts = values.map((v, i) => [i, v]).filter(p => p[1] !== null && p[1] !== undefined);
  if (pts.length < 2) return '';
  const vs = pts.map(p => p[1]);
  const lo = Math.min(...vs), hi = Math.max(...vs), span = (hi - lo) || 1;
  const n = values.length - 1 || 1;
  const d = pts.map(([i, v]) => `${(i / n * 1000).toFixed(1)},${(height - 3 - (v - lo) / span * (height - 6)).toFixed(1)}`).join(' ');
  return `<svg class="sc-line" role="img" aria-label="${scEsc(label || '')}" viewBox="0 0 1000 ${height}" preserveAspectRatio="none" style="height:${height}px">`
    + `<polyline points="${d}" fill="none" stroke="${paint}" stroke-width="2" vector-effect="non-scaling-stroke"/></svg>`;
}
function scPct(v) {
  return v === null || v === undefined ? '—' : Number(v).toFixed(2) + '%';
}
function scStreakText(n, buy, sell) {
  if (!n) return '—';
  return n > 0 ? `${buy} ${n} 天` : `${sell} ${-n} 天`;
}
"""

_SHARED_CSS = """
.sc-bars{position:relative;display:grid;gap:2px}
.sc-bars span{position:relative;min-width:0}
.sc-bars i{position:absolute;left:0;right:0;border-radius:2px}
.sc-bars i.sc-bar-up{background:var(--ui-up)}
.sc-bars i.sc-bar-down{background:var(--ui-down)}
.sc-bars i.sc-bar-flat{background:var(--ui-muted)}
.sc-bars i.sc-bar-missing{background:var(--ui-border)}
.margin-maint-alert{color:var(--ui-accent)}
.sc-zero{position:absolute;left:0;right:0;border-top:1px dashed var(--ui-border-strong)}
.sc-line{display:block;width:100%}
"""

STOCK_CARD_CSS = _SHARED_CSS + """
.sc-mini{display:grid;gap:8px;margin-top:12px;padding-top:10px;border-top:1px solid var(--ui-border)}
.sc-mini-head{display:flex;flex-wrap:wrap;align-items:baseline;gap:6px 10px}
.sc-mini-head b{font-size:.9rem}
.sc-mini-head small{color:var(--ui-ink-3);font-size:.68rem}
.sc-mini-row{display:grid;grid-template-columns:48px minmax(0,1fr) 150px;gap:10px;align-items:center;padding:8px 10px;background:var(--ui-panel-2);border-radius:6px}
.sc-mini-row>b{font-size:.8rem}
.sc-mini-row>div:last-child{color:var(--ui-ink-2);font-size:.72rem;font-variant-numeric:tabular-nums;line-height:1.45}
.sc-mini-link{justify-self:end;display:inline-flex;align-items:center;min-height:44px;padding:0 14px;border:1px solid var(--ui-border-strong);border-radius:6px;color:var(--ui-text);font-weight:700;text-decoration:none}
.sc-mini-link:hover,.sc-mini-link:focus-visible{background:var(--ui-surface-2);text-decoration:underline}
.sc-mini-loading{color:var(--ui-ink-3);font-size:.74rem}
@media (max-width:540px){.sc-mini-row{grid-template-columns:40px minmax(0,1fr);}.sc-mini-row>div:last-child{grid-column:1/-1}}
"""

STOCK_CARD_JS = r"""
async function loadStockChipsMini(stockData, fallbackHtml) {
  const box = document.getElementById('scChipsMini');
  if (!box) return;
  try {
    const p = await stockData;
    if (document.getElementById('scChipsMini') !== box) return;   // 卡片已經換了
    box.outerHTML = p ? renderStockChipsMini(p) : fallbackHtml || '';
  } catch (e) {
    box.outerHTML = fallbackHtml || '';
  }
}

function renderStockChipsMini(p) {
  const weeks = (p.holder && p.holder.weeks || []).slice(-8);
  const days = (p.inst && p.inst.days || []).slice(-20);
  const mdays = (p.margin && p.margin.days || []).slice(-20);
  const last = weeks[weeks.length - 1] || {};
  const s = p.summary || {};
  const asof = p.asof || {};
  const row = (name, chart, text) => `<div class="sc-mini-row"><b>${name}</b><div>${chart}</div><div>${text}</div></div>`;
  const inst = p.inst || {};
  const m = p.margin || {};
  const maintenance = `${m.maintenance_est ?? '—'}%`;
  const alert = scMaintenanceClass(m.maintenance_est);
  const rows = [
    weeks.length ? row('大戶', scBars(weeks.map(w => w.chg), 44, weeks.map(w => `${w.date} ${scSigned(w.chg, 2)}`), '大戶近 8 週每週增減'),
      `本週 <b style="color:${scColor(last.chg)}">${scSigned(last.chg, 2)}</b><br>4 週累計 <b style="color:${scColor(s.w4)}">${scSigned(s.w4, 2)}</b> · ${scPct(last.pct)}`) : '',
    days.length ? row('外資', scBars(days.map(d => d.foreign), 44, days.map(d => `${d.date} ${scLots(d.foreign)}`), '外資近 20 日每日買賣超'),
      `<b>${scStreakText(inst.foreign_streak, '連買', '連賣')}</b><br>20 日 ${scLots(inst.foreign_20)}`) : '',
    days.length ? row('投信', scBars(days.map(d => d.trust), 44, days.map(d => `${d.date} ${scLots(d.trust)}`), '投信近 20 日每日買賣超'),
      `<b>${scStreakText(inst.trust_streak, '連買', '連賣')}</b><br>20 日 ${scLots(inst.trust_20)}`) : '',
    mdays.length ? row('融資', scLine(mdays.map(d => d.margin), 44, '融資餘額近 20 日', 'var(--ui-muted)'),
      `${(m.balance ?? 0).toLocaleString('en-US')} 張 · 佔比 ${m.financed_pct ?? '—'}%<br>維持率（估）${alert ? `<span class="${alert}">${maintenance}</span>` : maintenance}`) : '',
  ].join('');
  return `<section class="sc-mini" aria-label="籌碼摘要">
    <div class="sc-mini-head"><b>籌碼</b><small>集保 ${scEsc(asof.holder || '—')} · ${p.market === 'emerging' ? '興櫃沒有法人、融資資料'
      : `法人 ${scEsc(asof.inst || '—')} · 融資 ${scEsc(asof.margin || '—')}`}</small></div>
    ${rows || '<div class="sc-mini-loading">這檔目前沒有籌碼資料</div>'}
    <a class="sc-mini-link" href="chips.html#stock=${encodeURIComponent(p.stock_id)}">完整籌碼 →</a>
  </section>`;
}
"""

STOCK_VIEW_CSS = _SHARED_CSS + """
body.stock-mode .section-nav{display:none}
body.stock-mode .workspace{grid-template-columns:minmax(0,1fr)}
body.stock-mode .main-content>:not(#stock-view){display:none}
.skv{display:grid;grid-template-columns:minmax(0,1fr);gap:18px;max-width:1240px;min-width:0}
.skv>*{min-width:0}
.skv small{font-size:.75rem}
.skv>.tv-chart-shell{margin:0}
.skv-pair{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:14px}
.skv-pair .tv-chart-shell{margin:4px 0}
.skv-pair .tv-chart-ranges button{white-space:nowrap}
@media(max-width:540px){
  .skv-pair .tv-chart-controls .tv-chart-ranges{gap:4px}
  .skv-pair .tv-chart-ranges button{padding-inline:4px;flex:1 0 auto}
  .skv-pair .tv-chart-ranges[data-chart=ranges]{flex:1 0 auto}
}
.skv-pair .tv-chart-controls{display:flex;flex-wrap:wrap;align-items:center;gap:8px}.skv-pair .tv-macd-params{margin-left:auto}
.skv-week .tv-chart-controls .tv-chart-ranges,.skv-day [data-chart-period=wk]{display:none}
.skv-week .tv-chart-controls:before{content:"週 K · 一年";display:flex;align-items:center;min-height:44px;font-weight:700}
.skv-kell{display:flex;flex-wrap:wrap;align-items:baseline;gap:6px 16px;color:var(--ui-muted);font-size:0.875rem}
.skv-kell strong{color:var(--ui-text);font-size:1rem}
.skv-selection:empty{display:none}
.skv-selection{font-size:0.875rem;color:var(--ui-text);border-left:3px solid #63cde4;padding-left:8px;margin:10px 0}
.skv-now,.skv-timeline{grid-column:1/-1}
.skv-now,.skv-timeline-head{display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;gap:4px 14px}
.skv-now{padding-top:10px;border-top:1px solid var(--ui-border);margin-top:12px}
.skv-now strong{font-size:1rem;line-height:1.6}
.skv-now label{display:flex;align-items:center;gap:8px;cursor:pointer;min-height:44px;font-size:0.875rem}
.skv-now input{width:18px;height:18px;margin:0;accent-color:var(--ui-text)}
.skv-timeline{border:1px solid var(--ui-border);border-radius:8px;padding:4px 16px 0;margin-bottom:12px}
.skv-timeline-head{padding:10px 0}
.skv-timeline small{font-size:0.8125rem;color:var(--ui-muted)}
.skv-timeline button{display:grid;grid-template-columns:92px minmax(230px,1fr) 2fr;align-items:center;gap:4px 10px;width:100%;min-height:48px;padding:9px 0;background:transparent;border:0;border-top:1px solid var(--ui-border);color:var(--ui-text);text-align:left;font:inherit;font-size:0.875rem;line-height:1.6;cursor:pointer}
.skv-timeline time{font:0.8125rem var(--ui-mono);font-variant-numeric:tabular-nums}
.skv-timeline button:hover,.skv-timeline button[aria-pressed=true]{background:var(--ui-surface-2)}
.skv-timeline button[aria-pressed=true] time{font-weight:700;text-decoration:underline}
.skv-timeline button:focus-visible,.skv-now input:focus-visible{outline:2px solid var(--ui-text);outline-offset:2px}
@media(max-width:820px){
  .skv-timeline{padding-inline:10px;margin-bottom:0}
  .skv-timeline button{grid-template-columns:minmax(0,1fr);gap:2px}
  .skv-week{grid-row:5}
}
@media(max-width:820px){.skv-pair{grid-template-columns:minmax(0,1fr)}.skv-week .tv-chart-controls:before{min-height:38px}.skv-pair .tv-chart-controls{min-height:0}}
.skv-sigs{grid-template-columns:repeat(auto-fit,minmax(min(240px,100%),1fr))}
.skv a{color:var(--ui-ink);text-decoration:underline;text-underline-offset:3px}
.skv-crumb{font-size:0.75rem;color:var(--ui-ink-2)}
.skv-head{display:flex;flex-wrap:wrap;align-items:flex-end;justify-content:space-between;gap:14px}
.skv-title{display:flex;flex-wrap:wrap;align-items:baseline;gap:6px 12px}
.skv-title h1{margin:0;font-size:1.5rem;font-weight:700}
.skv-title .id{color:var(--ui-ink-2);font-size:1rem}
.skv-watch{margin-left:auto;align-self:center;min-height:36px;padding:4px 14px;border:1px solid var(--ui-line);border-radius:999px;background:transparent;color:var(--ui-text);font:inherit;font-weight:700;cursor:pointer}
.skv-watch:hover,.skv-watch:focus-visible{border-color:var(--ui-ink-2)}
.skv-watch.active{border-color:var(--ui-text);background:var(--ui-line)}
.skv-title .px{font-size:1.5rem;font-weight:700;font-variant-numeric:tabular-nums}
.skv-meta{display:flex;flex-wrap:wrap;gap:4px 14px;font-size:0.8125rem;color:var(--ui-ink-2)}
.skv-more{min-height:36px;justify-self:start;padding:0 14px;border:1px solid var(--ui-border-strong);border-radius:var(--ui-radius);background:transparent;color:var(--ui-ink-2);font:inherit;font-weight:700;cursor:pointer}
.skv-h2{display:flex;flex-wrap:wrap;align-items:baseline;gap:6px 14px}
.skv-h2 h2{margin:0;font-size:1.125rem;font-weight:700}
.skv-h2 small{color:var(--ui-ink-3);font-size:0.75rem}
.skv-card{display:grid;gap:12px;padding:18px;background:var(--ui-panel);border:1px solid var(--ui-border);border-radius:var(--ui-radius);min-width:0}
.skv-card.ref h2{color:var(--ui-ink-2)}
.skv-stats{display:flex;flex-wrap:wrap;gap:10px}
.skv-stat{min-width:140px;padding:10px 14px;background:var(--ui-panel-2);border-radius:6px}
.skv-stat span{display:block;font-size:0.75rem;color:var(--ui-ink-2)}
.skv-stat b{display:block;font-size:1.5rem;font-weight:700;font-variant-numeric:tabular-nums}
.skv-stat small{display:block;font-size:0.75rem;color:var(--ui-ink-3)}
.skv-sigs{display:grid;gap:10px}
.skv-sig{display:grid;gap:4px;padding:12px 14px;background:var(--ui-panel);border:1px solid var(--ui-border);border-radius:6px}
.skv-sig b{font-size:1rem;color:var(--ui-text)}
.skv-sig p{margin:0;font-size:0.75rem;color:var(--ui-ink-2)}
.skv-observe{font-size:0.75rem;padding:1px 7px;border:1px dashed var(--ui-border-strong);border-radius:999px;color:var(--ui-ink-2)}
.skv-label{font-size:0.75rem;color:var(--ui-ink-2)}
.skv-axis{display:grid;gap:2px;font-size:0.75rem;color:var(--ui-ink-3);text-align:center;font-variant-numeric:tabular-nums}
.skv-axis span{overflow:visible;white-space:nowrap}
.skv-line{background:var(--ui-panel-2);border-radius:6px}
.skv-table-wrap{overflow-x:auto}
.skv table{width:100%;border-collapse:collapse;font-size:0.8125rem;font-variant-numeric:tabular-nums}
.skv th,.skv td{padding:6px 8px;border-bottom:1px solid var(--ui-border);text-align:right;white-space:nowrap}
.skv th{color:var(--ui-ink-2);font-size:0.75rem;font-weight:500;border-bottom-color:var(--ui-border)}
.skv th:first-child,.skv td:first-child,.skv th.l,.skv td.l{text-align:left}
.skv th button{all:unset;cursor:pointer}.skv th button:hover,.skv th button:focus-visible{color:var(--ui-ink);text-decoration:underline}
.skv th[aria-sort]:not([aria-sort="none"]){color:var(--ui-muted)}
.skv tr.me td{background:var(--ui-surface-2)}
.skv tr.me a{font-weight:700}
.skv-peer a{color:var(--ui-ink)}
.skv-note{margin:0;font-size:0.75rem;color:var(--ui-ink-3)}
.skv-backtest{margin:0;padding-left:1.3em;color:var(--ui-ink-2);font-size:0.875rem;line-height:1.65}
.skv-empty{padding:16px;border:1px dashed var(--ui-border-strong);border-radius:6px;color:var(--ui-ink-2);text-align:center}
@media (max-width:540px){.skv-title h1{font-size:1.5rem}}
""" + KELL_PLAN_CSS

STOCK_VIEW_HTML = '<section id="stock-view" class="skv" hidden aria-live="polite"></section>'

STOCK_VIEW_JS = "const SKV_NAMES = " + json.dumps(SIGNAL_NAMES, ensure_ascii=False) + ";\n" + KELL_PLAN_JS + r"""
// chips.html#stock=代號：個股籌碼頁（2026-11-30）。資料點開才讀 stocks/<代號>.json＋stocks/_sectors.json。
let _skvSectors = null, _skvSort = {key: 'inst_ratio', asc: false}, _skvPayload = null, _skvAllWeeks = false;
let _skvRequest = 0;
const _SKV_ID = /^[0-9A-Za-z]{1,10}$/;

function _skvHashId() {
  const h = decodeURIComponent(location.hash.slice(1));
  return h.startsWith('stock=') ? h.slice(6).trim() : null;
}

function hideStockView() {
  if (!document.body.classList.contains('stock-mode')) return;
  _skvRequest++;
  destroyStockChart();
  _skvPayload = null;
  document.body.classList.remove('stock-mode');
  const v = document.getElementById('stock-view');
  if (v) { v.hidden = true; v.innerHTML = ''; }
}

async function _skvSectorsData() {
  if (_skvSectors) return _skvSectors;
  try {
    const r = await fetch('stocks/_sectors.json', {cache: 'no-cache'});
    _skvSectors = r.ok ? await r.json() : {};
  } catch (e) { _skvSectors = {}; }
  return _skvSectors;
}

function _skvShell(inner) {
  return `<div class="skv-crumb"><a href="#tab-margin">← 回全市場籌碼</a> / 個股籌碼</div>${inner}`;
}

async function showStockView(id) {
  const v = document.getElementById('stock-view');
  if (!v) return;
  const request = ++_skvRequest;
  destroyStockChart();
  _skvPayload = null;
  document.body.classList.add('stock-mode');
  v.hidden = false;
  if (!_SKV_ID.test(id)) {
    v.innerHTML = _skvShell(`<div class="skv-empty">找不到「${scEsc(id)}」的籌碼資料，請用上方搜尋框查其他個股</div>`);
    return;
  }
  v.innerHTML = _skvShell(`<div class="skv-empty">${scEsc(id)} 籌碼載入中…</div>`);
  let jsonRead = false;
  try {
    const [res, sectors] = await Promise.all([fetch('stocks/' + id + '.json', {cache: 'no-cache'}), _skvSectorsData()]);
    if (!res.ok) throw new Error(res.status);
    const payload = await res.json();
    jsonRead = true;
    if (request !== _skvRequest || _skvHashId() !== id) return;
    _skvPayload = payload;
    _skvAllWeeks = false;
    v.innerHTML = _skvShell(renderStockView(payload, sectors[payload.sector] || []));
    _skvBindWatch(v);
    _skvBindPlan(v, payload);
    const paired = payload.market !== 'emerging' && !!payload.wk?.length;
    renderStockKChart(paired ? v.querySelector('.skv-day') : v, {payload, paired, initialMonths:3, market: payload.market || ''});
    if (paired) renderStockKChart(v.querySelector('.skv-week'), {
      payload, paired, weekly:true, keep:(chart,observer)=>{ _weekChart={chart,observer}; }
    });
    window.scrollTo(0, 0);
  } catch (e) {
    if (request !== _skvRequest || _skvHashId() !== id) return;
    const message = !jsonRead && location.protocol === 'file:' ? SC_FILE_HISTORY_ERROR
      : `找不到「${scEsc(id)}」的籌碼資料，請用上方搜尋框查其他個股`;
    v.innerHTML = _skvShell(`<div class="skv-empty">${message}</div>`);
  }
}

function _skvStat(label, value, color, note, valueClass = '') {
  const attrs = valueClass ? ` class="${valueClass}"` : color ? ` style="color:${color}"` : '';
  return `<div class="skv-stat"><span>${label}</span><b${attrs}>${value}</b>${note ? `<small>${note}</small>` : ''}</div>`;
}

function _skvAxis(labels, every) {
  const n = labels.length;
  return `<div class="skv-axis" style="grid-template-columns:repeat(${n},minmax(0,1fr))">`
    + labels.map((l, i) => `<span>${i % every === every - 1 || i === n - 1 ? scEsc(l.slice(5).replace('-', '/')) : ''}</span>`).join('') + '</div>';
}

function _skvSignals(p) {
  const asof = p.asof || {};
  const basis = p.adj_missing ? '原始價' : '還原價';
  const r10 = p.summary?.r10;
  const cards = (p.signals || []).map(s => {
    // v3 已發布的 JSON 可能保留舊標題。明細中的四週股價仍按原期間顯示。
    const title = SKV_NAMES[s.key] || s.name;
    const ten = s.key === 'price_up_holder_down' && r10 != null ? `近 10 日股價 ${scSigned(r10, 1)}%。` : '';
    return `<div class="skv-sig"><b>${scEsc(title)}</b><p>${ten}${scEsc(s.detail)}</p></div>`;
  }).join('');
  return `<section aria-labelledby="skv-sig-h" style="display:grid;gap:10px"><div class="skv-h2"><h2 id="skv-sig-h">價量籌碼對照</h2><span class="skv-observe">觀察用 · 門檻未回測</span></div><small>股價用${basis}，10 日截至 ${scEsc(asof.inst || asof.price || "—")}，4 週截至 ${scEsc(asof.holder || "—")}</small><div class="skv-sigs">${cards}</div></section>`;
}

function _skvHolder(p) {
  const weeks = (p.holder && p.holder.weeks) || [];
  if (!weeks.length) return `<section class="skv-card"><div class="skv-h2"><h2>大戶每週增減</h2></div><div class="skv-empty">這檔沒有集保資料</div></section>`;
  const last = weeks[weeks.length - 1];
  let run = 0;
  for (let i = weeks.length - 1; i >= 0 && weeks[i].chg !== null && Math.sign(weeks[i].chg) === Math.sign(last.chg) && last.chg; i--) run++;
  const runText = run ? `連 ${run} 週${last.chg > 0 ? '增加' : '減少'}` : '';
  const pcts = weeks.map(w => w.pct).filter(v => v !== null);
  const low = Math.min(...pcts);
  const lowWeek = weeks.find(w => w.pct === low);
  const s = p.summary || {};
  const dates = weeks.map(w => w.date);
  const rows = (_skvAllWeeks ? weeks : weeks.slice(-8)).slice().reverse().map(w => `<tr><td>${scEsc(w.date)}</td>`
    + `<td>${scPct(w.pct)}</td><td style="color:${scColor(w.chg)};font-weight:700">${scSigned(w.chg, 2)}</td>`
    + `<td>${scPct(w.pct1000)}</td><td style="color:${scColor(w.chg1000)}">${scSigned(w.chg1000, 2)}</td>`
    + `<td>${w.cnt ?? '—'}</td><td style="color:${scColor(w.cnt_chg)}">${scSigned(w.cnt_chg, 0)}</td></tr>`).join('');
  return `<section class="skv-card" aria-labelledby="skv-holder-h">
    <div class="skv-h2"><h2 id="skv-holder-h">大戶每週增減</h2><small>集保 · 近 ${weeks.length} 週 · 資料日 ${scEsc(last.date)}</small></div>
    <div class="skv-stats">
      ${_skvStat('本週（400 張以上）', scSigned(last.chg, 2), scColor(last.chg), '百分點' + (runText ? ' · ' + runText : ''))}
      ${_skvStat('4 週累計', scSigned(s.w4, 2), scColor(s.w4), '百分點')}
      ${_skvStat('大戶比例', scPct(last.pct), null, lowWeek ? `${weeks.length} 週低點 ${scPct(low)}（${lowWeek.date.slice(5)}）` : '')}
      ${_skvStat('本週（千張大戶）', scSigned(last.chg1000, 2), scColor(last.chg1000), last.pct1000 === null ? '' : `百分點 · 比例 ${scPct(last.pct1000)}`)}
    </div>
    <div class="skv-label">400 張以上 · 每週增減（百分點）</div>
    ${scBars(weeks.map(w => w.chg), 120, weeks.map(w => `${w.date} ${scSigned(w.chg, 2)}`), '400 張以上大戶每週增減')}
    <div class="skv-label">千張大戶 · 每週增減（灰線＝沒有分級資料）</div>
    ${scBars(weeks.map(w => w.chg1000), 120, weeks.map(w => `${w.date} ${scSigned(w.chg1000, 2)}`), '千張大戶每週增減')}
    ${_skvAxis(dates, 4)}
    <div class="skv-label">大戶比例（輔助）</div>
    <div class="skv-line">${scLine(weeks.map(w => w.pct), 70, '大戶比例走勢')}</div>
    <div class="skv-table-wrap"><table><caption class="skv-note" style="text-align:left;padding-bottom:6px">逐週明細（新到舊）</caption>
      <thead><tr><th>週</th><th>大戶比例</th><th>週增減</th><th>千張比例</th><th>千張週增減</th><th>大戶人數</th><th>人數增減</th></tr></thead>
      <tbody>${rows}</tbody></table></div>
    ${weeks.length > 8 ? `<button type="button" class="skv-more" onclick="skvToggleWeeks()">${_skvAllWeeks ? '只看前 8 週' : `展開全部 ${weeks.length} 週`}</button>` : ''}
    <p class="skv-note">單週增減只當原始資料：2026-11-09 回測（45 週，未分級）。價量籌碼對照列出 4 週累計。股東總人數尚未收錄。</p>
  </section>`;
}

function _skvMargin(p) {
  const m = p.margin || {};
  const days = m.days || [];
  if (!days.length) return `<section class="skv-card"><div class="skv-h2"><h2>融資融券</h2></div><div class="skv-empty">這檔沒有融資融券資料</div></section>`;
  const max = Math.max(...days.map(d => d.margin));
  const peak = days.find(d => d.margin === max);
  const last = days[days.length - 1];
  const maint = m.maintenance_est;
  return `<section class="skv-card" aria-labelledby="skv-margin-h">
    <div class="skv-h2"><h2 id="skv-margin-h">融資融券</h2><small>近 ${days.length} 日 · 資料日 ${scEsc(m.date)}</small></div>
    <div class="skv-stats">
      ${_skvStat('融資餘額', last.margin.toLocaleString('en-US') + ' 張', null, `${days.length} 日高點 ${max.toLocaleString('en-US')}（${peak.date.slice(5)}）`)}
      ${_skvStat('融資佔比', (m.financed_pct ?? '—') + '%', null, '融資股數 ÷ 發行股數')}
      ${_skvStat('融資維持率（估）', maint === null ? '—' : maint + '%', null, '估計值，130% 追繳', scMaintenanceClass(maint))}
      ${_skvStat('融券餘額 · 券資比', `${last.short.toLocaleString('en-US')} 張 · ${m.short_ratio ?? '—'}%`, null, '')}
    </div>
    <div class="skv-label">融資餘額（張）</div>
    ${scColumns(days.map(d => d.margin), 110, days.map(d => `${d.date} 融資 ${d.margin.toLocaleString('en-US')} 張`), '融資餘額每日')}
    ${_skvAxis(days.map(d => d.date), 10)}
  </section>`;
}

const _SKV_COLS = [
  ['r10', '近 10 日', v => scSigned(v, 1) + (v === null ? '' : '%')],
  ['inst_ratio', '法人買超量比', v => scSigned(v, 1) + (v === null ? '' : '%')],
  ['wk', '大戶週增減', v => scSigned(v, 2)],
  ['w4', '4 週大戶占比變化', v => scSigned(v, 2)],
  ['margin10', '融資 10 日', v => scSigned(v, 1) + (v === null ? '' : '%')],
];
// 法人買超量比：20 日均量 < 300 張（low_volume）排在一般股票後面——量少時一點買超就把比例放大（2026-12-01 Cody）
function _skvLowLast(key) {
  return (a, b) => key === 'inst_ratio' ? Number(!!a.low_volume) - Number(!!b.low_volume) : 0;
}

function _skvRank(rows, key, id) {
  const ok = rows.filter(r => r[key] !== null && r[key] !== undefined).sort((a, b) => _skvLowLast(key)(a, b) || b[key] - a[key]);
  const i = ok.findIndex(r => r.stock_id === id);
  return i < 0 ? '—' : `第 ${i + 1}／${rows.length}`;
}

function _skvPeers(p, rows) {
  if (!p.sector || !rows.length) return '';
  const {key, asc} = _skvSort;
  const sorted = rows.slice().sort((a, b) => {
    const av = a[key], bv = b[key];
    if (av === null || av === undefined) return 1;
    if (bv === null || bv === undefined) return -1;
    return _skvLowLast(key)(a, b) || (asc ? av - bv : bv - av);
  });
  const head = _SKV_COLS.map(([k, label]) => {
    const sort = k === key ? (asc ? 'ascending' : 'descending') : 'none';
    return `<th aria-sort="${sort}"><button type="button" onclick="skvSortBy('${k}')">${label}${k === key ? (asc ? ' ▲' : ' ▼') : ''}</button></th>`;
  }).join('');
  const body = sorted.map((r, i) => `<tr class="${r.stock_id === p.stock_id ? 'me' : ''}"><td>${i + 1}</td>`
    + `<td class="l skv-peer"><a href="#stock=${encodeURIComponent(r.stock_id)}">${scEsc(r.name)}</a> <small style="color:var(--ui-ink-3)">${scEsc(r.stock_id)}</small></td>`
    + _SKV_COLS.map(([k, , fmt]) => k === 'inst_ratio' && r.low_volume
      ? `<td style="color:var(--ui-ink-3)" title="20 日均量 ${r.avg_vol20 ?? '—'} 張">${fmt(r[k])} <small>量少</small></td>`
      : `<td style="color:${scColor(r[k])}">${fmt(r[k])}</td>`).join('')
    + '</tr>').join('');
  return `<section class="skv-card" aria-labelledby="skv-peer-h">
    <div class="skv-h2"><h2 id="skv-peer-h">同族群比較 · ${scEsc(p.sector)}</h2>
      <small style="font-size:0.8125rem;color:var(--ui-ink-2)">法人買超量比 <b style="color:var(--ui-ink)">${_skvRank(rows, 'inst_ratio', p.stock_id)}</b> · 4 週大戶占比變化 <b style="color:var(--ui-ink)">${_skvRank(rows, 'w4', p.stock_id)}</b></small></div>
    <div class="skv-table-wrap"><table><thead><tr><th>#</th><th class="l">股票</th>${head}</tr></thead><tbody>${body}</tbody></table></div>
    <p class="skv-note">本檔近 10 日股價用${p.adj_missing ? "原始價" : "還原價"}，截至 ${scEsc(p.asof?.inst || p.asof?.price || "—")}。法人買超量比＝外資＋投信近 10 日合計 ÷ 近 20 日均量；均量不到 300 張標「量少」、排在後面。只比主族群。點股票切換到那檔的籌碼頁。</p>
  </section>`;
}

function skvSortBy(key) {
  _skvSort = _skvSort.key === key ? {key, asc: !_skvSort.asc} : {key, asc: false};
  // 局部更新，保留 K 線的週期、捲動位置與圖表實例。
  const section = document.getElementById('skv-peer-h').closest('section');
  section.outerHTML = _skvPeers(_skvPayload, _skvSectors[_skvPayload.sector]);
}

function _skvInst(p) {
  const inst = p.inst || {};
  const days = inst.days || [];
  const fp = p.foreign_pct || [];
  if (!days.length) return `<section class="skv-card ref"><div class="skv-h2"><h2>參考 · 三大法人</h2></div><div class="skv-empty">這檔沒有三大法人資料</div></section>`;
  const t = k => days.map(d => `${d.date} ${scLots(d[k])}`);
  const rows = days.slice().reverse().map(d => `<tr><td>${scEsc(d.date)}</td>`
    + ['foreign', 'trust', 'dealer'].map(k => `<td style="color:${scColor(d[k])}">${scLots(d[k])}</td>`).join('')
    + `<td style="color:${scColor(d.foreign + d.trust + d.dealer)}">${scLots(d.foreign + d.trust + d.dealer)}</td></tr>`).join('');
  const fpFirst = fp.length ? fp[0] : null, fpLast = fp.length ? fp[fp.length - 1] : null;
  return `<section class="skv-card ref" aria-labelledby="skv-inst-h">
    <div class="skv-h2"><h2 id="skv-inst-h">參考 · 三大法人</h2><small>近 ${days.length} 日 · 資料日 ${scEsc(inst.date)}</small></div>
    <div class="skv-stats">
      ${_skvStat('外資', scStreakText(inst.foreign_streak, '連買', '連賣'), '', '20 日 ' + scLots(inst.foreign_20))}
      ${_skvStat('投信', scStreakText(inst.trust_streak, '連買', '連賣'), '', '20 日 ' + scLots(inst.trust_20))}
      ${fpLast ? _skvStat('外資持股比例', fpLast.pct + '%', null, `${fp.length} 日前 ${fpFirst.pct}%`) : ''}
    </div>
    <div class="skv-label">外資 · 每日買賣超（張）</div>${scBars(days.map(d => d.foreign), 90, t('foreign'), '外資每日買賣超')}
    <div class="skv-label">投信 · 每日買賣超（張）</div>${scBars(days.map(d => d.trust), 90, t('trust'), '投信每日買賣超')}
    <div class="skv-label">自營商 · 每日買賣超（張）</div>${scBars(days.map(d => d.dealer), 60, t('dealer'), '自營商每日買賣超')}
    ${_skvAxis(days.map(d => d.date), 10)}
    ${fp.length > 1 ? `<div class="skv-label">外資持股比例</div><div class="skv-line">${scLine(fp.map(x => x.pct), 60, '外資持股比例走勢')}</div>` : ''}
    <details><summary class="skv-label" style="cursor:pointer">逐日明細</summary>
      <div class="skv-table-wrap"><table><thead><tr><th>日期</th><th>外資</th><th>投信</th><th>自營商</th><th>合計</th></tr></thead><tbody>${rows}</tbody></table></div></details>
  </section>`;
}

const _SKV_BRANCH_COLOR = {'離場': 'var(--ui-down,#37B25C)', '減碼': 'var(--ui-muted)', '續抱': 'var(--ui-up,#E6432F)', '進出不大': 'var(--ui-ink-3,#636B80)'};

function _skvLotsCell(v) {
  return v === null || v === undefined ? '<td style="color:var(--ui-ink-3,#636B80)">—</td>'
    : `<td style="color:${scColor(v)}">${scSigned(v, 0)}</td>`;
}

function _skvBranchStatus(s) {
  return `<td class="l"><b style="color:${_SKV_BRANCH_COLOR[s] || 'inherit'}">${scEsc(s)}</b></td>`;
}

function _skvBranchSummary(c) {
  return ['離場', '減碼', '續抱', '進出不大'].filter(s => c[s]).map(s => `${s} ${c[s]}`).join('、') || '—';
}

function _skvBranchBacktest(bt) {
  if (!bt?.rows?.length) return '';
  const rows = bt.rows.map(r => {
    const proven = r.grade === '可信';
    const comparison = scEsc((r.comparison || '').replace('{days}', bt.days));
    const diff = proven ? comparison + (r.diff < 0 ? '少 ' : '多 ') + Math.abs(r.diff).toFixed(2)
      : scSigned(r.diff, 2);
    return `<li>${scEsc(r.label)}：${diff}%（t ${scSigned(r.t, 2)}，${scEsc(r.grade)}）${proven ? '' : '，不當依據'}</li>`;
  });
  return `<ul class="skv-backtest">${rows.join('')}</ul>`;
}

function _skvBranch(p) {
  const b = p.branch;
  if (!b) return '';
  const md = s => scEsc(String(s).slice(5).replace('-', '/'));
  const bt = b.backtest;
  const title = bt?.rows?.length ? `回測 ${scEsc(bt.date)}（${scEsc(bt.days)} 日，按月群集 t）` : '回測結果見研究報表';
  const head = `<div class="skv-h2"><h2 id="skv-branch-h">分點</h2><span class="skv-observe">${title}</span></div>${_skvBranchBacktest(bt)}`;
  const per = b.periods;
  const dates = `<div class="skv-meta"><span>底部 ${md(per.base[0])}～${md(per.base[1])}（低點 ${b.low.price}）</span>`
    + `<span>上漲段 ${md(per.rally[0])}～${md(per.rally[1])}（+${b.gain}%，${b.up_days} 日，高點 ${b.high.price}）</span>`
    + `<span>拉回＋反彈 ${md(per.after[0])}～${md(per.after[1])}（離高點 ${b.from_high}%，拉回低點 ${md(b.pullback_low_date)}）</span></div>`;
  const note = `<p class="skv-note">資料來源：${scEsc(b.source)}，只有各期間前 15 名買超／賣超分點，量小的分點看不到；資料日 ${md(b.asof)}。`
    + `離場＝拉回＋反彈期間賣超 ≥ 先前累計買超一半；減碼＝有賣但不到一半；續抱＝還在買；進出不大＝沒進前 15。</p>`;
  if (b.error) return `<section class="skv-card" aria-labelledby="skv-branch-h">${head}${dates}<div class="skv-empty">${scEsc(b.error)}（${md(b.asof)}）</div>${note}</section>`;
  const bottom = b.bottom.length
    ? `<div class="skv-table-wrap"><table><thead><tr><th class="l">分點</th><th>底部買超</th><th>上漲段買超</th><th>拉回＋反彈</th><th class="l">狀態</th></tr></thead><tbody>`
      + b.bottom.map(r => `<tr><td class="l">${scEsc(r.broker)}</td>${_skvLotsCell(r.base)}${_skvLotsCell(r.rally)}${_skvLotsCell(r.after)}${_skvBranchStatus(r.status)}</tr>`).join('')
      + '</tbody></table></div>'
    : '<div class="skv-empty">底部與上漲段都買超的分點：無</div>';
  const pushers = `<div class="skv-table-wrap"><table><thead><tr><th class="l">分點</th><th>上漲段買超</th><th>拉回＋反彈</th><th class="l">狀態</th></tr></thead><tbody>`
    + b.pushers.map(r => `<tr><td class="l">${scEsc(r.broker)}${r.also_bottom ? ' <small style="color:var(--ui-muted)">也是底部收籌碼</small>' : ''}</td>${_skvLotsCell(r.rally)}${_skvLotsCell(r.after)}${_skvBranchStatus(r.status)}</tr>`).join('')
    + '</tbody></table></div>';
  const sum = `<p style="margin:0;font-size:0.875rem">底部收籌碼 ${b.bottom.length} 家：${_skvBranchSummary(b.summary.bottom)}；上漲段推升 ${b.pushers.length} 家：${_skvBranchSummary(b.summary.pushers)}</p>`;
  return `<section class="skv-card" aria-labelledby="skv-branch-h">${head}${dates}${sum}
    <div class="skv-label">① 底部收籌碼分點（底部與上漲段都買超，張）</div>${bottom}
    <div class="skv-label">② 上漲段推升分點（上漲段買超前 15，張）</div>${pushers}${note}</section>`;
}

function _skvInsider(p) {
  const rows = p.insider || [];
  if (!rows.length) return '';
  const fmt = v => v === null || v === undefined ? '—' : Number(v).toLocaleString('en-US');
  const body = rows.slice().reverse().map(r => `<tr><td>${scEsc(r.date)}</td><td>${fmt(r.company_shares)}</td><td>${r.company_pledge_pct ?? '—'}%</td>`
    + `<td>${fmt(r.major_holder_shares)}</td><td>${r.major_holder_pledge_pct ?? '—'}%</td></tr>`).join('');
  return `<section class="skv-card ref" aria-labelledby="skv-insider-h">
    <div class="skv-h2"><h2 id="skv-insider-h">參考 · 董監持股</h2><span class="evid evid-unproven">待驗證</span></div>
    <div class="skv-table-wrap"><table><thead><tr><th>申報月</th><th>董監持股</th><th>董監質押</th><th>其他內部人持股</th><th>其他內部人質押</th></tr></thead><tbody>${body}</tbody></table></div>
    <p class="skv-note">「其他內部人」含經理人等非董監頭銜（爬蟲分類），不只大股東。</p>
  </section>`;
}

// 加入自選（2026-12-18）：跟首頁、自選頁同一個 localStorage key；興櫃不在首頁，只能從這裡加
const _SKV_WATCH_KEY = 'tw-sector-watchlist-v1';
function _skvWatchList() {
  try { const v = JSON.parse(localStorage.getItem(_SKV_WATCH_KEY) || '[]'); return Array.isArray(v) ? v.map(String) : []; }
  catch (_) { return []; }
}
function _skvWatchButton(p) {
  return `<button type="button" class="skv-watch" data-skv-watch="${scEsc(p.stock_id)}" aria-pressed="false">＋自選</button>`;
}
function _skvWatchSync(button) {
  const on = _skvWatchList().includes(String(button.dataset.skvWatch));
  button.textContent = on ? '★ 已在自選' : '＋自選';
  button.classList.toggle('active', on);
  button.setAttribute('aria-pressed', String(on));
}
function _skvBindWatch(root) {
  if (!root || typeof root.querySelectorAll !== 'function') return;
  root.querySelectorAll('[data-skv-watch]').forEach(button => {
    _skvWatchSync(button);
    button.addEventListener('click', () => {
      const id = String(button.dataset.skvWatch), ids = _skvWatchList();
      try { localStorage.setItem(_SKV_WATCH_KEY, JSON.stringify(ids.includes(id) ? ids.filter(x => x !== id) : [...ids, id])); } catch (_) {}
      _skvWatchSync(button);
    });
  });
}

// 興櫃（2026-12-18，spec 2026-12-18-emerging-stocks.md §4）：價格是成交均價；集保有就顯示，其他籌碼興櫃沒有
function _skvEmergingView(p) {
  const pct = p.change_pct;
  const arrow = pct > 0 ? '▲' : pct < 0 ? '▼' : '─';
  const asof = p.asof || {};
  const missing = ['三大法人', '融資融券', '董監持股', '分點'].map(name =>
    `<div class="skv-stat"><span>${name}</span><b>—</b><small>興櫃沒有這項資料</small></div>`).join('');
  return `<div class="skv-head"><div style="display:grid;gap:6px">
      <div class="skv-title"><h1>${scEsc(p.name)}</h1><span class="id">${scEsc(p.stock_id)} · 興櫃</span>
        <span class="px">${p.close === null ? '—' : Number(p.close).toLocaleString('en-US')}</span>
        <span style="color:${scColor(pct)};font-weight:700">${arrow} ${scSigned(pct, 2)}%</span>${_skvWatchButton(p)}</div>
      <div class="skv-meta"><span>均價 ${scEsc(asof.price || '—')}</span><span>集保 ${scEsc(asof.holder || '—')}</span>
        <span>漲跌＝成交均價對前一日均價</span></div>
    </div></div>
    ${stockKChartHTML(p.name)}
    ${_skvEmergingPlan(p)}
    ${_skvHolder(p)}
    <section class="skv-card"><div class="skv-h2"><h2>其他籌碼</h2></div><div class="skv-stats">${missing}</div></section>`;
}

function _skvSecondary(p) {
  if (!Array.isArray(p.secondary)) return '';
  return p.secondary.map(name => `<span>副族群 <a href="index.html#meta=${encodeURIComponent(name)}">${scEsc(name)} →</a></span>`).join('');
}

function _skvCharts(p) {
  if (!p.wk?.length) return stockKChartHTML(p.name) + _skvPlan(p);
  const k=p.kell?.date===p.asof?.price ? p.kell : null;
  const {recent,extra}=kellMarks(k);
  const latest=recent.at(-1);
  const row=m=>`<button type="button" data-kell-day="${scEsc(m.day)}" data-kell-name="${scEsc(m.plain)}" aria-pressed="false">
    <time>${scEsc(m.day)}</time><b>${scEsc(m.text)}</b>
    ${m.note?' <small>'+scEsc(m.note)+'</small>':''}</button>`;
  return `<div class="skv-kell"><strong>${scEsc(k?.summary||'—')}</strong>
    <span>距 10 週 EMA ${weekDistance(k?.week)}${k?.partial?' · 本週進行中':''}</span>
    <span>Kell 算到 ${k?scEsc(k.date.slice(5).replace('-','/'))+' 收盤':'—'}</span>
    ${k?.liquid===false?'<span>前 20 日均成交值不到 1 億元 · 不在回測範圍</span>':''}
    <span>階段與門檻為本專案定義 · <b style="color:${MA_COLORS[10]}">EMA 10</b> ／ <b style="color:${MA_COLORS[20]}">EMA 20</b></span></div>
    <div class="skv-pair">
    <div class="skv-now"><strong>目前：${latest?scEsc(latest.plain+' · '+latest.day):'—'}</strong>
      <label><input type="checkbox" data-kell-all autocomplete="off">顯示全部標記</label></div>
    <div class="skv-day">${stockKChartHTML(p.name)}</div>
    <div class="skv-week">${stockKChartHTML(p.name,{ids:false})}</div>
    ${_skvPlan(p)}
    <section class="skv-timeline" aria-label="Kell 階段時間表">
      <div class="skv-timeline-head"><strong>本輪時間表</strong><small>點選一列，標亮當天的日 K 棒</small></div>
      ${recent.map(row).join('')||'—'}
      <div data-kell-extra hidden><div class="skv-timeline-head"><strong>歷次階段與最近的 K 棒型態</strong></div>
      ${extra.map(row).join('')||'—'}</div>
    </section></div>`;
}

function renderStockView(p, sectorRows) {
  if (p.market === 'emerging') return _skvEmergingView(p);
  const pct = p.change_pct;
  const arrow = pct > 0 ? '▲' : pct < 0 ? '▼' : '─';
  const asof = p.asof || {};
  const market = p.exchange === 'TWSE' ? '上市' : p.exchange === 'TPEx' ? '上櫃' : '';
  const sector = p.sector ? `<span>主族群 <a href="index.html#meta=${encodeURIComponent(p.sector)}">${scEsc(p.sector)} →</a></span>` : '';
  return `<div class="skv-head"><div style="display:grid;gap:6px">
      <div class="skv-title"><h1>${scEsc(p.name)}</h1><span class="id">${scEsc(p.stock_id)}${market ? ' · ' + market : ''}</span>
        <span class="px">${fmtPrice(p.close)}</span>
        <span style="color:${scColor(pct)};font-weight:700">${arrow} ${scSigned(pct, 2)}%</span>${_skvWatchButton(p)}</div>
      <div class="skv-meta">${sector}${_skvSecondary(p)}<span>行情 ${scEsc(asof.price || '—')}</span><span>三大法人 ${scEsc(asof.inst || '—')}</span><span>融資 ${scEsc(asof.margin || '—')}</span><span>集保 ${scEsc(asof.holder || '—')}</span></div>
    </div></div>
    ${_skvCharts(p)}
    ${_skvSignals(p)}${_skvHolder(p)}${_skvMargin(p)}${_skvPeers(p, sectorRows)}${_skvInst(p)}${_skvBranch(p)}${_skvInsider(p)}`;
}

function skvToggleWeeks() {
  _skvAllWeeks = !_skvAllWeeks;
  document.getElementById('skv-holder-h').closest('section').outerHTML = _skvHolder(_skvPayload);
}

function _skvRoute() {
  const id = _skvHashId();
  if (id !== null) { showStockView(id); return; }
  if (document.body.classList.contains('stock-mode')) {
    hideStockView();
    const h = location.hash.slice(1);
    if (typeof switchTab === 'function') switchTab(_tabs.includes(h) ? h : 'tab-margin');
  }
}
window.addEventListener('hashchange', _skvRoute);
_skvRoute();
"""
