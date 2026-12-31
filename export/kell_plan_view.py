"""個股頁的 Kell「條件核對」「風險試算」（規格 docs/design/specs/2026-12-24-kell-trade-plan.md §12）。

條件列由 processors/kell_plan.py 算好放在個股 json 的 kell.plan，這裡只顯示，並用使用者自己填的數字試算股數。
使用者填的都只存在瀏覽器，不送出、不進網址。一般字串（不是 f-string），大括號不用跳脫。
"""
import json

from export.kell_holdings_view import HOLDINGS_CORE_JS
from export.recommend_generator import CAPITAL_KEY, DEFAULT_CAPITAL
from processors.kell_plan import CHASE, TOO_WIDE

KELL_PLAN_CSS = """
.kp{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:14px;min-width:0}
.skv-pair .kp{grid-column:1/-1}
.kp .skv-card{align-content:start}
.kp-list{list-style:none;margin:0;padding:0}
.kp-list li{display:grid;grid-template-columns:104px 60px minmax(0,1fr);gap:8px;padding:9px 0;border-top:1px solid var(--ui-border);font-size:1rem;line-height:1.6}
.kp-list li:first-child{border-top:0}
.kp-list b{font-weight:500}
.kp-list span{font-weight:500;color:var(--ui-text)}
.kp-list .no{color:#f5b942}
.kp-list .na{color:var(--ui-muted)}
.kp-list em{font-style:normal;color:var(--ui-ink-2);overflow-wrap:anywhere}
.kp-fields{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:12px 14px;align-items:end}
.kp-fields label{display:block;margin-bottom:4px;color:var(--ui-ink-2);font-size:0.875rem}
.kp-fields input{width:100%;box-sizing:border-box;min-height:44px;padding:8px 12px;border:1px solid var(--ui-border-strong);border-radius:6px;background:var(--ui-panel-2);color:var(--ui-text);font:inherit;font-variant-numeric:tabular-nums}
.kp-fields input:focus-visible,.kp summary:focus-visible{outline:2px solid var(--ui-text);outline-offset:2px}
.kp-out{margin:0;font-size:1.125rem;line-height:1.5;font-weight:700;font-variant-numeric:tabular-nums}
.kp-note{margin:0;color:var(--ui-ink-2);font-size:0.875rem;line-height:1.65}
.kp-note:empty{display:none}
.kp details{font-size:0.875rem;line-height:1.65;color:var(--ui-ink-2)}
.kp summary{cursor:pointer;padding:11px 0;width:fit-content}
.kp details p{margin:0 0 8px;max-width:76ch}
@media(max-width:820px){.kp{grid-template-columns:minmax(0,1fr)}.kp-list li{grid-template-columns:100px 52px minmax(0,1fr)}}
@media(max-width:540px){.kp .skv-card{padding:14px}.kp-fields{grid-template-columns:repeat(2,minmax(0,1fr))}}
"""

_JS = r"""
const KP_CAPITAL_KEY = %CAPITAL_KEY%, KP_CAPITAL = %CAPITAL%, KP_KEY = 'tw-kell-plan-v1';
const KP_CHASE = %CHASE%, KP_TOO_WIDE = %TOO_WIDE%;   // 同 processors/kell_plan.py
const KP_STOP_CAP = 3;       // 全部持股跌到停損的虧損上限，占總資金 %
const KP_FIELDS = [
  ['capital', '總資金'], ['risk', '看錯最多虧（%）'], ['price', '預計成交價'], ['cash', '可用現金'],
  ['holdings', '現有持股市值'], ['stops', '現有持股都跌到停損的虧損'], ['same', '其中這檔的市值'],
];
const KP_HELD = ['capital', 'cash', 'holdings', 'stops', 'same'];      // 有填持股檢查時自動帶入
const KP_NAMES = Object.fromEntries(KP_FIELDS);

// 沒填 → null；填錯 → NaN。不把空白當 0
function kpNumber(text) {
  const s = String(text ?? '').trim();        // 逗號只接受正確的千分位，「0,25」不可變成 25
  return s === '' ? null : /^(\d+|\d{1,3}(,\d{3})+)(\.\d*)?$|^\.\d+$/.test(s) ? Number(s.replace(/,/g, '')) : NaN;
}

// v：各欄數字。回傳 {shares, text, note}；shares 為 null 表示不試算
function kellShares(plan, v) {
  const none = text => ({shares: null, text, note: ''});
  const money = n => Math.round(n).toLocaleString('zh-TW');
  if (!plan) return none('試算 —：Kell 資料不足');
  if (plan.block.length) return none('不試算：' + plan.block.join('、'));
  if (!plan.total_cap) return none('試算 —：缺加權資料，總持股上限無法判定');
  if (!plan.cap) return none('試算 —：波幅資料不足，單檔上限無法判定');
  const names = keys => keys.map(k => KP_NAMES[k]).join('、');
  const blank = KP_FIELDS.map(f => f[0]).filter(k => v[k] === null);
  if (blank.length) return none(`試算 —：請先填${names(blank)}` + (blank.some(k => !['capital', 'risk', 'price'].includes(k)) ? '，沒有就填 0' : ''));
  const wrong = KP_FIELDS.map(f => f[0]).filter(k => !Number.isFinite(v[k]) || v[k] < 0
    || (['capital', 'risk', 'price'].includes(k) && v[k] === 0));
  if (wrong.length) return none(`試算 —：請檢查${names(wrong)}` + (wrong.some(k => Number.isNaN(v[k])) ? '，格式不對，例如 1,000,000 或 0.25' : ''));
  if (v.same > v.holdings) return none('試算 —：這檔的市值不能大於現有持股市值');
  const stop = plan.pivot.stop, gap = v.price - stop;
  if (gap <= 1e-9) return none(`試算 —：預計成交價要高於停損 ${stop}`);
  // 使用者改價後要用新價重新檢查，不能沿用條件列的結果
  const key = plan.pivot.key, wide = gap / v.price, chase = v.price / key - 1, pct = n => (n * 100).toFixed(1) + '%';
  const again = [];
  if (wide > KP_TOO_WIDE + 1e-9) again.push(`停損距離 ${pct(wide)}，超過 ${KP_TOO_WIDE * 100}%，太寬，先等`);
  if (chase >= KP_CHASE - 1e-9) again.push(`預計成交價比關鍵價 ${key} 高 ${pct(chase)}，不追`);
  if (again.length) return none('不試算：' + again.join('、'));
  const spare = v.capital * KP_STOP_CAP / 100 - v.stops;
  if (spare < 0) return none(`不試算：現有持股都跌到停損的虧損，已超過總資金 ${KP_STOP_CAP}%`);
  const red = plan.total_cap < 100;
  const limits = [
    ['看錯最多虧的額度', v.capital * v.risk / 100 / gap],
    [`全部停損合計上限 ${KP_STOP_CAP}%`, spare / gap],
    [`單一股票上限 ${plan.cap}%`, (v.capital * plan.cap / 100 - v.same) / v.price],
    [red ? `大盤紅燈，總持股上限 ${plan.total_cap}%` : '總持股上限 100%', (v.capital * plan.total_cap / 100 - v.holdings) / v.price],
    ['可用現金', v.cash / v.price],
  ].sort((a, b) => a[1] - b[1]);
  const shares = Math.max(0, Math.floor(limits[0][1] + 1e-9));
  const from = `限制來自：${limits[0][0]}。`;
  return shares
    ? {shares, text: `風險試算：${shares.toLocaleString('zh-TW')} 股，約 ${money(shares * v.price)} 元`,
       note: `跌到停損約虧 ${money(shares * gap)} 元（未含手續費與交易稅），跳空或跌停可能虧更多。${from}`}
    : {shares, text: '試算 0 股：先不要增加持股', note: from};
}

function _kpRow([name, status, text], attr = '') {
  const tone = status === '符合' ? 'ok' : status === '不符合' ? 'no' : 'na';
  return `<li${attr}><b>${scEsc(name)}</b><span class="${tone}">${scEsc(status)}</span><em>${scEsc(text)}</em></li>`;
}

function _kpWeek30(plan) {
  const say = (name, m) => m ? `${name}在 30 週均線${m[0] ? '上' : '下'}、均線${m[1] ? '往上' : '沒有往上'}` : `${name} —`;
  return `補充（不影響核對）：${say('加權', plan?.market_ma30)}；${say('個股', plan?.ma30)}。`;
}

const _KP_SOURCES = `<details><summary>規則與來源</summary>
  <p><b>Kell 的做法</b>　內縮 K 棒的高點當關鍵價、連續多根通常用最近一根（W3 01:43–01:45）；整理末端收緊後的高點也是關鍵價，常和站回均線同時發生（W3 00:58、01:06）。停損碰到就走，不等收盤（W4 00:13）；突破後移到突破當天低點（W4 00:14）。停損距離多半 1–3%，最多約 5%（W4 00:10）。部位大小是他的個人示例（W5 00:12–00:15）。他不看族群排名（W2 01:32）。</p>
  <p><b>本專案定義</b>　關鍵價 5 個交易日有效。內縮棒：與前一根的較低低點再往下一檔當停損，收盤後才上移。沒有可用的內縮棒、又剛整理後站回均線：用站回前 5 天的最高價當關鍵價，最低價再往下一檔當停損，不上移。停損距離＝（預計成交價−停損）÷預計成交價，超過 8% 不試算；預計成交價未突破先填關鍵價、已突破先填最新收盤價；高於關鍵價 5% 不追；階段 30 個交易日內；日線離 10 日 EMA 至少 5%（波動大的用平常單日振幅 2 倍）、週線離 10 週 EMA 7% 算漲太遠；整理後站回均線：距跌破至少 5 個交易日、回檔曾離 10 日 EMA 5% 以上、前 5 天高低差最多 8% 且不超過平常單日振幅 1.5 倍、兩條 EMA 沒有再拉開或相差 1% 內；拉回再站穩：回到均線 1% 內；整理後突破：整理 10 天、高低差最多 8%，距上次突破或站回至少 10 個交易日；靠近均線指 2% 內；突破缺口看前 60 個交易日，量至少是前 20 日平均的 1.5 倍；大盤紅燈公式；近 20 日勝過加權且族群內前 1/3；平均波幅 5% 以上單檔上限 7.5%，其餘 15%；全部停損合計 3%。</p>
  <p>關鍵價只認內縮 K 棒和站回均線前的整理區，會漏掉旗形、平台和缺口高點。跌太深只看距離，沒有看爆量和週線支撐。</p></details>`;

function _skvPlan(p) {
  const plan = p.kell?.date === p.asof?.price ? p.kell?.plan : null;
  const items = plan?.items || ['大盤', '領導股', '階段', '延伸', '型態與關鍵價', '停損距離'].map(n => [n, '—', '資料不足']);
  const size = plan?.cap
    ? `單檔最多 ${plan.cap}%（20 日平均波幅 ${(plan.range20 * 100).toFixed(1)}%）；總持股最多 ${plan.total_cap ? plan.total_cap + '%' : '—'}` : '資料不足';
  const ready = plan && !plan.block.length && plan.total_cap && plan.cap;
  const field = ([key, label]) => `<div><label for="kp-${key}">${label}${KP_HELD.includes(key) ? `<small data-kp-from="${key}" hidden>　來自持股檢查</small>` : ''}</label><input id="kp-${key}" data-kp="${key}" type="text" inputmode="${['risk', 'price'].includes(key) ? 'decimal' : 'numeric'}" autocomplete="off"${['cash', 'holdings', 'stops', 'same'].includes(key) ? ' placeholder="沒有請填 0"' : ''}></div>`;
  return `<div class="kp">
    <section class="skv-card" aria-labelledby="kp-check-h">
      <div class="skv-h2"><h2 id="kp-check-h">條件核對</h2><span class="skv-observe">還沒回測</span></div>
      <ul class="kp-list">${items.map(i => _kpRow(i)).join('')}${_kpRow(['部位', '—', size], ' data-kp-size')}</ul>
      <p class="kp-note">${_kpWeek30(plan)}</p>${_KP_SOURCES}
    </section>
    <section class="skv-card" aria-labelledby="kp-size-h">
      <div class="skv-h2"><h2 id="kp-size-h">風險試算</h2><span class="skv-observe">還沒回測</span></div>
      ${ready ? `<div class="kp-fields">${KP_FIELDS.map(field).join('')}</div>` : ''}
      <p class="kp-out" data-kp-out aria-live="polite">${ready ? '' : scEsc(kellShares(plan, {}).text)}</p>
      <p class="kp-note" data-kp-note></p>
      ${ready ? '<p class="kp-note">填的數字只存在這台瀏覽器，不會上傳。持股有變動請記得更新。</p>' : ''}
    </section></div>`;
}

function _skvBindPlan(root, p) {
  const plan = p.kell?.plan, out = root?.querySelector?.('[data-kp-out]');
  const inputs = out ? [...root.querySelectorAll('input[data-kp]')] : [];
  if (!inputs.length) return;
  const read = key => { try { return localStorage.getItem(key); } catch (_) { return null; } };
  const write = (key, value) => { try { localStorage.setItem(key, value); } catch (_) {} };
  let saved = {};
  try { saved = JSON.parse(read(KP_KEY)) || {}; } catch (_) {}
  const text = v => v.toLocaleString('zh-TW', {maximumFractionDigits: 2});
  // 這檔的市值與成交價每檔不同，不跨檔保存
  const start = {capital: read(KP_CAPITAL_KEY) || text(KP_CAPITAL), risk: saved.risk ?? '0.25', price: String(plan.pivot.price),
    cash: saved.cash ?? '', holdings: saved.holdings ?? '', stops: saved.stops ?? '', same: ''};
  const values = () => Object.fromEntries(inputs.map(i => [i.dataset.kp, kpNumber(i.value)]));
  const size = root.querySelector('[data-kp-size] span');
  // 持股檢查（我的研究頁）有資料就帶入同一份合計；載入前、合計缺資料、有持股已碰停損都不給股數
  const held = khRead(), linked = held.bad || held.state.rows.length > 0, touched = new Set();
  let block = held.bad ? '不試算：先處理手上的持股（持股檢查的資料讀不懂）' : linked ? '試算 —：讀取持股檢查中' : '';
  const draw = () => {
    const r = block ? {shares: null, text: block, note: ''} : kellShares(plan, values());
    if (khStreak(held.state)) r.note = [r.note, `連續 ${KH_STREAK} 筆虧損，先停手檢討。`].filter(Boolean).join(' ');
    out.textContent = r.text;
    root.querySelector('[data-kp-note]').textContent = r.note;
    size.textContent = r.shares === null ? '—' : r.shares ? '符合' : '不符合';
    size.className = r.shares === null ? 'na' : r.shares ? 'ok' : 'no';
  };
  for (const input of inputs) {
    const key = input.dataset.kp;
    input.value = start[key];
    input.addEventListener('input', () => {
      if (linked && KP_HELD.includes(key)) {      // 手動改的只在這次開頁有效，不存檔，免得下次拿到舊金額
        touched.add(key);
        root.querySelector(`[data-kp-from="${key}"]`).hidden = true;
        return draw();
      }
      draw();
      const v = values();
      if (key === 'capital') { if (v.capital > 0) write(KP_CAPITAL_KEY, text(v.capital)); }
      else if (!['price', 'same'].includes(key) && !Number.isNaN(v[key])) {
        saved[key] = v[key] === null ? '' : input.value;
        write(KP_KEY, JSON.stringify(saved));
      }
    });
  }
  draw();
  // 別的分頁改了持股：這頁帶入的合計已經過期，不再給股數
  let stale = false;
  globalThis.addEventListener?.('storage', event => {
    if (!out.isConnected || event.key !== KH_KEY && event.key !== null) return;
    stale = true; block = '試算 —：持股檢查剛有變動，請重新整理這頁'; draw();
  });
  if (!linked || held.bad) return;
  return khLoad(held.state, {[p.stock_id]: p}).then(({items, totals: t}) => {
    if (stale) return;
    block = t.block;
    const mine = items.find(e => e.id === p.stock_id), from = {capital: t.total, cash: t.cash, holdings: t.value, stops: t.risk, same: mine ? mine.value : 0};
    for (const input of inputs) {
      const key = input.dataset.kp;
      if (!KP_HELD.includes(key) || touched.has(key)) continue;
      input.value = from[key] === null ? '' : text(from[key]);
      root.querySelector(`[data-kp-from="${key}"]`).hidden = from[key] === null;
    }
    draw();
  });
}

// 興櫃只有均價（規格 §5）：不判斷 K 棒與階段，只列均價位置、近期低點和提醒
function _skvEmergingPlan(p) {
  const rows = p.avg || [], closes = rows.map(r => r[3]);
  const last = closes.at(-1);
  const place = n => {
    const e = macdEma(closes, n).at(-1);
    return Number.isFinite(e) && Number.isFinite(last) ? `在 ${n} 日 EMA ${last >= e ? '上' : '下'} ${Math.abs((last / e - 1) * 100).toFixed(1)}%` : `${n} 日 EMA —`;
  };
  const lows = rows.slice(-20).map(r => r[2]).filter(Number.isFinite);
  return `<section class="skv-card" aria-labelledby="kp-check-h">
    <div class="skv-h2"><h2 id="kp-check-h">條件核對</h2><span class="skv-observe">還沒回測</span></div>
    <ul class="kp-list">${_kpRow(['Kell 階段', '—', '興櫃只有均價，沒有開盤、收盤價，不判斷 K 棒與階段'])}
      ${_kpRow(['風險試算', '—', '沒有關鍵價與停損，不試算股數'])}
      ${_kpRow(['均價位置', '—', `${place(10)}；${place(20)}`])}
      ${_kpRow(['近期低點', '—', lows.length === 20 ? `近 20 個交易日最低 ${Math.min(...lows)}（未還原除權息）` : '資料不足'])}</ul>
    <p class="kp-note">興櫃沒有漲跌停限制、流動性較差，成交價可能遠差於停損價。</p></section>`;
}
"""

KELL_PLAN_JS = HOLDINGS_CORE_JS + _JS.replace("%CAPITAL_KEY%", json.dumps(CAPITAL_KEY)).replace("%CAPITAL%", str(DEFAULT_CAPITAL)).replace(
    "%CHASE%", str(CHASE)).replace("%TOO_WIDE%", str(TOO_WIDE))
