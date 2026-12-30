"""Shared visual language for the static research pages."""

import hashlib
from datetime import date, datetime
from html import escape as _html_escape

from export.report_styles import PAGE_CSS as REPORT_CSS

# 共用樣式前後的標記：export/page_shell.py 靠它把已經產好的頁面（歷史存檔、每週才重產的頁）換成最新樣式。
CSS_START, CSS_END = "/*ui-shell*/", "/*/ui-shell*/"

SHARED_CSS = CSS_START + r"""
:root{
  --ui-bg:#0b0f14;--ui-surface:#11161d;--ui-surface-2:#161c24;--ui-line:#222b36;
  --ui-text:#e7ecf2;--ui-muted:#8a96a3;--ui-faint:#5d6875;
  --ui-accent:#f0b429;--ui-up:#ff5a5f;--ui-down:#22c55e;--ui-radius:8px;
  --ui-panel:var(--ui-surface);--ui-panel-2:var(--ui-surface-2);--ui-border:var(--ui-line);
  --ui-border-strong:color-mix(in srgb,var(--ui-line) 75%,var(--ui-muted));
  --ui-ink:var(--ui-text);--ui-ink-2:var(--ui-muted);--ui-ink-3:var(--ui-muted);
}
table,.num{font-variant-numeric:tabular-nums}
.btn-primary{--ui-button-bg:var(--ui-accent);--ui-button-border:var(--ui-accent);--ui-button-text:var(--ui-bg);background:var(--ui-button-bg);border-color:var(--ui-button-border);color:var(--ui-button-text)}
.ui-page-summary{display:flex;flex-wrap:wrap;gap:8px;margin:14px 0 18px}.ui-summary-item{min-width:124px;padding:9px 12px;background:var(--ui-panel);border:1px solid var(--ui-border);border-radius:var(--ui-radius)}.ui-summary-label{display:block;color:var(--ui-ink-3);font-size:.75rem;letter-spacing:.06em;text-transform:uppercase}.ui-summary-value{display:block;margin-top:2px;color:var(--ui-ink);font-size:1rem;font-weight:700;font-variant-numeric:tabular-nums}.ui-summary-note{display:block;color:var(--ui-ink-2);font-size:.75rem}
.ui-event-badge{display:inline-flex;align-items:center;gap:4px;padding:2px 7px;border:1px solid var(--ui-border-strong);border-radius:5px;color:var(--ui-ink-2);font-size:.68rem;font-weight:700;white-space:nowrap}.ui-event-badge[data-confidence="draft"]{border-style:dashed;color:var(--ui-ink-3);background:transparent}
.ui-empty{padding:16px 12px;border:1px dashed var(--ui-border-strong);border-radius:var(--ui-radius);color:var(--ui-ink-2);font-size:.75rem;text-align:center}.ui-empty strong{display:block;color:var(--ui-ink);margin-bottom:3px}.ui-card-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(230px,1fr));gap:10px}.ui-compact-card{display:grid;gap:5px;min-width:0;padding:11px 12px;background:var(--ui-panel);border:1px solid var(--ui-border);border-radius:var(--ui-radius);transition:border-color .15s,background .15s,transform .15s}.ui-compact-card:hover{border-color:var(--ui-border-strong);background:var(--ui-panel-2);transform:translateY(-1px)}.ui-card-head{display:flex;align-items:baseline;gap:7px;min-width:0}.ui-card-name{overflow:hidden;color:var(--ui-ink);font-size:.86rem;font-weight:750;text-overflow:ellipsis;white-space:nowrap}.ui-card-id{color:var(--ui-ink-3);font-size:.68rem;font-variant-numeric:tabular-nums}.ui-card-meta{overflow:hidden;color:var(--ui-ink-2);font-size:.7rem;text-overflow:ellipsis;white-space:nowrap}.ui-card-stats{display:flex;flex-wrap:wrap;align-items:center;gap:5px 9px;color:var(--ui-ink-2);font-size:.72rem;font-variant-numeric:tabular-nums}.ui-card-detail{margin-top:3px;padding-top:7px;border-top:1px solid var(--ui-border);color:var(--ui-ink-2);font-size:.72rem}
@media(max-width:640px){.ui-summary-item{flex:1 1 100px;min-width:0}.ui-card-grid{grid-template-columns:1fr}.ui-compact-card{padding:9px 10px}.ui-compact-card:hover{transform:none}}@media(prefers-reduced-motion:reduce){.ui-compact-card{transition:none}.ui-compact-card:hover{transform:none}}
""" + r"""
/* 頁內 sticky 元素須讓出頁首實際高度，由頁首的 ResizeObserver 更新。 */
:root{--ui-sans:-apple-system,"PingFang TC","Microsoft JhengHei","Noto Sans TC","Segoe UI",sans-serif;--ui-mono:ui-monospace,"Cascadia Code","Roboto Mono",monospace;--ui-serif:Georgia,"Iowan Old Style","Source Serif 4","Noto Serif TC",serif;--ui-topbar-h:60px;--ui-sticky-top:var(--ui-topbar-h);--ui-gutter:26px;--ui-max:1612px}
body{margin:0;background:var(--ui-bg);color:var(--ui-ink);font-family:var(--ui-sans);font-size:14px;font-variant-numeric:tabular-nums;line-height:1.55}
button,input,select{font-family:inherit}
/* 頁首一律 border-box：沒有全域 reset 的頁面（report／weekly）按鈕會變 44px、頁首 72px（2026-11-30 Cody「每一個點進去都怪怪的」） */
.ui-topbar,.ui-topbar *,.ui-topbar *::before,.ui-topbar *::after{box-sizing:border-box}
.ui-topbar{position:sticky;top:0;z-index:20;padding:0 var(--ui-gutter);border-bottom:1px solid var(--ui-border);background:var(--ui-bg)}
.ui-topbar-inner{display:flex;align-items:center;flex-wrap:wrap;gap:6px 20px;min-height:var(--ui-topbar-h);padding:7px 0}
/* 結算日細列（2026-12-16 Cody；JS 讀 settlement.json，讀不到整條隱藏） */
.ui-settle{display:flex;align-items:center;gap:6px;overflow-x:auto;white-space:nowrap;padding:5px 0 6px;border-top:1px solid var(--ui-border);color:var(--ui-ink-2);font-size:.75rem;line-height:1.3;font-variant-numeric:tabular-nums;scrollbar-width:none}
.ui-settle[hidden]{display:none}.ui-settle::-webkit-scrollbar{display:none}
.ui-settle:focus-visible{outline:2px solid var(--ui-ink-2);outline-offset:-2px}
.ui-settle[tabindex] .ui-settle-h{position:sticky;left:0;background:var(--ui-bg);padding-right:6px}
.ui-settle[tabindex] .ui-settle-h::after{content:" ↔";color:var(--ui-ink-2)}
.ui-settle-h{color:var(--ui-ink-3);font-weight:700}.ui-settle-sep{color:var(--ui-ink-3)}
.ui-settle-item.soon{color:var(--ui-accent);font-weight:700}.ui-settle-item.soon::before{content:"● "}
.ui-brand{min-width:0;line-height:1.3}
.ui-wordmark{color:var(--ui-ink);font-size:.9375rem;font-weight:700}
.ui-title{margin:0;color:var(--ui-ink-2);font-size:.75rem;font-weight:500;line-height:1.3}
.ui-date{display:flex;flex-direction:column;align-items:flex-end;gap:2px;margin-left:auto;font-family:var(--ui-mono);line-height:1.2;font-variant-numeric:tabular-nums}
.ui-date strong{color:var(--ui-text);font-size:.75rem;font-weight:700}
.ui-date span{color:var(--ui-ink-3);font-size:.75rem}
.ui-nav{display:flex;flex-wrap:wrap;align-items:center;gap:4px;min-width:0}
.ui-nav-link,.ui-tools-btn{display:inline-flex;align-items:center;min-height:44px;padding:4px 10px;border:0;border-bottom:2px solid transparent;background:transparent;color:var(--ui-ink-2);font:700 .9375rem/1.3 var(--ui-sans);text-decoration:none;white-space:nowrap}
.ui-nav-link:hover,.ui-tools-btn:hover,.ui-tools-menu a:hover{color:var(--ui-ink);background:var(--ui-panel-2)}
.ui-nav-link.active{color:var(--ui-ink);border-bottom-color:var(--ui-accent)}
.ui-tools-btn.active{color:var(--ui-ink);border-bottom-color:var(--ui-accent)}
.ui-nav-link:focus-visible,.ui-tools-btn:focus-visible,.ui-tools-menu a:focus-visible{outline:2px solid var(--ui-ink-2);outline-offset:-2px}
.ui-tools{position:relative;min-width:0}
.ui-tools-btn{gap:5px;cursor:pointer}
.ui-tools-menu{position:absolute;z-index:2;inset-block-start:100%;inset-inline-end:0;min-width:150px;padding:4px;border:1px solid var(--ui-border);border-radius:var(--ui-radius);background:var(--ui-panel);box-shadow:0 8px 24px #0006}
.ui-tools-menu a{display:flex;align-items:center;min-height:44px;padding:4px 10px;color:var(--ui-ink-2);text-decoration:none;white-space:nowrap}
.ui-tools-menu a[aria-current="page"]{background:var(--ui-panel-2);color:var(--ui-ink);font-weight:700}
.ui-search-box{position:relative;flex:1 1 180px;max-width:248px;min-width:0;margin-left:auto}
.ui-search{width:100%;min-height:44px;padding:6px 12px;border:1px solid var(--ui-border);border-radius:var(--ui-radius);background:var(--ui-panel);color:var(--ui-ink);font:inherit}
.ui-search::placeholder{color:var(--ui-ink-2)}
.ui-search:focus-visible{outline:2px solid var(--ui-ink-2);outline-offset:1px}
.ui-search-results,.ui-search-status{position:absolute;z-index:2;inset-block-start:100%;inset-inline:0;margin:4px 0 0;border:1px solid var(--ui-border);border-radius:var(--ui-radius);background:var(--ui-panel);box-shadow:0 8px 24px #0006}
.ui-search-results{max-height:min(360px,52vh);overflow:auto;padding:4px}
.ui-search-status{padding:10px 12px;color:var(--ui-ink-2)}
.ui-search-results a{display:flex;align-items:center;min-height:44px;padding:4px 8px;color:var(--ui-ink);text-decoration:none;overflow-wrap:anywhere}
.ui-search-results a:hover,.ui-search-results a[aria-selected="true"]{background:var(--ui-panel-2);text-decoration:underline}
.ui-main{max-width:var(--ui-max);margin:0 auto;padding:20px var(--ui-gutter) 80px}
.ui-sticky-tabs{position:sticky;top:var(--ui-sticky-top);z-index:15;background:var(--ui-bg)}
@media(max-width:1180px){:root{--ui-gutter:18px}}
@media(max-width:767px){
  :root{--ui-gutter:12px;--ui-sticky-top:0px}
  .ui-topbar{position:static}
  .ui-topbar-inner{padding:8px 0}
  .ui-date{margin-left:0;align-items:flex-start}
  .ui-nav{width:100%;margin-left:0}
  .ui-nav-link,.ui-tools-btn{padding-inline:7px}
  .ui-search-box{flex-basis:100%;max-width:none;margin-left:0}
}
@media(max-width:340px){.ui-tools-menu{inset-inline-start:0;inset-inline-end:auto}}
@media(prefers-reduced-motion:reduce){.ui-nav-link{transition:none}}
/* 全站表格自動排序（SORTABLE_TABLE_JS）：表頭變成按鈕，排序方向顯示在後面 */
.ui-sort{all:unset;cursor:pointer;white-space:inherit}.ui-sort:hover,.ui-sort:focus-visible{color:var(--ui-ink);text-decoration:underline}
th[aria-sort=ascending] .ui-sort::after{content:" ▲";font-size:.8em}th[aria-sort=descending] .ui-sort::after{content:" ▼";font-size:.8em}
th[aria-sort=ascending],th[aria-sort=descending]{color:var(--ui-text)}
""" + CSS_END

# 全站表格自動排序（2026-12-03 Cody：「只要有欄位都要做好排序」，選「所有表格」）。
# render_topbar() 會把這段帶進每一頁：頁面載入後、以及之後用 JS 產生的表（個股卡片、側欄、個股籌碼頁）都自動處理。
# - 已經有自己排序的表（表頭有 button、aria-sort 或 data-sort）跳過，不重複綁。
# - 不要排序的表加 data-nosort，而且要登記在 tests/test_ui_theme.py 的 NOSORT_ALLOWED（寫理由）。
# - 數字欄讀得懂 +3.2%、−1,234 張、1.2 億；「—」「─」「-」空白一律排最後。數字第一次點由高到低，文字由小到大。
# - 展開明細列（被上一列的 aria-controls 指到、或整列只有一格跨欄）跟著上一列一起移動。
PINNED_HEAD_CSS = """
/* 表格左右捲動的外框會讓 th 的 sticky 失效，改用 PINNED_HEAD_JS 複製一列表頭，固定在頁首下緣。 */
.hx-pin{position:sticky;top:max(0px,calc(var(--pin-top,var(--ui-sticky-top)) - 1px));z-index:5;height:0}
.hx-pin-row{display:none;overflow:hidden;background:var(--ui-surface-2);border-bottom:1px solid var(--ui-border-strong);font-size:.875rem;line-height:1.5;white-space:nowrap}
.hx-pin.on .hx-pin-row{display:flex}
.hx-pin-cell{flex:none;padding:8px 7px;overflow:hidden;background:var(--ui-surface-2);color:var(--ui-muted);font-weight:500;cursor:pointer}
.hx-pin-cell:hover{color:var(--ui-text);text-decoration:underline}
.hx-pin-cell.stick{position:sticky;left:0;z-index:1;box-shadow:1px 0 var(--ui-line)}
.hx-pin-cell[data-sort$=ending]{color:var(--ui-text)}
.hx-pin-cell[data-sort$=ending]::after{content:" ▼";font-size:.75rem}.hx-pin-cell[data-sort=ascending]::after{content:" ▲"}
"""

PINNED_HEAD_JS = r"""
// 長表表頭固定（首頁主表、籌碼頁共用）：每個 .hx-scroller 裡放 .hx-wrap（左右捲動的外框）和一張表。複本只給滑鼠用（aria-hidden），點了轉給原本表頭的排序按鈕；鍵盤與報讀走原表頭。
document.querySelectorAll('.hx-scroller').forEach(box => {
  const wrap = box.querySelector('.hx-wrap'), head = box.querySelector('thead');
  const pin = document.createElement('div'), row = document.createElement('div');
  pin.className = 'hx-pin'; pin.setAttribute('aria-hidden', 'true');
  row.className = 'hx-pin-row'; pin.append(row); box.prepend(pin);
  function build() {
    row.style.width = wrap.clientWidth + 'px';
    row.style.marginLeft = wrap.clientLeft + 'px';
    row.replaceChildren(...[...head.rows[0].cells].map(th => {
      const cell = document.createElement('span');
      const cs = getComputedStyle(th);
      cell.className = 'hx-pin-cell' + (cs.position === 'sticky' && cs.left === '0px' ? ' stick' : '');
      cell.textContent = th.textContent;
      cell.title = th.title;
      cell.dataset.sort = th.getAttribute('aria-sort') || '';
      cell.style.width = th.getBoundingClientRect().width + 'px';
      cell.style.textAlign = cs.textAlign;
      cell.onclick = () => (th.querySelector('button') || th).click();   // 有的表排序掛在 th 上
      return cell;
    }));
  }
  function place() {
    const top = parseFloat(getComputedStyle(pin).top) || 0;
    const h = head.getBoundingClientRect(), on = h.top < top && wrap.getBoundingClientRect().bottom > top + h.height * 2;
    if (on && !pin.classList.contains('on')) build();
    pin.classList.toggle('on', on);
    if (on) row.scrollLeft = wrap.scrollLeft;
  }
  const refresh = () => { build(); place(); };
  head.addEventListener('click', () => requestAnimationFrame(refresh));
  wrap.addEventListener('scroll', place, {passive: true});
  window.addEventListener('scroll', place, {passive: true});
  new ResizeObserver(refresh).observe(wrap.querySelector('table'));
  new ResizeObserver(refresh).observe(wrap);
});
"""


SORTABLE_TABLE_JS = r"""
(function(){
  if(window.__uiSortable)return;window.__uiSortable=true;
  var EMPTY=/^[\s—─\-–]*$/;
  function cellValue(td){
    if(!td)return null;
    var raw=td.dataset.sortValue!==undefined?td.dataset.sortValue:(td.dataset.v!==undefined?td.dataset.v:td.textContent);
    raw=String(raw).trim();
    if(EMPTY.test(raw))return null;
    if(raw==='持平')return 0;
    var t=raw.replace(/[−–]/g,'-').replace(/,/g,'');
    // 數字前面只允許這些符號（排名 #、名次 ▲▼↑↓、錢號）；「PCB 18 檔」「5G…」這種是文字
    var m=t.match(/^([#$▲▼△▽↑↓]?)\s*([+\-]?\d+(?:\.\d+)?)(?![\d\/])/);
    if(m&&!/^\d{1,4}[-\/]\d{1,2}([-\/]|$|\s|（)/.test(t)){
      var n=parseFloat(m[2]);if(/[▼▽↓]/.test(m[1]))n=-n;
      var rest=t.slice(m[0].length);
      if(/^\s*萬/.test(rest))n*=1e4;else if(/^\s*億/.test(rest))n*=1e8;
      // 數字後面只能接單位或括號註記；「6925 意藍」「8299 群聯」這種後面還有字的當文字
      var tail=rest.replace(/^\s*(%|張|元|檔|倍|天|週|日|萬|億|R|pp|x)?/,'').replace(/[（(].*$/,'');
      if(!/[\u4e00-\u9fffA-Za-z]{2,}/.test(tail))return n;
    }
    return raw.toLocaleLowerCase('zh-TW');
  }
  function headerRow(table){
    if(table.tHead&&table.tHead.rows.length)return table.tHead.rows[table.tHead.rows.length-1];
    var first=table.rows[0];
    if(first&&first.cells.length&&Array.prototype.every.call(first.cells,function(c){return c.tagName==='TH'}))return first;
    return null;
  }
  function groups(body,head){
    var out=[],controlled={};
    Array.prototype.forEach.call(body.querySelectorAll('[aria-controls]'),function(el){el.getAttribute('aria-controls').split(/\s+/).forEach(function(id){controlled[id]=el.closest('tr')})});
    Array.prototype.forEach.call(body.rows,function(tr){
      if(tr===head)return;
      var detail=(tr.id&&controlled[tr.id]&&controlled[tr.id]!==tr)||(tr.cells.length===1&&tr.cells[0].colSpan>1);
      if(detail&&out.length)out[out.length-1].push(tr);else out.push([tr]);
    });
    return out;
  }
  function enhance(table){
    if(table.dataset.sortReady||table.hasAttribute('data-nosort'))return;
    var head=headerRow(table);
    if(!head){table.dataset.sortReady='nohead';return}
    if(table.querySelector('th button, th[aria-sort], th[data-sort]')){table.dataset.sortReady='custom';return}
    table.dataset.sortReady='auto';
    if(!table.tBodies.length)return;
    Array.prototype.forEach.call(head.cells,function(th,col){
      var label=th.textContent.trim();
      if(!label||th.colSpan>1)return;
      th.setAttribute('aria-sort','none');
      var btn=document.createElement('button');btn.type='button';btn.className='ui-sort';
      while(th.firstChild)btn.appendChild(th.firstChild);
      btn.setAttribute('aria-label',label+'，點擊排序');
      th.appendChild(btn);
      btn.addEventListener('click',function(){
        var bodies=Array.prototype.slice.call(table.tBodies);
        var all=[];bodies.forEach(function(b){all=all.concat(groups(b,head))});
        var vals=all.map(function(g){return cellValue(g[0].cells[col])}).filter(function(v){return v!==null});
        // 多數（八成以上）是數字才算數字欄，第一次點由高到低
        var numeric=vals.length>0&&vals.filter(function(v){return typeof v==='number'}).length>=vals.length*0.8;
        var cur=th.getAttribute('aria-sort');
        var asc=cur==='none'?!numeric:cur==='descending';
        Array.prototype.forEach.call(head.cells,function(h){if(h.hasAttribute('aria-sort'))h.setAttribute('aria-sort','none')});
        th.setAttribute('aria-sort',asc?'ascending':'descending');
        function key(g){var v=cellValue(g[0].cells[col]);return numeric&&typeof v!=='number'?null:v}
        bodies.forEach(function(b){       // 多個 tbody（逆轟策略每種標籤一個）各自排
          groups(b,head).sort(function(a,c2){
            var x=key(a),y=key(c2);
            if(x===null&&y===null)return 0;if(x===null)return 1;if(y===null)return -1;
            var c=typeof x==='number'&&typeof y==='number'?x-y:String(x).localeCompare(String(y),'zh-TW');
            return asc?c:-c;
          }).forEach(function(g){g.forEach(function(tr){b.appendChild(tr)})});
        });
      });
    });
  }
  function scan(root){(root.tagName==='TABLE'?[root]:Array.prototype.slice.call(root.querySelectorAll?root.querySelectorAll('table'):[])).forEach(enhance)}
  function start(){
    scan(document);
    new MutationObserver(function(ms){ms.forEach(function(m){Array.prototype.forEach.call(m.addedNodes,function(n){if(n.nodeType===1)scan(n)})})})
      .observe(document.body,{childList:true,subtree:true});
  }
  if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',start);else start();
})();
"""


NAV_MAIN = (
    ("index.html", "族群與資金"),
    ("patterns.html", "形態掃描"),
    ("watchlist.html", "我的研究"),
)
NAV_TOOLS = (
    ("report.html", "每日報告"),
    ("recommend.html", "個股推薦"),
    ("momentum.html", "逆轟策略"),
    ("chips.html", "完整籌碼表"),
)
NAV_PAGES = NAV_MAIN + NAV_TOOLS

_TOOLS_MENU_JS = r"""
(function(){
  const tools = document.querySelector('.ui-tools');
  if (!tools) return;
  const button = tools.querySelector('.ui-tools-btn');
  const menu = tools.querySelector('.ui-tools-menu');
  function setOpen(open, restoreFocus = false) {
    menu.hidden = !open;
    button.setAttribute('aria-expanded', String(open));
    if (restoreFocus) button.focus();
  }
  button.addEventListener('click', () => setOpen(menu.hidden));
  tools.addEventListener('keydown', event => {
    if (!menu.hidden && event.key === 'Escape') {
      event.preventDefault();
      setOpen(false, true);
    }
  });
  tools.addEventListener('focusout', event => {
    if (!menu.hidden && event.relatedTarget && !tools.contains(event.relatedTarget)) setOpen(false, true);
  });
  document.addEventListener('click', event => {
    if (!menu.hidden && !tools.contains(event.target)) setOpen(false, true);
  });
})();
"""

# 網站網址（跟 notifications/stock_lookup.py 的 SITE_URL 預設一樣，測試會比對）
SITE_URL = "https://coody0111.github.io/tw-sector-tracker/"

_HEADER_SEARCH_JS = r"""
(function(){
  const box = document.querySelector('.ui-search-box');
  if (!box) return;
  const input = box.querySelector('.ui-search');
  const results = box.querySelector('.ui-search-results');
  const status = box.querySelector('.ui-search-status');
  const root = box.dataset.root;
  let request, loaded = false, options = [], active = -1, seq = 0;
  function readIndex() {
    // 興櫃（2026-12-18）另一份清單：讀不到、格式不對就當沒有，不影響上市櫃搜尋
    if (!request) request = Promise.all([fetch(root + 'stocks/_sectors.json').then(response => {
      if (!response.ok) throw Error('stock index unavailable');
      return response.json();
    }), fetch(root + 'stocks/_emerging.json').then(response => response.ok ? response.json() : []).catch(() => [])
    ]).then(([data, emergingList]) => {
      if (!data || typeof data !== 'object' || Array.isArray(data)) return null;
      const stocks = new Map(), sectors = [];
      for (const [sector, members] of Object.entries(data)) {
        if (!Array.isArray(members)) continue;
        if (sector) sectors.push(sector);
        for (const stock of members) {
          if (stock && typeof stock.stock_id === 'string' && stock.stock_id &&
              typeof stock.name === 'string' && !stocks.has(stock.stock_id)) stocks.set(stock.stock_id, stock);
        }
      }
      for (const stock of Array.isArray(emergingList) ? emergingList : []) {
        if (stock && typeof stock.stock_id === 'string' && stock.stock_id && typeof stock.name === 'string' &&
            !stocks.has(stock.stock_id)) stocks.set(stock.stock_id, {stock_id: stock.stock_id, name: stock.name, market: '興櫃'});
      }
      return {stocks: [...stocks.values()], sectors};
    }).catch(() => null).then(index => { loaded = true; return index; });
    return request;
  }
  // 異體字（淩／臺…）當同一字；股名和輸入都先折一次（2026-12-16：打「淩華」找不到凌華）
  const VARIANTS = {'淩':'凌','臺':'台','峯':'峰','羣':'群','裏':'裡','綫':'線'};
  // 全形數字／英文（注音輸入法全形模式打的「２３３０」）先轉半形（2026-12-17 Cody：搜不到）
  function fold(text) {
    return String(text).normalize('NFKC').trim().toLocaleLowerCase('zh-TW').replace(/\s+/g, '').replace(/[淩臺峯羣裏綫]/g, c => VARIANTS[c]);
  }
  // 先找「代號開頭／股名包含輸入」；完全沒有才把輸入當公司全名（凌華科技、台積電公司），
  // 找「輸入以股名開頭」的，股名長的排前面（12-16 Debugger：宏碁資訊不能被宏碁搶走第一個）
  function stockMatchesFor(stocks, query) {
    // 「代號＋股名」（貼上結果文字「6166 凌華」）也算：代號完全對、後面接股名開頭
    const direct = stocks.filter(stock => {
      const id = stock.stock_id.toLowerCase();
      const name = fold(stock.name), rest = query.slice(id.length);
      return id.startsWith(query) || name.includes(query) ||
        (rest && query.startsWith(id) && (name.startsWith(rest) || (name.length >= 2 && rest.startsWith(name))));
    });
    // 股名或代號完全相同的排第一（打「南亞」第一個是南亞，不是南亞科）
    const exact = stock => stock.stock_id.toLowerCase() === query || fold(stock.name) === query;
    if (direct.length) return direct.filter(exact).concat(direct.filter(stock => !exact(stock)));
    return stocks.filter(stock => { const n = fold(stock.name); return n.length >= 2 && query.startsWith(n); })
      .sort((a, b) => fold(b.name).length - fold(a.name).length);
  }
  function close() {
    results.hidden = status.hidden = true;
    results.replaceChildren();
    input.setAttribute('aria-expanded', 'false');
    input.removeAttribute('aria-activedescendant');
    options = [];
    active = -1;
  }
  async function update(event) {
    // 注音還在組字（「ㄌㄧㄥ」）不找，選完字 compositionend 再找，免得先跳「找不到」（2026-12-17 Debugger）。
    // 只看有沒有注音符號：有些 Android 鍵盤打數字／英文也算組字，那種照常找
    if (event && event.isComposing && /[㄀-ㄯㆠ-ㆿˊˇˋ˙]/.test(input.value)) {
      seq++; close(); return;
    }
    const mine = ++seq;
    const pending = readIndex();
    // 首頁大，股票清單要幾秒才到；先說在載入，免得看起來像壞掉（2026-12-17）
    if (!loaded) {
      status.textContent = '股票清單載入中…';
      status.hidden = !input.value.trim();
    }
    const index = await pending;
    // 等清單的時候又打了字、或按了 Esc／離開：這次的結果不用了
    if (mine !== seq || document.activeElement !== input) return;
    const query = fold(input.value);
    close();
    // 族群（連到族群績效）在前，股票（連到個股籌碼）在後，最多 8 筆
    const sectorMatches = query && index ? index.sectors.filter(name =>
      fold(name).includes(query)).slice(0, 3).map(name =>
      ({href: root + 'index.html#meta=' + encodeURIComponent(name), text: name + '（族群）'})) : [];
    const direct = query && index ? stockMatchesFor(index.stocks, query) : [];
    const related = query && index ? index.stocks.filter(stock => Array.isArray(stock.secondary) &&
      stock.secondary.some(name => fold(name).includes(query))) : [];
    const stockMatches = [...new Set([...direct, ...related])].map(stock => {
      const extra = Array.isArray(stock.secondary) && stock.secondary.length ?
        '（副族群：' + stock.secondary.join('、') + '）' : '';
      return {href: root + 'chips.html#stock=' + encodeURIComponent(stock.stock_id),
        text: stock.stock_id + ' ' + stock.name + (stock.market ? '（' + stock.market + '）' : '') + extra};
    });
    const matches = sectorMatches.concat(stockMatches).slice(0, 8);
    if (!matches.length) {
      // 直接開電腦裡的檔案（file:///…/docs/…），Chrome 不讓它讀股票清單 → 說清楚、連到網站同一頁（2026-12-17 Cody）
      if (index === null && location.protocol === 'file:') {
        const link = document.createElement('a');
        const path = String(location.pathname || '');
        const at = path.lastIndexOf('/docs/');
        link.href = '__SITE_URL__' + (at >= 0 ? path.slice(at + 6) : '');
        link.textContent = '開網站';
        status.replaceChildren('這是電腦裡的檔案，瀏覽器不讓它讀股票清單，搜尋請', link);
        status.hidden = false;
        return;
      }
      if (index === null || query) {
        status.textContent = index === null ? '搜尋資料尚未產生' : '找不到符合的股票或族群';
        status.hidden = false;
      }
      return;
    }
    options = matches.map((match, index) => {
      const link = document.createElement('a');
      link.href = match.href;
      link.textContent = match.text;
      link.id = 'ui-stock-option-' + index;
      link.tabIndex = -1;
      link.setAttribute('role', 'option');
      link.setAttribute('aria-selected', 'false');
      return link;
    });
    results.replaceChildren(...options);
    results.hidden = false;
    input.setAttribute('aria-expanded', 'true');
  }
  input.addEventListener('focus', update);
  input.addEventListener('input', update);
  input.addEventListener('compositionend', () => update());
  box.addEventListener('focusout', event => { if (!box.contains(event.relatedTarget)) { seq++; close(); } });
  input.addEventListener('keydown', event => {
    if (event.isComposing || event.keyCode === 229) return;
    if (event.key === 'Escape' && (!results.hidden || !status.hidden)) {
      event.preventDefault();
      seq++;
      close();
    } else if (options.length && event.key === 'Enter') {
      event.preventDefault();
      location.href = options[Math.max(0, active)].href;
    } else if (options.length && (event.key === 'ArrowDown' || event.key === 'ArrowUp')) {
      event.preventDefault();
      if (active >= 0) options[active].setAttribute('aria-selected', 'false');
      const step = event.key === 'ArrowDown' ? 1 : -1;
      active = active < 0 && step < 0 ? options.length - 1 : (active + step + options.length) % options.length;
      const selected = options[active];
      selected.setAttribute('aria-selected', 'true');
      input.setAttribute('aria-activedescendant', selected.id);
      selected.scrollIntoView({block:'nearest'});
    }
  });
})();
""".replace("__SITE_URL__", SITE_URL)


# 量頁首實際高度寫進 --ui-sticky-top；頁首不固定（手機版）時寫 0，頁內分頁籤就黏在最上面。
_STICKY_TOP_JS = (
    "(function(){var t=document.querySelector('.ui-topbar');if(!t)return;"
    "var r=document.documentElement;"
    "function s(){r.style.setProperty('--ui-sticky-top',"
    "(getComputedStyle(t).position==='sticky'?t.offsetHeight:0)+'px')}"
    "s();if(window.ResizeObserver)new ResizeObserver(s).observe(t);"
    "window.addEventListener('resize',s)})();"
)


# 右上資料狀態：跟 index.html 同一套字（index_generator.py 的 mode_label）
MODE_LABELS = {"close": "收盤快照", "intraday": "盤中資料，尚未收盤確認"}
_WEEKDAYS = "一二三四五六日"


def format_data_date(data_date, generated_at: datetime | None = None, note: str = "") -> str:
    """「2026-10-22（週四）｜更新 10/27 00:39」：資料日跟產生時間分開寫（2026-10-27 Cody：原本「…（週四）00:39」會被誤讀成資料日的時間）。
    index.html 右上第二行同格式。data_date 可為 date 或 'YYYY-MM-DD…' 字串；note 接在資料日後面。"""
    d = data_date if isinstance(data_date, date) else date.fromisoformat(str(data_date)[:10])
    t = (generated_at or datetime.now()).strftime("%m/%d %H:%M")
    return f"{d.isoformat()}（週{_WEEKDAYS[d.weekday()]}）{note}｜更新 {t}"


# 頁首版本含共用樣式、報告樣式、頁首 script 與導覽，寫在 <header data-ui>。改了任何一樣，舊頁面的版本就對不上：
# 頁首結算日細列（2026-12-16 Cody，規格 docs/design/specs/2026-12-16-settlement-calendar.md）：
# 讀 settlement.json、用瀏覽器當下的台北日期挑每類最近一個；不寫死在 HTML，歷史存檔也不會顯示過期日期。
_SETTLE_JS = r"""
(function(){var b=document.querySelector('.ui-settle');if(!b||!window.fetch||!window.Intl)return;
var W='日一二三四五六',TW={tw_month:1,txo_wed:1,txo_fri:1},ORDER=['tw_month','txo_wed','txo_fri','us_opex','msci'];
function parts(){var o={};new Intl.DateTimeFormat('en-CA',{timeZone:'Asia/Taipei',year:'numeric',month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',hourCycle:'h23'}).formatToParts(new Date()).forEach(function(p){o[p.type]=p.value});return o}
function md(s){var d=new Date(s+'T00:00:00Z');return (d.getUTCMonth()+1)+'/'+d.getUTCDate()+'('+W.charAt(d.getUTCDay())+')'}
function plus1(s){var d=new Date(s+'T00:00:00Z');d.setUTCDate(d.getUTCDate()+1);return d.toISOString().slice(0,10)}
fetch(b.getAttribute('data-src'),{cache:'no-cache'}).then(function(r){return r.ok?r.json():null}).then(function(c){
if(!c||!c.events)return;var p=parts(),today=p.year+'-'+p.month+'-'+p.day,late=(p.hour+':'+p.minute)>='13:30',pick={};
c.events.forEach(function(e){if(pick[e.kind])return;if(e.date<today)return;if(e.date===today&&late&&e.kind!=='us_opex')return;pick[e.kind]=e});
var items=ORDER.filter(function(k){return pick[k]}).map(function(k){return pick[k]}).sort(function(a,b){return a.date<b.date?-1:a.date>b.date?1:0});
if(!items.length)return;b.textContent='';var h=document.createElement('span');h.className='ui-settle-h';h.textContent='結算';b.appendChild(h);
items.forEach(function(e,i){if(i){var s=document.createElement('span');s.className='ui-settle-sep';s.textContent='·';b.appendChild(s)}
var el=document.createElement('span');el.className='ui-settle-item';var when=md(e.date);
if(e.date===today){when='今天'+(TW[e.kind]?' 13:30':'');el.className+=' soon'}
else if(e.prev_business_day===today){when=(plus1(today)===e.date?'明天 ':'下個交易日 ')+md(e.date);el.className+=' soon'}
if(e.kind==='us_opex')el.title='美東日期；台灣時間是隔天清晨';
if(e.kind==='msci'&&e.effective)el.title=e.effective+' 生效，台股在前一個交易日尾盤調整';
el.textContent=e.label+' '+when;b.appendChild(el)});
b.hidden=false;
function updateOverflow(){
  // Measure without the hint so the hint itself cannot keep the strip overflowing.
  b.removeAttribute('tabindex');
  if(b.scrollWidth>b.clientWidth)b.tabIndex=0;
}
updateOverflow();
if(window.ResizeObserver)new ResizeObserver(updateOverflow).observe(b);
else window.addEventListener('resize',updateOverflow);
}).catch(function(){})})();
"""

# 每次推網頁前 page_shell.refresh_pages() 會換新，scripts/healthcheck.py 也會列出還沒換的頁
# （2026-12-05 Cody：12/01 修好頁首，每週籌碼頁跟歷史存檔不會重產，一直是舊的）。
UI_VERSION = hashlib.sha1((SHARED_CSS + REPORT_CSS + _STICKY_TOP_JS + _TOOLS_MENU_JS + _HEADER_SEARCH_JS + SORTABLE_TABLE_JS + _SETTLE_JS
                           + repr((NAV_MAIN, NAV_TOOLS))).encode("utf-8")).hexdigest()[:10]


def topbar_html(title_html: str, active_href: str, date_html: str, root: str = "") -> str:
    """頁首本體：title_html、date_html 是已經跳脫好的 HTML（page_shell 從舊頁面原樣搬過來也走這裡）。"""
    link_root = _html_escape(root)
    links = "".join(
        f'<a class="ui-nav-link active" href="{link_root}{href}" aria-current="page">{label}</a>'
        if href == active_href
        else f'<a class="ui-nav-link" href="{link_root}{href}">{label}</a>'
        for href, label in NAV_MAIN
    )
    tool_links = "".join(
        f'<a role="menuitem" href="{link_root}{href}" aria-current="page">{label}</a>'
        if href == active_href else f'<a role="menuitem" href="{link_root}{href}">{label}</a>'
        for href, label in NAV_TOOLS
    )
    tool_active = " active" if any(href == active_href for href, _ in NAV_TOOLS) else ""
    return (
        f'<header class="ui-topbar" data-ui="{UI_VERSION}"><div class="ui-topbar-inner">'
        f'<div class="ui-brand"><span class="ui-wordmark">TW Sector Tracker</span><h1 class="ui-title">{title_html}</h1></div>'
        f'<nav class="ui-nav" aria-label="主要功能">{links}<div class="ui-tools">'
        f'<button type="button" class="ui-tools-btn{tool_active}" aria-haspopup="true" aria-expanded="false" '
        'aria-controls="ui-tools-menu">工具 <span aria-hidden="true">▾</span></button>'
        f'<div class="ui-tools-menu" role="menu" hidden id="ui-tools-menu" aria-label="工具">{tool_links}</div></div></nav>'
        f'<div class="ui-search-box" role="search" data-root="{link_root}">'
        '<input class="ui-search" type="search" role="combobox" aria-autocomplete="list" aria-expanded="false" '
        'aria-label="搜尋股票或族群" placeholder="搜尋股票代號、名稱或族群" aria-controls="ui-search-results" autocomplete="off">'
        '<div class="ui-search-results" id="ui-search-results" role="listbox" aria-label="搜尋結果" hidden></div>'
        '<p class="ui-search-status" role="status" hidden></p></div>'
        f"{date_html}"
        "</div>"
        f'<div class="ui-settle" hidden data-src="{link_root}settlement.json" aria-label="期貨選擇權結算日"></div>'
        "</header>"
        f"<script>{_STICKY_TOP_JS}{_TOOLS_MENU_JS}{_HEADER_SEARCH_JS}{SORTABLE_TABLE_JS}{_SETTLE_JS}</script>"
    )


def render_topbar(title: str, active_href: str, data_date=None, data_mode: str = "close",
                  generated_at: datetime | None = None, note: str = "") -> str:
    """統一頁首：頁名 h1、右上資料狀態（第一行「收盤快照／盤中資料」、第二行「日期（週幾）時間」，跟 index.html 一樣）、切頁按鈕。
    note 接在第二行後面（例：逆轟頁指數日期跟行情不同天時）；呼叫端要先跳脫。2026-10-26 Cody：各頁日期文字要統一。"""
    if data_date:
        date_part = (f'<div class="ui-date"><strong>{MODE_LABELS.get(data_mode, MODE_LABELS["close"])}</strong>'
                     f'<span>{format_data_date(data_date, generated_at, note)}</span></div>')
    else:
        date_part = '<div class="ui-date"></div>'
    return topbar_html(_html_escape(title), active_href, date_part)
