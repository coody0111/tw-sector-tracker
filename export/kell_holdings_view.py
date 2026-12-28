"""我的研究「持股檢查」（規格 docs/design/specs/2026-12-24-kell-trade-plan.md §13）。

HOLDINGS_CORE_JS：儲存、停損判斷、合計，個股頁的風險試算也用同一份（由 kell_plan_view 帶入）。
HOLDINGS_PAGE_JS：我的研究頁的畫面。使用者填的都只存在瀏覽器，不送出、不進網址、不寫 log。
"""
import json

from recommend.ticks import _TICKS, tick_size

HOLDINGS_CORE_JS = r"""
const KH_KEY = 'tw-kell-holdings-v1', KH_VERSION = 1;
const KH_STREAK = 5, KH_NEAR = .01, KH_RISK_CAP = .03, KH_EPS = 1e-9;   // 5 筆、1% 是本專案定義
const KH_TICKS = %TICKS%, KH_TOP_TICK = %TOP_TICK%;                      // 同 recommend/ticks.py（測試會對）
const khTick = p => (KH_TICKS.find(([upper]) => p < upper) || [0, KH_TOP_TICK])[1];
function khTickDown(p) {
  const t = khTick(p - KH_EPS), out = Number(((Math.ceil(p / t - 1e-6) - 1) * t).toFixed(2));
  return out > 0 ? out : null;
}
function khTickFloor(p) { const t = khTick(p); return Number((Math.floor(p / t + 1e-6) * t).toFixed(2)); }

// 讀不懂、版本不同、任何一列不合理都回 null：不猜、不修、不清掉原本的資料
function khParse(text) {
  let s; try { s = JSON.parse(text); } catch (_) { return null; }
  const day = d => typeof d === 'string' && /^\d{4}-\d\d-\d\d$/.test(d), maybe = d => d == null || day(d);
  const plus = n => typeof n === 'number' && Number.isFinite(n) && n > 0;
  if (!s || s.v !== KH_VERSION || typeof s.cash !== 'string' || !Array.isArray(s.rows) || !Array.isArray(s.sold)) return null;
  const good = r => r && typeof r.id === 'string' && /^[0-9A-Z]{4,6}$/.test(r.id) && plus(r.cost) && plus(r.shares) && Number.isInteger(r.shares) && day(r.asof)
    && (r.stop == null || plus(r.stop) && day(r.stopDay)) && maybe(r.hit) && maybe(r.handled) && (r.price == null || plus(r.price) && day(r.priceDay));
  if (!s.rows.every(good) || new Set(s.rows.map(r => r.id)).size !== s.rows.length) return null;
  if (!s.sold.every(x => x && day(x.d) && Number.isFinite(x.pnl))) return null;
  return {v: KH_VERSION, cash: s.cash, rows: s.rows.map(r => ({id: r.id, cost: r.cost, shares: r.shares, stop: r.stop ?? null, stopDay: r.stopDay ?? null,
    asof: r.asof, hit: r.hit ?? null, handled: r.handled ?? null, price: r.price ?? null, priceDay: r.priceDay ?? null})),
    sold: s.sold.map(x => ({d: x.d, pnl: x.pnl}))};
}
const khEmpty = () => ({v: KH_VERSION, cash: '', rows: [], sold: []});
// {state, bad}：bad＝有存東西但讀不懂
function khRead() {
  let text = null; try { text = localStorage.getItem(KH_KEY); } catch (_) {}
  const state = text ? khParse(text) : khEmpty();
  return {state: state || khEmpty(), bad: !state};
}
const khStreak = s => s.sold.length >= KH_STREAK && s.sold.slice(-KH_STREAK).every(x => x.pnl < 0);

// 一檔持股對上個股 json。why 不是空字串＝這檔不能算，金額都是 null
function khEval(r, p, latest) {
  const esb = p?.market === 'emerging', due = esb ? latest.esb : latest.tw;
  const o = {id: r.id, name: p?.name || '', shares: r.shares, cost: r.cost, stop: r.stop, emerging: esb, missing: !p, manual: false, due, day: null, price: null,
    value: null, distance: null, risk: null, result: null, hit: r.hit || null, under: false, pending: false, suggest: null, why: '', cap: null, totalCap: null, ema: null, ext: null};
  const fill = () => {
    // 現價還在停損下就一直算已碰停損，手填價、按過「已處理」也一樣；否則風險會被當成 0
    o.under = !!r.stop && o.price <= r.stop + KH_EPS;
    if (o.under) o.hit ||= o.day;
    o.value = o.price * r.shares;
    if (r.stop) { o.distance = (o.price - r.stop) / o.price; o.risk = Math.max(0, (o.price - r.stop) * r.shares); o.result = (r.stop - r.cost) * r.shares; }
  };
  if (!p) {
    if (due && r.price && r.priceDay >= due) { o.manual = true; o.price = r.price; o.day = r.priceDay; fill(); }
    else o.why = !due ? '讀不到最新資料日' : r.price ? `手填現價是 ${r.priceDay} 的，請更新` : '查不到這檔的資料，可以手填現價';
    return o;
  }
  const bars = (esb ? (p.avg || []).map(b => [b[0], b[2], b[3]]) : (p.ohlcv || []).map(b => [b[0], b[3], b[4]]))
    .filter(b => Number.isFinite(b[1]) && Number.isFinite(b[2]));
  const day = p.asof?.price;
  if (!due || day !== due || bars.at(-1)?.[0] !== day || !(p.close > 0)) {
    o.why = !due ? '讀不到最新資料日' : `資料只到 ${bars.at(-1)?.[0] || '—'}，不是最新的 ${due}`;
    return o;
  }
  if (p.adj_missing) { o.why = '缺除權息資料，停損不能判斷'; return o; }
  o.day = day; o.price = p.close;
  const events = (p.events || []).filter(e => e[0] <= day), factor = e => {
    const pre = e[3] ?? bars.filter(b => b[0] < e[0]).at(-1)?.[2], f = (e[5] ?? e[4]) / pre;
    return Number.isFinite(f) && f > 0 ? f : null;
  };
  // 把 from 那天的價位換到 to 那天；中間沒有事件就原封不動，缺因子回 null
  o.convert = (value, from, to, exact) => {
    const between = events.filter(e => e[0] > from && e[0] <= to).map(factor);
    if (!between.length) return value;
    if (between.includes(null)) return null;
    const out = between.reduce((a, f) => a * f, value);
    return exact ? out : khTickFloor(out);
  };
  // 設定日（或按「已處理」那天）之後，盤中最低價碰到停損就算；before 之前的才看
  o.scan = before => {
    const from = r.stop ? [r.stopDay, r.handled || ''].sort().at(-1) : '';
    return r.stop ? bars.find(b => { if (b[0] <= from || before && b[0] >= before) return false;
      const stop = o.convert(r.stop, r.stopDay, b[0]); return stop !== null && b[1] <= stop + KH_EPS; })?.[0] || null : null;
  };
  o.bars = bars;
  const kell = p.kell?.date === day ? p.kell : null, plan = kell?.plan;
  o.cap = plan?.cap ?? null; o.totalCap = plan?.total_cap ?? null;
  o.ema = kell?.ema?.at(-1) || null; o.ext = plan?.items?.find(i => i[0] === '延伸') || null;
  const next = events.filter(e => e[0] > r.asof).sort((a, b) => a[0] < b[0] ? -1 : 1);
  o.hit ||= o.scan(next[0]?.[0]);
  if (next.length) {
    o.pending = true;
    o.suggest = r.stop ? o.convert(r.stop, r.stopDay, day) : null;
    o.why = `${next.map(e => `${e[0]} ${e[2]}`).join('、')}之後還沒確認停損、成本、股數`;
    return o;
  }
  fill();
  return o;
}

// 存檔用的新一列。停損沒變就保留設定日與已碰停損；除權息後照建議值確認，事件之後的低點也要補查
function khApply(old, v, e) {
  const day = e.day || e.due, same = !!old && v.stop === (e.pending ? e.suggest : old.stop);
  const r = {id: e.id, cost: v.cost, shares: v.shares, stop: v.stop, stopDay: v.stop ? day : null, hit: null, handled: null,
    asof: old && !e.day ? old.asof : day, price: old?.price ?? null, priceDay: old?.priceDay ?? null};
  if (same && e.pending) r.hit = v.stop ? old.hit || e.scan() : null;
  else if (same) Object.assign(r, {stopDay: old.stopDay, hit: old.hit, handled: old.handled});
  return r;
}

function khTotals(items, state) {
  const names = list => list.map(e => e.id).join('、'), missing = items.filter(e => e.why), bare = items.filter(e => !e.why && !e.stop);
  const sum = key => items.reduce((a, e) => a + e[key], 0), cash = kpNumber(state.cash), cashOk = cash !== null && Number.isFinite(cash);
  const value = missing.length ? null : sum('value'), total = value !== null && cashOk && value + cash > 0 ? value + cash : null;
  const risk = missing.length || bare.length ? null : sum('risk'), hits = items.filter(e => e.hit).map(e => e.id);
  const why = missing.length ? `${names(missing)} 缺資料或待確認` : '';
  const riskWhy = [why, bare.length ? `${names(bare)} 還沒設停損` : ''].filter(Boolean).join('；');
  const totalWhy = why || (cashOk ? '持股與現金都是 0' : cash === null ? '還沒填可用現金' : '可用現金格式不對');
  const block = [hits.length ? `${hits.join('、')} 已碰停損` : '', riskWhy, total === null && !why ? totalWhy : ''].filter(Boolean).join('；');
  return {value, cash: cashOk ? cash : null, total, risk, hits, why, riskWhy, totalWhy, totalCap: items.map(e => e.totalCap).find(Boolean) ?? null,
    block: block && `不試算：先處理手上的持股（${block}）`};
}

async function khLoad(state, known = {}) {
  const day = m => /^\d{4}-\d\d-\d\d/.exec(m?.key?.price || '')?.[0] || null;
  const [tw, esb, ...data] = await Promise.all([fetchStockChipsPayload('_meta'), fetchStockChipsPayload('_emerging_meta'),
    ...state.rows.map(r => known[r.id] || fetchStockChipsPayload(r.id))]);
  const latest = {tw: day(tw), esb: day(esb)}, items = state.rows.map((r, i) => khEval(r, data[i], latest));
  return {latest, data, items, totals: khTotals(items, state)};
}

const khMoney = n => Math.round(n).toLocaleString('en-US'), khPct = n => (n * 100).toFixed(1) + '%';
// 提醒，順序照規格 §13.2。total＝總資金，沒有就不判斷太重
function khFlags(e, total) {
  const out = [];
  if (e.hit) out.push(['已碰停損', `${e.hit} 碰到。照你原本的計畫處理，不要把停損往下移` + (e.under ? '。現價仍在停損下：已賣出請按「已賣出」，還要抱請用「修改」重設停損' : ''), 'bad']);
  if (e.why) return [...out, [e.pending ? '待確認' : '沒有資料', e.why + (e.pending ? (e.suggest ? `。換算後的建議停損 ${e.suggest}` : e.stop ? '。算不出換算後的停損，請自己核對' : '') : ''), 'warn']];
  if (!e.stop) out.push(['還沒設停損', '先決定跌到哪裡代表看錯', 'warn']);
  if (e.ema && e.price < e.ema[0] && e.price < e.ema[1]) out.push(['跌破均線', '收盤在 10 日和 20 日 EMA 下。Kell 多半不抱守不住 20 日線的股票', 'warn']);
  if (total && e.cap && e.value / total * 100 > e.cap + KH_EPS)
    out.push(['太重', `占 ${khPct(e.value / total)}，這檔上限 ${e.cap}%。降到上限約要減 ${khMoney(Math.ceil(e.shares - total * e.cap / 100 / e.price - KH_EPS))} 股（只是算術）`, 'warn']);
  if (e.ext?.[1] === '不符合') out.push(['漲太遠', e.ext[2], 'warn']);
  if (e.emerging) out.push(['興櫃', '沒有漲跌停限制、流動性較差，成交價可能遠差於停損價。用均價當現價；沒有均線、單檔上限和除權息資料，除權息後請自己核對停損', 'm']);
  else if (e.manual) out.push(['手填', `現價是 ${e.day} 手填的，只用這個價格判斷碰停損，看不到盤中最低價；均線和單檔上限沒有判斷`, 'm']);
  else {
    const lack = [e.ema?.every(Number.isFinite) ? '' : '均線', e.cap ? '' : '單檔上限', e.ext && e.ext[1] !== '—' ? '' : '延伸'].filter(Boolean);
    if (lack.length) out.push(['資料不足', `${lack.join('、')}沒有判斷`, 'm']);
  }
  return out;
}

// 還沒設停損時的參考價：均線與近期低點各往下一檔，只列現價以下的
function khRefs(e) {
  if (e.why || !e.bars) return [];
  const low = n => { const b = e.bars.slice(-n).map(x => e.convert(x[1], x[0], e.day, true)); return b.length < n || b.includes(null) ? null : Math.min(...b); };
  return [['10 日 EMA', e.ema?.[0]], ['20 日 EMA', e.ema?.[1]], ['近 5 日低點', low(5)], ['近 20 日低點', low(20)]]
    .map(([name, v]) => ({name, stop: Number.isFinite(v) && v > 0 ? khTickDown(v) : null})).filter(x => x.stop && x.stop < e.price)
    .map(x => ({...x, distance: (e.price - x.stop) / e.price, risk: (e.price - x.stop) * e.shares, near: (e.price - x.stop) / e.price < KH_NEAR - KH_EPS}));
}
""".replace("%TICKS%", json.dumps(_TICKS)).replace("%TOP_TICK%", json.dumps(tick_size(1e9)))

HOLDINGS_CSS = """
.kh{display:grid;gap:14px;margin-bottom:28px;min-width:0;font-size:.95rem;line-height:1.6}
.kh h2,.kh p{margin:0}.kh h2{font-size:1.25rem}
.kh-head{display:flex;flex-wrap:wrap;gap:4px 12px;align-items:baseline}.kh-tag{padding:1px 8px;border:1px dashed var(--ui-border-strong);border-radius:4px;color:var(--ui-ink-2);font-size:.8rem}
.kh .m,.kh small{color:var(--ui-ink-2);font-size:.875rem}
.kh-card{min-width:0;padding:16px;border:1px solid var(--ui-border);border-radius:var(--ui-radius);background:var(--ui-surface)}
.kh-sum{display:grid;grid-template-columns:repeat(auto-fit,minmax(210px,1fr));gap:14px 24px}
.kh-sum span{display:block;color:var(--ui-ink-2);font-size:.875rem;overflow-wrap:anywhere}.kh-sum b{display:block;font-size:1.35rem;font-variant-numeric:tabular-nums}
.kh td a{color:var(--ui-ink);text-underline-offset:3px}.kh details.kh-card{padding-block:4px}.kh .warn{color:#f5b942}.kh .bad{color:#ff8f8f}
.kh form{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:12px;align-items:end}
.kh label{display:block;color:var(--ui-ink-2);font-size:.875rem}
.kh input,.kh textarea{width:100%;box-sizing:border-box;min-height:44px;margin-top:4px;padding:8px 12px;border:1px solid var(--ui-border-strong);border-radius:6px;background:var(--ui-surface-2);color:var(--ui-ink);font:inherit;font-variant-numeric:tabular-nums}
.kh input[readonly]{color:var(--ui-ink-2)}
.kh-btn{min-height:44px;padding:8px 14px;border:1px solid var(--ui-border-strong);border-radius:6px;background:var(--ui-surface-2);color:var(--ui-ink);font:inherit;cursor:pointer}
.kh-btn.go{background:var(--ui-ink);color:var(--ui-bg);font-weight:600}
.kh-btn:focus-visible,.kh input:focus-visible,.kh textarea:focus-visible,.kh summary:focus-visible{outline:2px solid var(--ui-ink);outline-offset:2px}
.kh-row{display:flex;flex-wrap:wrap;gap:8px;align-items:end}.kh-row form{display:flex;flex-wrap:wrap;gap:8px}.kh-row form input{width:150px}
.kh table{width:100%;border-collapse:collapse;font-variant-numeric:tabular-nums}
.kh th,.kh td{padding:10px 8px;text-align:right;white-space:nowrap}.kh th{color:var(--ui-ink-2);font-size:.875rem;font-weight:600}
.kh th:first-child,.kh td:first-child{text-align:left}.kh tbody tr:not(.kh-more){border-top:1px solid var(--ui-border)}
.kh .kh-more td{padding:0 8px 14px;text-align:left;white-space:normal}
.kh ul{margin:0 0 10px;padding:0;list-style:none}.kh li{margin:4px 0;overflow-wrap:anywhere}
.kh summary{min-height:44px;padding:10px 0;box-sizing:border-box;cursor:pointer}.kh [hidden]{display:none!important}
@media(max-width:900px){
  .kh table,.kh tbody,.kh thead{display:block}.kh thead tr{display:flex;flex-wrap:wrap;gap:0 14px}.kh th{padding:0}.kh th .ui-sort{padding:10px 0}
  .kh tbody tr{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:4px 14px;padding-top:12px}.kh td,.kh td:first-child{padding:0;text-align:left;white-space:normal;overflow-wrap:anywhere}
  .kh td[data-label]::before{content:attr(data-label);display:block;color:var(--ui-ink-2);font-size:.8rem}
  .kh td:first-child,.kh .kh-more td{grid-column:1/-1}.kh .kh-more{padding-top:4px}.kh .kh-more td{padding:0 0 14px}
}
"""

HOLDINGS_HTML = """<section class="kh" id="kell-holdings" aria-labelledby="kh-h">
  <div class="kh-head"><h2 id="kh-h">持股檢查</h2><span class="kh-tag">還沒回測</span><span class="m" data-kh-day></span></div>
  <p class="m">數字只存在這個瀏覽器，不會上傳。金額都未含手續費與交易稅。股票或現金有變動，兩邊都要更新。</p>
  <p class="bad" data-kh-err role="alert" hidden></p>
  <div class="kh-card kh-sum" data-kh-sum aria-live="polite"></div>
  <div class="kh-card">
    <form data-kh-form novalidate>
      <label>股票代號<input name="id" autocomplete="off" maxlength="6"></label>
      <label>平均成本<input name="cost" inputmode="decimal" autocomplete="off"></label>
      <label>股數<input name="shares" inputmode="numeric" autocomplete="off"></label>
      <label>停損價（可先空白）<input name="stop" inputmode="decimal" autocomplete="off"></label>
      <button class="kh-btn go" data-kh-save>加入</button><button class="kh-btn" type="button" data-kh-cancel hidden>取消修改</button>
    </form>
    <p class="m" data-kh-edit hidden></p>
    <label style="max-width:280px;margin-top:12px">可用現金（沒有填 0）<input data-kh-cash inputmode="numeric" autocomplete="off"></label>
  </div>
  <div class="kh-card" data-kh-empty>還沒有持股，從上面加入第一檔。</div>
  <div class="kh-card" data-kh-list hidden><table><thead><tr><th>股票</th><th>現價</th><th>成本</th><th>股數</th><th>占比</th><th>停損價</th><th>距停損</th><th>從現在跌到停損</th><th>到停損時整筆結果</th></tr></thead><tbody></tbody></table></div>
  <details class="kh-card"><summary>賣出紀錄（只存日期與賺賠）</summary><div data-kh-sold></div></details>
  <details class="kh-card"><summary>備份、還原、清除</summary>
    <p class="m">備份內容有你的成本和股數，請自己收好。</p>
    <label>備份文字<textarea data-kh-text rows="4" spellcheck="false" autocomplete="off"></textarea></label>
    <div class="kh-row" style="margin-top:8px"><button class="kh-btn" type="button" data-kh-act="copy">複製備份</button><button class="kh-btn" type="button" data-kh-act="restore">貼上還原</button><button class="kh-btn" type="button" data-kh-act="clear">全部清除</button></div>
    <p class="m" data-kh-msg role="status"></p></details>
  <details class="kh-card"><summary>規則與來源</summary>
    <p class="m"><b>Kell 的做法</b>　停損碰到就算，不等收盤（W4 00:13）；停損只往上移（W4 00:07）；多半不抱守不住 20 日線的股票（W4 00:38–00:51）；全部停損合計約 3%（W5 00:22）。</p>
    <p class="m"><b>本專案定義</b>　近 5／20 日低點、離現價不到 1% 算太近、連續 5 筆虧損、大盤紅燈時總持股最多 30%、單檔上限 7.5% 或 15%。資料缺一檔，合計就不算。</p></details>
</section>"""

HOLDINGS_PAGE_JS = r"""
(() => {
  const root = document.getElementById('kell-holdings'), $ = s => root.querySelector(s), form = $('[data-kh-form]'), F = form.elements;
  let view = null, editing = null, turn = 0;
  const error = (text, tone = 'bad') => { const e = $('[data-kh-err]'); e.textContent = text; e.className = tone; e.hidden = !text; return false; };
  const BAD = '這個瀏覽器存的持股資料讀不懂，沒有動它。可以貼上備份還原，或全部清除。';
  function save(state) {
    try { localStorage.setItem(KH_KEY, JSON.stringify(state)); return true; } catch (_) { return error('存不進這個瀏覽器，剛才的變更沒有保存。'); }
  }
  // 每次都從瀏覽器重讀再改，別的分頁剛改過的不會被蓋掉
  function change(fn, known) {
    const {state, bad} = khRead();
    if (bad) return error(BAD);
    if (fn(state) === false || !save(state)) return false;
    error(''); draw(known); return true;
  }
  const rowOf = (state, id) => state.rows.find(r => r.id === id);
  const lower = (from, to) => confirm(to === null ? `要拿掉停損 ${from} 嗎？Kell 的停損只往上移。` : `停損要從 ${from} 往下改到 ${to}。Kell 的停損只往上移，確定嗎？`);

  function edit(id) {
    editing = id;
    const r = id && rowOf(khRead().state, id), e = id && view?.items.find(x => x.id === id);
    form.reset(); F.id.readOnly = !!r;
    $('[data-kh-save]').textContent = !r ? '加入' : e?.pending ? '確認' : '儲存修改';
    $('[data-kh-cancel]').hidden = !r;
    const note = $('[data-kh-edit]'); note.hidden = !r;
    if (!r) return;
    F.id.value = r.id; F.cost.value = r.cost; F.shares.value = r.shares; F.stop.value = (e?.pending ? e.suggest : r.stop) ?? '';
    note.textContent = e?.pending ? `${e.why}。停損已先填換算後的價位，成本和股數請對照券商資料再確認。` : `正在修改 ${r.id}。`;
    F.cost.focus();
  }

  async function submit(event) {
    event.preventDefault();
    const id = F.id.value.normalize('NFKC').trim().toUpperCase(), n = k => kpNumber(F[k].value), v = {cost: n('cost'), shares: n('shares'), stop: n('stop')};
    if (!/^[0-9A-Z]{4,6}$/.test(id)) return error('請檢查股票代號，要 4 到 6 個英數字。');
    const wrong = [['cost', '平均成本'], ['shares', '股數'], ['stop', '停損價']].filter(([k]) => Number.isNaN(v[k])).map(x => x[1]);
    if (wrong.length) return error(`${wrong.join('、')}格式不對，例如 1,000 或 28.5。`);
    if (!(v.cost > 0) || !(v.shares > 0) || !Number.isInteger(v.shares) || v.stop !== null && !(v.stop > 0)) return error('成本、股數、停損價要大於 0，股數要是整數。');
    const mode = editing, before = khRead();
    if (before.bad) return error(BAD);
    const old = rowOf(before.state, id);
    if (old && mode !== id) return error(`已經有 ${id}，請按那一檔的「修改」，不會重複加入。`);
    if (mode && !old) { edit(null); return error(`${id} 已經不在清單裡。`); }
    const button = $('[data-kh-save]'); button.disabled = true;
    try {
      const {latest, items} = await khLoad({cash: '', sold: [], rows: [old || {id, ...v, stopDay: '9999-12-31', asof: '9999-12-31'}]});
      const e = items[0];
      if (!latest.tw || !e.due) return error('現在讀不到最新資料日，沒有存，請稍後再試。');
      // 畫面載入後才發現除權息：先讓使用者看到換算後的停損再確認
      if (old && e.pending && !view?.items.find(x => x.id === id)?.pending) { error('這檔剛有除權息或減資，請重新核對後再確認。'); await draw(); edit(id); return false; }
      const base = old ? (e.pending ? e.suggest : old.stop) : null;
      if (base && (v.stop === null || v.stop < base) && !lower(base, v.stop)) return false;
      if (change(s => {
        const now = rowOf(s, id);
        if (JSON.stringify(now) !== JSON.stringify(old)) return error('這檔剛在別的分頁改過，請重新修改。');
        const next = khApply(old, v, e);
        if (old) s.rows[s.rows.indexOf(now)] = next; else s.rows.push(next);
      })) edit(null);
    } finally { button.disabled = false; }
  }

  function actions(e) {
    const b = (act, text) => `<button class="kh-btn" type="button" data-kh-act="${act}" data-id="${scEsc(e.id)}">${text}</button>`;
    const ask = (act, label, text) => `<form data-kh-ask="${act}" data-id="${scEsc(e.id)}" novalidate><input name="price" inputmode="decimal" autocomplete="off" placeholder="${label}" aria-label="${scEsc(e.id)} ${label}"><button class="kh-btn">${text}</button></form>`;
    return `<div class="kh-row">${e.pending ? b('edit', '核對並確認') : b('edit', '修改')}${e.hit && !e.under ? b('handled', '已處理') : ''}${e.missing ? ask('manual', '手填現價', '更新現價') : ''}${e.pending ? '' : ask('sold', '賣價', '已賣出')}${b('remove', '移除')}</div>`;
  }
  function rowHTML(e, total) {
    const dash = '—', td = (label, text, sort, cls = '') => `<td data-label="${label}" data-sort-value="${sort ?? ''}"${cls ? ` class="${cls}"` : ''}>${text}</td>`;
    const weight = total && e.value !== null ? e.value / total : null, under = e.distance !== null && e.distance <= 0;
    const refs = e.stop ? [] : khRefs(e);
    return `<tr data-id="${scEsc(e.id)}"><td data-sort-value="${scEsc(e.id)}"><a href="chips.html#stock=${encodeURIComponent(e.id)}"><b>${scEsc(e.name)} ${scEsc(e.id)}</b></a></td>
      ${td('現價', e.price === null ? dash : fmtPrice(e.price) + (e.manual ? '（手填）' : ''), e.price)}${td('成本', fmtPrice(e.cost), e.cost)}${td('股數', khMoney(e.shares), e.shares)}
      ${td('占比', weight === null ? dash : khPct(weight), weight, weight && e.cap && weight * 100 > e.cap + KH_EPS ? 'warn' : '')}${td('停損價', e.stop ? fmtPrice(e.stop) : dash, e.stop)}
      ${td('距停損', e.distance === null ? dash : under ? '已在停損下' : khPct(e.distance), e.distance, under ? 'bad' : '')}${td('從現在跌到停損', e.risk === null ? dash : e.risk ? '−' + khMoney(e.risk) : '0', e.risk)}
      ${td('到停損時整筆結果', e.result === null ? dash : e.result > 0 ? `仍有賺 ${khMoney(e.result)}` : e.result < 0 ? `虧 ${khMoney(-e.result)}` : '打平', e.result)}</tr>
      <tr class="kh-more"><td colspan="9"><ul>${khFlags(e, total).map(([name, text, tone]) => `<li class="${tone}"><b>${name}</b>：${scEsc(text)}</li>`).join('') || '<li class="m">目前沒有提醒</li>'}</ul>
      ${refs.length ? `<p class="m">參考價（各往下一檔），點了才會填成停損：</p><div class="kh-row" style="margin:6px 0 12px">${refs.map(r => `<button class="kh-btn" type="button" data-kh-act="ref" data-id="${scEsc(e.id)}" data-stop="${r.stop}">${r.name} ${fmtPrice(r.stop)}，離現價 ${khPct(r.distance)}，再虧 ${khMoney(r.risk)}${r.near ? '（太近，容易被一般波動碰到）' : ''}</button>`).join('')}</div>` : ''}${actions(e)}</td></tr>`;
  }
  function sumHTML(t, state) {
    const cell = (label, big, note, warn) => `<div><span>${label}</span><b${warn ? ' class="warn"' : ''}>${big}</b><span>${scEsc(note)}</span></div>`;
    const use = t.total ? t.value / t.total : null, lose = t.total && t.risk !== null ? t.risk / t.total : null;
    const over = use !== null && t.totalCap && use * 100 > t.totalCap + KH_EPS;
    return cell('總資金', t.total === null ? '—' : khMoney(t.total), t.total === null ? t.totalWhy : '持股市值＋現金')
      + cell('總持股', use === null ? '—' : khPct(use), !t.totalCap ? '缺大盤資料，上限 —' : (t.totalCap < 100 ? `大盤紅燈，上限 ${t.totalCap}%` : '上限 100%') + (over ? '，已超過' : ''), over)
      + cell('全部從現在跌到停損', t.risk === null ? '—' : t.risk ? '−' + khMoney(t.risk) : '0', t.risk === null ? t.riskWhy
        : (lose === null ? '' : `總資金的 ${khPct(lose)}，上限 3%${lose > KH_RISK_CAP + KH_EPS ? '，已超過' : ''}`) + (t.hits.length ? '。有持股已碰停損' : ''), lose > KH_RISK_CAP + KH_EPS)
      + cell('已碰停損', `${t.hits.length} 檔`, t.hits.length ? `${t.hits.join('、')}：先處理，再看新股票` : '', t.hits.length)
      + (khStreak(state) ? cell('最近賣出', `連續 ${KH_STREAK} 筆虧損`, '先停手檢討', true) : '');
  }

  async function draw(known) {
    const mine = ++turn, {state, bad} = khRead();
    if (bad) error(BAD);
    if (document.activeElement !== $('[data-kh-cash]')) $('[data-kh-cash]').value = state.cash;
    $('[data-kh-sold]').innerHTML = state.sold.length ? `<ul>${state.sold.map((x, i) => `<li>${x.d}　${x.pnl < 0 ? '虧' : '賺'} ${khMoney(Math.abs(x.pnl))}　<button class="kh-btn" type="button" data-kh-act="unsold" data-i="${i}" aria-label="刪除 ${x.d} 這筆">刪除</button></li>`).reverse().join('')}</ul>` : '<p class="m">還沒有紀錄。</p>';
    const got = await khLoad(state, known);
    if (mine !== turn) return;                                  // 又改過了，只畫最新的
    view = got;
    // 第一次發現碰停損就記下來，之後漲回也還在
    const fresh = got.items.filter((e, i) => e.hit && !state.rows[i].hit);
    if (fresh.length) {
      const now = khRead();
      if (!now.bad && JSON.stringify(now.state) === JSON.stringify(state)) { fresh.forEach(e => { rowOf(now.state, e.id).hit = e.hit; }); save(now.state); }
    }
    $('[data-kh-day]').textContent = got.latest.tw ? `資料到 ${got.latest.tw} 收盤` : '讀不到最新資料日';
    $('[data-kh-sum]').innerHTML = sumHTML(got.totals, state);
    $('[data-kh-empty]').hidden = !!state.rows.length; $('[data-kh-list]').hidden = !state.rows.length;
    const body = $('tbody'), order = [...body.querySelectorAll('tr[data-id]')].map(tr => tr.dataset.id), at = id => (order.indexOf(id) + 1) || 1e9;
    body.innerHTML = [...got.items].sort((a, b) => at(a.id) - at(b.id)).map(e => rowHTML(e, got.totals.total)).join('');   // 重畫不打亂使用者排好的順序
  }

  const today = () => { const d = new Date(); return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`; };
  const message = text => { $('[data-kh-msg]').textContent = text; };
  const acts = {
    edit,
    handled: id => change(s => { const r = rowOf(s, id), e = view.items.find(x => x.id === id); if (!r) return false; r.hit = null; r.handled = e?.day || view.latest.tw || r.hit; }),
    remove: id => confirm(`要把 ${id} 移除嗎？不會留下賣出紀錄。`) && change(s => { s.rows = s.rows.filter(r => r.id !== id); }) && editing === id && edit(null),
    ref: (id, b) => change(s => { const r = rowOf(s, id), e = view.items.find(x => x.id === id); if (!r || r.stop || !e?.day) return false; Object.assign(r, khApply(r, {cost: r.cost, shares: r.shares, stop: Number(b.dataset.stop)}, e)); }),
    unsold: (_, b) => change(s => { s.sold.splice(Number(b.dataset.i), 1); }),
    async copy() {
      const {state, bad} = khRead(), box = $('[data-kh-text]');
      if (bad) return error(BAD);
      box.value = JSON.stringify(state); box.select();
      try { await navigator.clipboard.writeText(box.value); message('已複製。'); } catch (_) { message('瀏覽器不給複製，文字已選起來，請自己複製。'); }
    },
    restore() {
      const next = khParse($('[data-kh-text]').value.trim()), {state, bad} = khRead();
      if (!next) return message('這份備份讀不懂或版本不同，原本的資料沒有動。');
      if ((bad || state.rows.length || state.sold.length || state.cash) && !confirm(`要用備份的 ${next.rows.length} 檔取代現在的資料嗎？`)) return;
      if (save(next)) { error(''); edit(null); message('已還原。'); $('[data-kh-text]').value = ''; draw(); }
    },
    clear() {
      if (!confirm('要清除這個瀏覽器裡的全部持股、現金和賣出紀錄嗎？清掉就找不回來。')) return;
      try { localStorage.removeItem(KH_KEY); } catch (_) {}
      error(''); $('[data-kh-text]').value = ''; edit(null); message('已清除。'); draw();
    },
  };
  root.addEventListener('click', event => {
    const b = event.target.closest('[data-kh-act]');
    if (b) acts[b.dataset.khAct](b.dataset.id, b);
  });
  root.addEventListener('submit', event => {
    const f = event.target, id = f.dataset.id;
    if (f === form) return submit(event);
    event.preventDefault();
    const price = kpNumber(f.elements.price.value);
    if (!(price > 0)) return error(`${id} 的價格格式不對，例如 1,000 或 28.5。`);
    if (f.dataset.khAsk === 'manual') return change(s => { const r = rowOf(s, id); if (!r || !view.latest.tw) return error('現在讀不到最新資料日，沒有存。'); r.price = price; r.priceDay = view.latest.tw; });
    const r = rowOf(khRead().state, id);
    if (!r || !confirm(`${id} 全部 ${khMoney(r.shares)} 股以 ${price} 賣出？會移出清單，只留日期與賺賠。只賣一部分請改用「修改」。`)) return;
    if (change(s => { const x = rowOf(s, id); if (!x) return false; s.sold.push({d: today(), pnl: Math.round((price - x.cost) * x.shares)}); s.rows = s.rows.filter(y => y.id !== id); })) {
      if (editing === id) edit(null);
      error('已記錄。可用現金不會自動增加，請記得更新。', 'warn');
    }
  });
  $('[data-kh-cancel]').addEventListener('click', () => { edit(null); error(''); });
  $('[data-kh-cash]').addEventListener('input', event => change(s => { s.cash = event.target.value.trim(); },
    Object.fromEntries((view?.items || []).map((e, i) => [e.id, view.data[i]]))));      // 改現金不用重抓每一檔
  window.addEventListener('storage', event => { if (event.key === KH_KEY || event.key === null) draw(); });
  draw();
})();
"""
