"""個股量價圖（日／週／月 K、成交量、MACD）：族群個股彈窗、個股籌碼頁、自選股卡片共用一份。

- 首頁彈窗、籌碼頁同時只掛一張圖（`_stockChart`，關卡片 `destroyStockChart()`）。
- 自選股一頁多張：`stockKChartHTML(名稱, {ids:false})` 不給 id、靠 data-chart 找；
  `renderStockKChart(卡片, {payload, keep})` 用 keep 收每張圖，重畫前自己收掉。
- MACD 規格 docs/design/specs/2026-12-16-macd.md；日週月 K docs/design/specs/2026-12-16-batch2-day-week-month-k.md。
  MACD 跟著目前週期算（2026-12-18 Cody 選建議）：日 K 原始價、週／月 K 還原價；根數不夠寫「資料不足」。
"""
from export.macd_js import MACD_JS

CHART_STYLE_JS = """
const MA_COLORS = {5:'#a5cabc',10:'#5f9fe0',20:'#ce9ddf',60:'#9f94ef'};
const VOLUME_BLUE = '#4a87c6';
function stockUp(open, close, previous) {
  return open === close ? close >= (previous ?? open) : close > open;
}
function weekDistance(week) {
  const n = week?.distance;
  return Number.isFinite(n) ? (n > 0 ? '+' : '') + n.toFixed(2) + '%' : '—';
}
// 小格、個股大圖和時間表共用。輪次與同日順序沿用產生器，不重算訊號。
function kellMarks(k) {
  const names={
    '反轉延伸':['跌太深','收盤離 10 日 EMA 太遠：低至少 5%，波動大的股票用平常單日振幅的 2 倍。只看距離，沒有看爆量和週線支撐。'],
    '楔形突破':['整理後站回均線','回檔後先窄幅整理 5 天，收盤再站上 10 日和 20 日 EMA，並突破這 5 天的最高價。'],
    '站回均線':['站回均線，但沒整理好','收盤站上兩條 EMA，但前面沒有符合 Kell 的整理，不算進場階段。'],
    'EMA 回抽站回':['拉回再站穩','整理後站回均線、離開均線之後，第一次回到均線附近（1% 內），收盤仍守住 20 日 EMA。'],
    '底部突破':['整理後突破','在均線附近整理 10 個交易日、高低價差在 8% 內，當天收盤突破這段期間的最高價。跌破均線就重新數。'],
    '衰竭延伸':['漲太遠','收盤離 10 日 EMA 太遠：高至少 5%，波動大的股票用平常單日振幅的 2 倍。'],
    '楔形回落':['跌破均線','收盤同時低於 10 日和 20 日 EMA，也低於前 5 日最低價。次數重新數。']
  };
  const candles={
    '內縮 K 棒':'上升趨勢中靠近均線（2% 內），整根落在前一根的高低範圍內，量比前一天少。',
    '外側反轉':'上升趨勢中回檔 2–5 天到均線附近（2% 內），盤中跌破前一天低點，收盤又回到那個低點上面。',
    '突破缺口':'跳空當天沒回補，量至少是前 20 日平均的 1.5 倍，開盤高過前 60 個交易日最高價，而且 60 天內第一次。'
  };
  const recent=[], extra=[];
  for (const [day,label,why] of k?.stages||[]) {
    const base=label.startsWith('底部突破 ');
    const key=base?'底部突破':label;
    if (!Object.hasOwn(names,key)) continue;
    const plain=names[key][0], note=names[key][1]+(why?'這次：'+why+'。':'');
    const count=base?' 第 '+label.slice(5)+' 次':'';
    const text=plain+count+'（'+key+'）';
    const above=key==='衰竭延伸'||key==='楔形回落';
    (day>=k.cycle?recent:extra).push({day,text,plain,note,above});
  }
  for (const [day,text] of k?.candles||[]) extra.push({day,text,plain:text,note:candles[text]||'',above:true});
  extra.sort((a,b)=>a.day.localeCompare(b.day));
  return {recent,extra};
}
// 圖表以左端第一個像素畫出區間首棒，座標可能落在 -0.5 到 0 之間。
function chartMarkX(x,width) {
  if(x==null || x<-.5 || x>width+.5) return null;
  return Math.min(width,Math.max(0,x));
}
// 相鄰的標記優先錯開高度。每排先從右邊預留寬度，再由左往右排，保留原始 K 棒座標。
const LABEL_STEP=19;
function layoutChartLabels(labels,width) {
  const counts={top:0,bottom:0};
  for(const above of [true,false]){
    const items=labels.filter(p=>p.above===above).sort((a,b)=>a.x-b.x);
    // 先估排數再分散同一日期附近的文字，避免大批標記擠到同一側。
    for(const p of items) p.w=p.text.length*12+10;
    const total=items.reduce((n,p)=>n+p.w,0);
    const lanes=Math.ceil(total/Math.max(width-32,1));
    const rows=[];
    for(const p of items){
      const available=rows.filter(r=>r.used+p.w<=width).sort((a,b)=>a.used-b.used);
      let row=available[0];
      const crowded=row && p.x-row.last.x<(p.w+row.last.w)/2;
      if(!row || rows.length<lanes || (crowded && rows.length<2)){
        row={items:[],used:0};
        rows.push(row);
      }
      row.items.push(p);
      row.used+=p.w;
      row.last=p;
    }
    counts[above?'top':'bottom']=rows.length;
    rows.forEach(({items},lane)=>{
      let right=width;
      for(let i=items.length-1;i>=0;i--){
        const p=items[i];
        p.tx=Math.min(p.x,right-p.w/2);
        right=p.tx-p.w/2;
      }
      let left=0;
      for(const p of items){
        p.lane=lane;
        p.tx=Math.max(p.tx,left+p.w/2);
        left=p.tx+p.w/2;
      }
    });
  }
  return counts;
}
function chartLabels(svg,labels,bottom) {
  const node = (name, attrs) => {
    const el=document.createElementNS(svg.namespaceURI,name);
    for(const [k,v] of Object.entries(attrs)) el.setAttribute(k,v);
    svg.append(el);
    return el;
  };
  // 引線先畫，文字用底色描邊，避免遠排引線穿過近排文字。
  for(const p of labels){
    p.ty=p.above?14+p.lane*LABEL_STEP:bottom-p.lane*LABEL_STEP;
    if(p.line) node('path',{d:`M${p.tx} ${p.ty+(p.above?4:-12)}L${p.x} ${p.y}`,
      stroke:p.focus?'#63cde4':'currentColor',opacity:p.focus?1:.62,'stroke-dasharray':'2 3'});
  }
  for(const p of labels){
    const text=node('text',{x:p.tx,y:p.ty,'text-anchor':'middle',fill:p.focus?'#63cde4':'currentColor',
      'font-size':12,'font-weight':p.focus?700:500,'paint-order':'stroke',stroke:'var(--ui-surface-2)',
      'stroke-width':3,'stroke-linejoin':'round'});
    text.textContent=p.text;
  }
}
"""

STOCK_CHART_CSS = """
.tv-chart-shell{min-width:0;position:relative;margin:14px 0 12px;padding:10px 10px 6px;border:1px solid var(--ui-border);border-radius:6px;background:var(--ui-surface-2)}
.tv-chart-controls{display:grid;gap:8px;margin-bottom:8px}
.tv-chart-ranges{display:flex;flex-wrap:wrap;gap:8px}
.tv-chart-ranges button{min-height:44px;min-width:44px;padding:4px 8px;border:1px solid var(--ui-border-strong);border-radius:6px;background:var(--ui-surface);color:var(--ui-text);font:inherit;font-size:.78rem;cursor:pointer}
.tv-chart-ranges button[aria-pressed="true"]{border-color:var(--ui-text);color:var(--ui-text);background:var(--ui-line);font-weight:700}
.tv-chart-ranges button:disabled{color:var(--ui-ink-3);border-style:dashed;cursor:default}
.tv-chart-ranges button:focus-visible{outline:2px solid var(--ui-ink-2);outline-offset:2px}
.tv-chart-history-status{margin:0;color:var(--ui-ink-2);font-size:.8rem}
.tv-chart-plot{position:relative}
.tv-chart{width:100%;height:480px}
.tv-chart-status{position:absolute;z-index:2;inset:0;display:grid;place-items:center;background:var(--ui-surface-2);color:var(--ui-ink-3);font-family:var(--ui-sans);font-size:.78rem}
.tv-chart-status[hidden]{display:none}
.tv-attribution{display:inline-flex;margin-top:5px;margin-left:auto;order:1;color:var(--ui-ink-3);font-size:.75rem;text-decoration:none}
.tv-attribution:hover{color:var(--ui-ink-2);text-decoration:underline}
.tv-chart-ranges[hidden]{display:none}
.tv-chart-macd-legend{position:absolute;z-index:1;left:4px;top:0;margin:0;padding:1px 6px;border-radius:4px;background:color-mix(in srgb,var(--panel-2,var(--ui-surface-2)) 88%,transparent);pointer-events:none;color:var(--ink-2,var(--ui-muted));font-family:var(--mono,var(--ui-mono));font-size:.72rem;white-space:normal;max-width:calc(100% - 80px);overflow-wrap:anywhere}
.tv-chart-note{margin:4px 0 0;color:var(--ink-3,var(--ui-muted));font-size:.72rem}
.tv-macd-params{font-size:.78rem;color:var(--ink-2,var(--ui-muted))}
.tv-macd-params summary{display:flex;align-items:center;gap:6px;min-height:44px;padding:4px 8px;border:1px solid var(--border-2,var(--ui-border-strong));border-radius:6px;background:var(--panel,var(--ui-surface));color:var(--ink,var(--ui-text));cursor:pointer;list-style:none}
.tv-macd-params summary::-webkit-details-marker{display:none}
.tv-macd-params summary:focus-visible{outline:2px solid var(--ink-2,var(--ui-muted));outline-offset:2px}
.tv-macd-params[open] summary{border-color:var(--ink-2,var(--ui-muted))}
.tv-macd-form{display:flex;flex-wrap:wrap;align-items:center;gap:6px 10px;margin-top:6px}
.tv-macd-form label{display:flex;align-items:center;gap:4px}
.tv-macd-form input{width:4.5em;min-height:44px;padding:4px 6px;border:1px solid var(--border-2,var(--ui-border-strong));border-radius:6px;background:var(--panel,var(--ui-surface));color:var(--ink,var(--ui-text));font:inherit;font-family:var(--mono,var(--ui-mono))}
.tv-macd-form input:focus-visible,.tv-macd-form button:focus-visible{outline:2px solid var(--ink-2,var(--ui-muted));outline-offset:2px}
.tv-macd-form button{min-height:44px;padding:4px 10px;border:1px solid var(--border-2,var(--ui-border-strong));border-radius:6px;background:var(--panel,var(--ui-surface));color:var(--ink,var(--ui-text));font:inherit;cursor:pointer}
.tv-macd-error{flex-basis:100%;margin:0;color:var(--ink,var(--ui-text))}
.tv-chart-ranges button:not(:disabled):hover{border-color:var(--ui-muted)}
.tv-chart-caption{display:flex;flex-wrap:wrap;align-items:baseline;justify-content:space-between;gap:2px 12px;margin-top:6px;font-size:.8rem;color:var(--ui-ink-2)}
.tv-chart-caption [data-chart=volume]{white-space:nowrap;font-variant-numeric:tabular-nums}
.tv-chart-caption output{display:block;color:var(--ui-text);font-variant-numeric:tabular-nums;text-wrap:balance}
.tv-chart-caption output:empty,.tv-chart-history-status:empty{display:none}
@media(max-width:820px){.tv-chart{height:400px}.tv-chart-macd-legend{font-size:.66rem;max-width:calc(100% - 64px)}}
@media(max-width:820px){.tv-chart-caption output{order:2;flex-basis:100%}}
@media(max-width:540px){.tv-chart-ranges button{flex:1;min-width:44px;padding-inline:3px}}
"""

# 首頁與籌碼頁的字級、圓角標準（2026-12-30）。其他頁還沒整理，先不套。
CHART_SCALE_CSS = """
.tv-chart-note,.tv-chart-macd-legend{font-size:.75rem}
.tv-chart-shell,.tv-chart-macd-legend{border-radius:8px}
.tv-chart-ranges button,.tv-chart-history-status,.tv-chart-status,.tv-macd-params,.tv-chart-caption{font-size:.8125rem}
"""

STOCK_CHART_JS = r"""
// 個股圖表只在第一次開啟個股詳情時載入；價格與成交量仍完全使用本專案資料。
// 固定版本避免 CDN 的 breaking change 讓已產生的靜態頁突然失效。
const LIGHTWEIGHT_CHARTS_SRC = 'https://cdn.jsdelivr.net/npm/lightweight-charts@5.2.0/dist/lightweight-charts.standalone.production.js';
let _lightweightChartsPromise = null;
let _stockChart = null;
let _weekChart = null;
let _stockChartResizeObserver = null;

function ensureLightweightCharts() {
  if (window.LightweightCharts) return Promise.resolve(window.LightweightCharts);
  if (_lightweightChartsPromise) return _lightweightChartsPromise;
  _lightweightChartsPromise = new Promise((resolve, reject) => {
    const script = document.createElement('script');
    script.src = LIGHTWEIGHT_CHARTS_SRC;
    script.async = true;
    script.dataset.lightweightCharts = '5.2.0';
    script.onload = () => window.LightweightCharts
      ? resolve(window.LightweightCharts)
      : reject(new Error('Lightweight Charts loaded without global API'));
    script.onerror = () => {
      _lightweightChartsPromise = null;
      script.remove();
      reject(new Error('Lightweight Charts download failed'));
    };
    document.head.appendChild(script);
  });
  return _lightweightChartsPromise;
}

function destroyStockChart() {
  if (_weekChart) {
    _weekChart.observer?.disconnect();
    _weekChart.chart.remove();
    _weekChart = null;
  }
  if (_stockChartResizeObserver) {
    _stockChartResizeObserver.disconnect();
    _stockChartResizeObserver = null;
  }
  if (_stockChart) {
    _stockChart.remove();
    _stockChart = null;
  }
}

const STOCK_CHART_SESSIONS = {3:60, 6:120, 9:180, 12:240};

function stockCandleIsValid(point) {
  return typeof point.time === 'string' && /^[0-9]{4}-[0-9]{2}-[0-9]{2}$/.test(point.time)
    && [point.open, point.high, point.low, point.close].every(Number.isFinite);
}

// 興櫃（2026-12-18）：每列 [日期, 高, 低, 均價, 量]，沒有開收盤 → 開＝收＝均價
function stockAvgPoints(rows) {
  if (!Array.isArray(rows)) return [];
  return rows.filter(row => Array.isArray(row) && row.length === 5)
    .map(([time, high, low, avg, volume]) => ({time, open: avg, high, low, close: avg, volume}))
    .filter(stockCandleIsValid);
}

function stockHistoryPoints(rows) {
  if (!Array.isArray(rows)) return [];
  return rows.filter(row => Array.isArray(row) && row.length === 6)
    .map(([time, open, high, low, close, volume]) => ({time, open, high, low, close, volume}))
    .filter(stockCandleIsValid);
}

function mergeStockChartPoints(s, history) {
  // opens/highs/lows/closes 某天可能是 null（該檔那天官方OHLC沒抓到，只有收盤價），
  // 但 Number(null)===0 而 Number.isFinite(0)===true——直接 Number() 轉型會讓「缺值」
  // 變成一根 open/high/low 都是0元的假K棒，把整張圖的價格軸壓爆。要先把 null/undefined
  // 轉成 NaN 才能讓 isFinite 正確濾掉這天。
  const toPrice = v => (v === null || v === undefined) ? NaN : Number(v);
  const byDate = new Map(history.map(point => [point.time, point]));
  (s.iso_dates || []).forEach((time, index) => byDate.set(time, {
    time,
    open: toPrice(s.opens[index]),
    high: toPrice(s.highs[index]),
    low: toPrice(s.lows[index]),
    close: toPrice(s.closes[index]),
    volume: s.volumes[index],
  }));
  return [...byDate.values()].filter(stockCandleIsValid).sort((a,b) => a.time.localeCompare(b.time));
}

// ids：首頁彈窗、籌碼頁（同時一張圖）用舊 id；自選股卡片一頁好幾張，不給 id、只靠 data-chart
function stockKChartHTML(name, {ids = true} = {}) {
  const id = name => ids ? ` id="${name}"` : '';
  return `<div class="tv-chart-shell">
    <div class="tv-chart-controls">
      <div class="tv-chart-ranges" role="group" aria-label="K 線週期">
        <button type="button" data-chart-period="day" aria-pressed="true">日 K</button>
        <button type="button" data-chart-period="wk" aria-pressed="false" disabled>週 K</button>
        <button type="button" data-chart-period="mo" aria-pressed="false" disabled>月 K</button>
      </div>
      <div${id('stockChartRanges')} data-chart="ranges" class="tv-chart-ranges" role="group" aria-label="日 K 區間">
        <button type="button" data-chart-months="3" aria-pressed="true">3 個月</button>
        <button type="button" data-chart-months="6" aria-pressed="false" disabled>6 個月</button>
        <button type="button" data-chart-months="9" aria-pressed="false" disabled>9 個月</button>
        <button type="button" data-chart-months="12" aria-pressed="false" disabled>12 個月</button>
      </div>
      <details${id('stockMacdParams')} data-chart="params" class="tv-macd-params">
        <summary>MACD 參數 <span data-macd-label>12/26/9</span></summary>
        <div class="tv-macd-form">
          <label>快線<input type="number" inputmode="numeric" min="2" max="100" step="1" data-macd="fast" aria-label="MACD 快線天數"></label>
          <label>慢線<input type="number" inputmode="numeric" min="2" max="100" step="1" data-macd="slow" aria-label="MACD 慢線天數"></label>
          <label>訊號<input type="number" inputmode="numeric" min="2" max="100" step="1" data-macd="signal" aria-label="MACD 訊號線天數"></label>
          <button type="button" data-macd-apply>套用</button>
          <button type="button" data-macd-reset>回預設 12/26/9</button>
          <p class="tv-macd-error" role="alert" hidden></p>
        </div>
      </details>
    </div>
    <div class="tv-chart-plot">
      <div${id('stockTvChartStatus')} data-chart="status" class="tv-chart-status" role="status">K 線載入中…</div>
      <div${id('stockTvChart')} data-chart="plot" class="tv-chart" aria-label="${scEsc(name)} K 線、成交量與 MACD"></div>
      <p${id('stockMacdLegend')} data-chart="legend" class="tv-chart-macd-legend" aria-live="off"></p>
    </div>
    <p${id('stockChartHistoryStatus')} data-chart="history" class="tv-chart-history-status" role="status">正在讀取較長日 K…</p>
    <div class="tv-chart-caption">
      <span${id('stockChartPeriodStatus')} data-chart="period" role="status"></span>
      <span${id('stockChartVolume')} data-chart="volume"></span>
      <a class="tv-attribution" href="https://www.tradingview.com/" target="_blank" rel="noopener noreferrer">圖表技術由 TradingView 提供</a>
      <output${id('stockChartEvent')} data-chart="event"></output>
    </div>
    <p class="tv-chart-note">MACD：DIF＝快線 EMA−慢線 EMA、MACD＝DIF 的訊號線 EMA、柱＝DIF−MACD；預設 12/26/9，參數存在這台瀏覽器；跟著目前的日／週／月 K 算（用的價格見上一行），根數不夠就不畫。</p>
  </div>`;
}

function stockEventText(row) {
  if (!row) return '';
  const [day, , kind, before, reference, base] = row;
  return `${day} ${kind} · 事件前收盤 ${before ?? '—'} · 參考價 ${reference ?? '—'} · 漲跌基準 ${base ?? '—'}`;
}

const MACD_PARAMS_EVENT = 'tw-macd-params';

// keep(chart, observer)：一頁好幾張圖時由呼叫端收；沒給就是單張圖頁面，記在 _stockChart（destroyStockChart 收）
// market：'emerging'＝興櫃，畫成交均價線＋高低區間（沒有開盤、收盤價，spec 2026-12-18-emerging-stocks.md §4）
async function renderStockKChart(root, {s = {}, payload, keep, paired = false, weekly = false, initialMonths = 9, market = '', failText = 'K 線載入失敗，請重新開啟個股詳情。'}) {
  const emerging = market === 'emerging';
  const pick = (id, key) => root.querySelector('#' + id) || root.querySelector('[data-chart="' + key + '"]');
  const container = pick('stockTvChart', 'plot');
  const status = pick('stockTvChartStatus', 'status');
  const historyStatus = pick('stockChartHistoryStatus', 'history');
  const periodStatus = pick('stockChartPeriodStatus', 'period');
  const volumeNote = pick('stockChartVolume', 'volume');
  const eventText = pick('stockChartEvent', 'event');
  const ranges = pick('stockChartRanges', 'ranges');
  const macdLegend = pick('stockMacdLegend', 'legend');
  const paramsBox = pick('stockMacdParams', 'params');
  const periods = [...root.querySelectorAll('button[data-chart-period]')];
  const buttons = [...ranges.querySelectorAll('button[data-chart-months]')];

  try {
    const LightweightCharts = await ensureLightweightCharts();
    if (!container.isConnected) return;
    const styles = getComputedStyle(document.documentElement);
    const color = name => styles.getPropertyValue(name).trim();
    const markerFont = 12;
    const chart = LightweightCharts.createChart(container, {
      width: container.clientWidth,
      height: container.clientHeight,
      layout: {
        fontSize: markerFont,
        background: {type: LightweightCharts.ColorType.Solid, color: color('--ui-panel-2')},
        textColor: color('--ui-ink-2'),
        fontFamily: 'ui-monospace, "IBM Plex Mono", "Cascadia Code", monospace',
        attributionLogo: true,
      },
      grid: {
        vertLines: {color: color('--ui-border')},
        horzLines: {color: color('--ui-border')},
      },
      rightPriceScale: {borderColor: color('--ui-line')},
      timeScale: {borderColor: color('--ui-line'), timeVisible: false,
        lockVisibleTimeRangeOnResize: paired && !weekly},
      crosshair: {mode: LightweightCharts.CrosshairMode.Normal},
    });
    const candles = emerging
      ? chart.addSeries(LightweightCharts.BarSeries, {
        upColor: color('--ui-ink-2'), downColor: color('--ui-ink-2'), openVisible: false, thinBars: true,
        priceLineVisible: false, lastValueVisible: false,
      })
      : chart.addSeries(LightweightCharts.CandlestickSeries, {
        upColor: color('--ui-up'), downColor: color('--ui-down'), borderVisible: false,
        wickUpColor: color('--ui-up'), wickDownColor: color('--ui-down'),
        priceLineVisible: false, lastValueVisible: false,
      });
    const avgLine = emerging ? chart.addSeries(LightweightCharts.LineSeries, {
      color: color('--ui-text'), lineWidth: 2, priceLineVisible: false, lastValueVisible: false,
    }) : null;
    candles.priceScale().applyOptions({scaleMargins: {top: 0.08, bottom: 0.28}});
    const priceGuide = candles.createPriceLine({
      price: 0, color: color('--ui-ink-2'), axisLabelTextColor: color('--ui-bg'),
      lineVisible: false, axisLabelVisible: false,
    });

    const volumes = chart.addSeries(LightweightCharts.HistogramSeries, {
      // 疊在價格窗的量柱不能借用右側價格刻度。最新一根的量改列在圖下。
      priceFormat: {type: 'volume'}, priceScaleId: '', lastValueVisible: false, priceLineVisible: false,
    });
    volumes.priceScale().applyOptions({scaleMargins: {top: 0.78, bottom: 0}});
    const volumeColor = VOLUME_BLUE;
    const upColor = color('--ui-up');
    // MACD 子圖（pane 1）：只畫線跟數字，不標交叉（spec 2026-12-16-macd.md）
    const lineOpts = {lineWidth: 1, priceLineVisible: false, lastValueVisible: false, crosshairMarkerVisible: false};
    const emaLines = paired ? [10,20].map(n=>chart.addSeries(LightweightCharts.LineSeries, {
      ...lineOpts, color: MA_COLORS[n], lineWidth: 2
    })) : [];
    let kell = null, marks = null, planLines = null, padded = false;
    const oscSeries = chart.addSeries(LightweightCharts.HistogramSeries, {
      priceLineVisible: false, lastValueVisible: false, priceFormat: {type: 'price', precision: 2, minMove: 0.01},
    }, 1);
    const difSeries = chart.addSeries(LightweightCharts.LineSeries, {...lineOpts, color: MACD_COLORS.dif}, 1);
    const sigSeries = chart.addSeries(LightweightCharts.LineSeries, {...lineOpts, color: MACD_COLORS.signal}, 1);
    const narrow = typeof window.matchMedia === 'function' && window.matchMedia('(max-width:820px)').matches;
    const macdPane = typeof chart.panes === 'function' ? chart.panes()[1] : null;
    if (macdPane) macdPane.setHeight(narrow ? 90 : 110);
    const fmtMacd = v => (v >= 0 ? ' ' : '') + v.toFixed(2);
    // 只有內嵌的短資料時暖機不夠、數字不準（12-16 Debugger：60 根算出 1.91，正確 2.19）→ 長期資料到了才畫
    let macdReady = false;
    let macdParams = loadMacdParams();
    const macdName = () => `MACD(${macdParams.fast},${macdParams.slow},${macdParams.signal})`;
    // 手機：參數已寫在「MACD 參數」按鈕上，數字列省掉前綴、維持一行；名稱跟數字之間用不換行空白（12-17 Debugger 🟡）
    const pair = (name, v) => `${name}\u00a0${fmtMacd(v).trim()}`;
    const macdText = row => {
      const head = narrow ? '' : `${macdName()}  `;
      if (!macdReady) return `${head}MACD 需要長期資料`;
      if (!row) return `${head}資料不足`;
      return head + [pair('DIF', row.dif), pair('MACD', row.macd), pair('OSC', row.osc)].join(narrow ? ' ' : '  ');
    };
    let lastMacd = null;
    function placeMacdLegend() {
      const pricePane = typeof chart.panes === 'function' ? chart.panes()[0] : null;
      if (macdLegend && pricePane) macdLegend.style.top = (pricePane.getHeight() + 4) + 'px';
    }
    function describeMacd(param) {
      if (!macdLegend) return;
      const dif = param.seriesData?.get(difSeries), sig = param.seriesData?.get(sigSeries);
      const hovered = (dif && Number.isFinite(dif.value) && sig && Number.isFinite(sig.value))
        ? {dif: dif.value, macd: sig.value, osc: dif.value - sig.value} : null;
      macdLegend.textContent = macdText(param.time === undefined ? lastMacd : hovered);
    }
    const markers = LightweightCharts.createSeriesMarkers(candles, []);
    const events = new Map();
    let focusedRow = null, selectionNote = null, revealCount = 0;
    const visibleDays=()=>data.day.slice(-Math.max(STOCK_CHART_SESSIONS[selected],revealCount));
    function selectRow(row) {
      focusedRow?.setAttribute('aria-pressed','false');
      focusedRow=row;
      revealCount=0;
      row?.setAttribute('aria-pressed','true');
      if (selectionNote) selectionNote.textContent=row
        ? '標亮 '+row.dataset.kellDay+' · '+row.dataset.kellName : '';
    }
    let redrawMarks = null;
    if (paired && !weekly) {
      const overlay = document.createElementNS('http://www.w3.org/2000/svg','svg');
      overlay.style.cssText='position:absolute;inset:0;z-index:1;pointer-events:none;width:100%;height:100%;color:var(--ui-text)';
      overlay.setAttribute('aria-hidden','true');
      container.after(overlay);
      let frame, lastLayout;
      const baseHeight=container.clientHeight;
      const scale=chart.timeScale();
      // 密集時增加價格窗高度，讓標籤留在 K 棒上下的空白區，不擠入成交量。
      function reserveLabelSpace(rows) {
        const extra=Math.max(0,rows.top+rows.bottom-5)*26;
        const height=baseHeight+extra;
        if(container.clientHeight!==height){
          container.style.height=height+'px';
          chart.resize(container.clientWidth,height,true);
          macdPane?.setHeight(narrow?90:110);
          // 圖表在下一幀才套用新高度，不能用舊窗高來算新排數的留白。
          redrawMarks();
          return false;
        }
        const pane=chart.panes()[0].getHeight();
        const layout=[rows.top,rows.bottom,pane].join(',');
        if(layout===lastLayout) return true;
        lastLayout=layout;
        placeMacdLegend();
        const top=Math.max(.12,(rows.top*LABEL_STEP+10)/pane);
        const bottom=Math.max(.32,.22+(rows.bottom*LABEL_STEP+10)/pane);
        if(top+bottom<1) candles.priceScale().applyOptions({scaleMargins:{top,bottom}});
        redrawMarks();
        return false;
      }
      // Kell 關鍵價（黃）與停損（紅）：從內縮 K 棒那天畫到右邊，文字寫在線旁
      function drawPlanLines(svg,width){
        if(!planLines) return;
        const from=chartMarkX(scale.timeToCoordinate(planLines.from),width) ?? 0;
        for(const [name,price,tone,dy] of [['關鍵價',planLines.key,'#f5b942',-7],['停損',planLines.stop,'#ff8f8f',18]]){
          const y=candles.priceToCoordinate(price);
          if(y==null) continue;
          const line=document.createElementNS(svg.namespaceURI,'path');
          for(const [k,v] of Object.entries({d:`M${from} ${y}H${width}`,stroke:tone,'stroke-width':1,'stroke-dasharray':'6 4','data-plan':name})) line.setAttribute(k,v);
          const text=document.createElementNS(svg.namespaceURI,'text');
          for(const [k,v] of Object.entries({x:width-4,y:y+dy,'text-anchor':'end',fill:tone,'font-size':14,'font-weight':700,
            'paint-order':'stroke',stroke:'var(--ui-surface-2)','stroke-width':4,'stroke-linejoin':'round'})) text.setAttribute(k,v);
          text.textContent=`${name} ${price}`;
          svg.append(line,text);
        }
      }
      const panel=root.closest('.skv-pair');
      selectionNote=document.createElement('p');
      selectionNote.className='skv-selection';
      selectionNote.setAttribute('role','status');
      container.parentElement.before(selectionNote);
      const toggle=panel.querySelector('[data-kell-all]');
      const extraList=panel.querySelector('[data-kell-extra]');
      toggle.addEventListener('change',()=>{
        extraList.hidden=!toggle.checked;
        if (!toggle.checked && focusedRow && extraList.contains(focusedRow)) selectRow(null);
        if (period!=='day') {period='day';showRange();}
        else redrawMarks();
      });
      panel.querySelector('.skv-timeline').addEventListener('click',e=>{
        const row=e.target.closest('[data-kell-day]');
        if (!row) return;
        const i=data.day.findIndex(b=>b.time===row.dataset.kellDay);
        if (i<0) return;
        selectRow(row);
        period='day';
        const span=data.day.length-i;
        revealCount=span;
        if (span>STOCK_CHART_SESSIONS[selected])
          selected=[6,9,12].find(m=>STOCK_CHART_SESSIONS[m]>=span)||12;
        showRange();
        container.scrollIntoView({block:'center',behavior:'instant'});
      });
      redrawMarks=()=>{
        cancelAnimationFrame(frame);
        frame=requestAnimationFrame(()=>{
          overlay.replaceChildren();
          if (!container.isConnected || !kell) return;
          if (period!=='day') {reserveLabelSpace({top:0,bottom:0});return;}
          const width=scale.width();
          if(!width) return;
          const {recent,extra}=marks;
          const labels=[];
          const bars=new Map(visibleDays().map(b=>[b.time,b]));
          for(const mark of toggle.checked ? recent.concat(extra) : recent) {
            const bar=bars.get(mark.day);
            if (!bar) continue;
            const x=chartMarkX(scale.timeToCoordinate(bar.time),width);
            if(x==null) continue;
            const above=mark.above && !events.has(bar.time);
            const focus=mark.day===focusedRow?.dataset.kellDay && mark.plain===focusedRow.dataset.kellName;
            labels.push({text:mark.plain,x,bar,above,line:true,focus});
          }
          if(!reserveLabelSpace(layoutChartLabels(labels,width))) return;
          for(const label of labels){
            const {bar,x,focus}=label;
            const high=candles.priceToCoordinate(bar.high),low=candles.priceToCoordinate(bar.low);
            if(high==null || low==null) continue;
            label.y=label.above?high:low;
            if(focus) {
              const rect=document.createElementNS(overlay.namespaceURI,'rect');
              const w=Math.max(9,scale.options().barSpacing+4);
              for (const [key,v] of Object.entries({x:x-w/2,y:high-5,width:w,height:low-high+10,
                rx:3,stroke:'#63cde4','stroke-width':2,fill:'#63cde4','fill-opacity':.18,'data-day':bar.time}))
                rect.setAttribute(key,v);
              overlay.append(rect);
            }
          }
          drawPlanLines(overlay,width);
          chartLabels(overlay,labels.filter(p=>p.y!=null),chart.panes()[0].getHeight()*.78-5);
        });
      };
      scale.subscribeVisibleLogicalRangeChange(redrawMarks);
      candles.priceScale().applyOptions({scaleMargins:{top:.12,bottom:.32}});
    }
    const data = {day:mergeStockChartPoints(s, []), wk:[], mo:[]};
    // 週／月 K 只顯示 1 年，前幾年的還原收盤只給 MACD 暖機（12-18 Debugger 🔴、Cody 選多帶資料）
    const warm = {day:[], wk:[], mo:[]};
    let period = weekly ? 'wk' : 'day';
    let selected = 3;
    let userSelected = false;
    let adjMissing = false;

    let markedBars = [];
    function markerAt(point) {
      // 5.2.0 觸控可能只回鄰近交易日。aboveBar、size:0 的單個全形字
      // 中心在最高價上方 3px + 0.6 個字高。每次用當前座標，跟隨縮放與平移。
      if (!point || period !== 'day') return;
      let nearest, distance = Infinity;
      for (const bar of markedBars) {
        const x = chart.timeScale().timeToCoordinate(bar.time);
        const y = candles.priceToCoordinate(bar.high);
        if (x == null || y == null) continue;
        const dx = Math.abs(point.x - x);
        const dy = Math.abs(point.y - (y - 3 - markerFont * 0.6));
        if (dx <= markerFont/2 && dy <= markerFont/2 && dx + dy < distance) {
          nearest = events.get(bar.time);
          distance = dx + dy;
        }
      }
      return nearest;
    }
    function describeEvent({time, hoveredObjectId, point}) {
      // Lightweight Charts 可能回傳原始 ISO 字串，也可能給 BusinessDay。
      const day = time?.year ? [time.year, time.month, time.day].map(n => String(n).padStart(2, '0')).join('-') : time;
      const row = events.get(hoveredObjectId) || markerAt(point) || events.get(day);
      eventText.textContent = period === 'day' ? stockEventText(row) : '';
    }
    chart.subscribeCrosshairMove(param => { describeEvent(param); describeMacd(param); });
    chart.subscribeClick(describeEvent);

    function showRange() {
      const daily = period === 'day';
      const visible = daily ? visibleDays() : data[period];
      ranges.hidden = !daily;
      periods.forEach(b => b.setAttribute('aria-pressed', String(b.dataset.chartPeriod === period)));
      buttons.forEach(b => b.setAttribute('aria-pressed', String(Number(b.dataset.chartMonths) === selected)));
      const missing = adjMissing ? '還原資料缺，週／月 K 為原始價' : '';
      const tail = paired && period==='wk' && kell?.partial===false ? '1 年' : `1 年 · 最後一根：本${period === 'wk' ? '週' : '月'}進行中`;
      periodStatus.textContent = emerging
        ? `成交均價（興櫃沒有開盤、收盤價）· 原始價${daily ? '' : ' · ' + tail}`
        : daily ? ['日 K 原始價', missing].filter(Boolean).join(' · ') : `${missing || '還原價'} · ${tail}`;
      eventText.textContent = '';
      markers.setMarkers([]);
      const history = data[period];
      const offset = history.length-visible.length;
      candles.setData(visible.map(({time, open, high, low, close}, i) => {
        const tone = stockUp(open,close,history[offset+i-1]?.close) ? upColor : color('--ui-down');
        return {time, open, high, low, close, ...(!emerging && close===open ? {color:tone,wickColor:tone} : {})};
      }));
      const pairs = daily ? kell?.ema : period==='wk' ? kell?.week?.ema : null;
      emaLines.forEach((line,j)=>line.setData(visible.map(({time},i)=>{
        const value = pairs?.[offset+i]?.[j];
        return Number.isFinite(value) ? {time,value} : {time};
      })));
      if (avgLine) avgLine.setData(visible.map(({time, close}) => ({time, value: close})));
      volumes.setData(visible.map(({time,volume}) => Number.isFinite(volume)
        ? {time, value:volume, color:volumeColor} : {time}));
      // MACD 用暖機收盤＋這個週期的全部資料算、再切顯示區間；算不出來的暖機段留空不畫
      // 柱子顏色要看前一根，所以用全部資料算好顏色再切（區間第一根也看得到前一根）
      const full = data[period];
      const closes = warm[period].concat(full.map(point => point.close));
      const macdAll = macdReady
        ? computeMacd(closes, macdParams.fast, macdParams.slow, macdParams.signal) : [];
      const barColors = macdAll.map((row, i) => row ? macdBarColor(row.osc, macdAll[i - 1]?.osc) : null);
      const keepTail = rows => rows.slice(-visible.length || full.length);
      const macdRows = keepTail(macdAll), macdBarColors = keepTail(barColors);
      const macdVisible = visible.map((point, i) => ({time: point.time, row: macdRows[i] || null, color: macdBarColors[i]}));
      oscSeries.setData(macdVisible.map(({time, row, color: barColor}) => row
        ? {time, value: row.osc, color: barColor} : {time}));
      difSeries.setData(macdVisible.map(({time, row}) => row ? {time, value: row.dif} : {time}));
      sigSeries.setData(macdVisible.map(({time, row}) => row ? {time, value: row.macd} : {time}));
      lastMacd = macdVisible.length ? macdVisible[macdVisible.length - 1].row : null;
      if (macdLegend) macdLegend.textContent = macdText(lastMacd);
      if (typeof requestAnimationFrame === 'function') requestAnimationFrame(placeMacdLegend);
      const last = visible[visible.length - 1];
      if (volumeNote) volumeNote.textContent = '最新量 ' + (Number.isFinite(last?.volume)
        ? last.volume.toLocaleString('zh-TW') + (emerging ? ' 股' : ' 張') : '—');
      priceGuide.applyOptions({price: last?.close ?? 0, lineVisible: !!last, axisLabelVisible: !!last});
      // 右邊留白給關鍵價、停損的文字，不壓到最後幾根 K 棒
      if (planLines || padded) {
        padded = !!planLines && daily;
        chart.timeScale().applyOptions({rightOffset: padded
          ? Math.ceil(visible.length * 100 / Math.max(container.clientWidth - 170, 100)) : 0});
      }
      if (visible.length) chart.timeScale().fitContent();
      status.hidden = visible.length > 0;
      if (daily) {
        markedBars = visible.filter(p => events.has(p.time));
        const points = markedBars.map(p => ({
          id:p.time, time:p.time, position:'aboveBar', shape:'circle', size:0,
          color:color('--ui-text'), text:events.get(p.time)[1],
        }));
        markers.setMarkers(points);
      }
      redrawMarks?.();
    }

    buttons.forEach(button => {
      button.disabled = Number(button.dataset.chartMonths) > 3;
      button.addEventListener('click', () => {
        if (button.disabled) return;
        userSelected = true;
        selectRow(null);
        selected = Number(button.dataset.chartMonths);
        showRange();
      });
    });
    periods.forEach(button => {
      button.disabled = button.dataset.chartPeriod !== 'day';
      button.addEventListener('click', () => {
        if (button.disabled) return;
        selectRow(null);
        period = button.dataset.chartPeriod;
        showRange();
      });
    });
    // MACD 參數面板：不合法就不套用、說明原因；合法就存起來，同一頁每張圖一起換（2026-12-18 Debugger 🟡1）
    if (paramsBox) {
      const inputs = [...paramsBox.querySelectorAll('input[data-macd]')];
      const label = paramsBox.querySelector('[data-macd-label]');
      const error = paramsBox.querySelector('.tv-macd-error');
      const syncParams = () => {
        inputs.forEach(input => { input.value = String(macdParams[input.dataset.macd]); });
        if (label) label.textContent = `${macdParams.fast}/${macdParams.slow}/${macdParams.signal}`;
      };
      const applyParams = next => {
        macdParams = next; syncParams();
        if (error) error.hidden = true;
        showRange();
      };
      const onParams = event => {
        if (!container.isConnected) { window.removeEventListener(MACD_PARAMS_EVENT, onParams); return; }
        applyParams(event.detail);
      };
      const broadcast = typeof window.dispatchEvent === 'function' && typeof CustomEvent === 'function';
      if (broadcast) window.addEventListener(MACD_PARAMS_EVENT, onParams);
      const useParams = next => {
        saveMacdParams(next);
        if (broadcast) window.dispatchEvent(new CustomEvent(MACD_PARAMS_EVENT, {detail: next}));
        else applyParams(next);
      };
      const applyInputs = () => {
        const next = parseMacdParams(Object.fromEntries(inputs.map(input => [input.dataset.macd, Number(input.value)])));
        if (!next) {
          if (error) { error.textContent = '要是 2～100 的整數，而且快線要小於慢線；這次沒有套用。'; error.hidden = false; }
          return;
        }
        useParams(next);
      };
      paramsBox.querySelector('[data-macd-apply]')?.addEventListener('click', applyInputs);
      paramsBox.querySelector('[data-macd-reset]')?.addEventListener('click', () => useParams({...MACD_DEFAULT}));
      inputs.forEach(input => input.addEventListener('keydown', event => {
        if (event.key === 'Enter') { event.preventDefault(); applyInputs(); }
      }));
      syncParams();
    }
    if (data.day.length) showRange();
    let observer = null;
    if ('ResizeObserver' in window) {
      observer = new ResizeObserver(entries => {
        const width = Math.floor(entries[0].contentRect.width);
        if (width > 0) chart.applyOptions({width});
        redrawMarks?.();
        if (typeof requestAnimationFrame === 'function') requestAnimationFrame(placeMacdLegend);
      });
      observer.observe(container);
    }
    if (keep) keep(chart, observer);
    else { _stockChart = chart; _stockChartResizeObserver = observer; }
    const stock = await payload;
    if (!container.isConnected) return;
    const points = emerging ? stockAvgPoints : stockHistoryPoints;
    const history = points(emerging ? stock?.avg : stock?.ohlcv);
    if (history.length) {
      data.day = emerging ? history : mergeStockChartPoints(s, history);
      data.wk = points(stock.wk);
      data.mo = points(stock.mo);
      const warmCloses = rows => Array.isArray(rows) && rows.every(Number.isFinite) ? rows : [];
      warm.wk = warmCloses(stock.wk_warm);
      warm.mo = warmCloses(stock.mo_warm);
      adjMissing = !!stock.adj_missing;
      if (paired && stock.kell?.date===history.at(-1)?.time) {
        kell=stock.kell;
        if (!weekly) marks=kellMarks(kell);
      }
      const pivot = marks && kell.plan?.pivot;
      if (pivot && ['wait','broken'].includes(pivot.state)) {
        // 除權息前後價位不同：線從最後一次事件日開始畫
        const later = (stock.events || []).map(row => row[0]).filter(day => day > pivot.since && day <= kell.date);
        planLines = {key:pivot.key, stop:pivot.stop, from:[pivot.since, ...later].sort().at(-1)};
      }
      macdReady = true;
      for (const row of stock.events || []) {
        if (Array.isArray(row) && row.length === 6) events.set(row[0], row);
      }
      periods.forEach(b => { b.disabled = !data[b.dataset.chartPeriod].length; });
      buttons.forEach(b => { b.disabled = false; });
      historyStatus.textContent = '';
      if (!userSelected) selected = initialMonths;
    } else {
      historyStatus.textContent = stock == null && location.protocol === 'file:'
        ? SC_FILE_HISTORY_ERROR : '長期資料尚未產生';
    }
    showRange();
    if (weekly && !data.wk.length) status.textContent='週 K 資料不足 —';
    else if (!data.day.length) status.textContent = '走勢資料不足';
  } catch (error) {
    if (!container.isConnected) return;
    status.hidden = false;
    status.setAttribute('role', 'alert');
    status.textContent = failText;
    console.error(error);
  }
}
"""

_LOADER_VAR = "let _lightweightChartsPromise = null;" + chr(10)
# MACD 函式（computeMacd、macdBarColor、參數讀寫）放在載入器變數後面
STOCK_CHART_JS = STOCK_CHART_JS.replace(_LOADER_VAR, _LOADER_VAR + MACD_JS + CHART_STYLE_JS, 1)
assert MACD_JS in STOCK_CHART_JS
