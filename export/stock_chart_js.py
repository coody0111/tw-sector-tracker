"""個股量價圖（日／週／月 K、成交量、MACD）：族群個股彈窗、個股籌碼頁、自選股卡片共用一份。

- 首頁彈窗、籌碼頁同時只掛一張圖（`_stockChart`，關卡片 `destroyStockChart()`）。
- 自選股一頁多張：`stockKChartHTML(名稱, {ids:false})` 不給 id、靠 data-chart 找；
  `renderStockKChart(卡片, {payload, keep})` 用 keep 收每張圖，重畫前自己收掉。
- MACD 規格 docs/superpowers/specs/2026-12-16-macd.md；日週月 K docs/superpowers/specs/2026-12-16-batch2-day-week-month-k.md。
  MACD 跟著目前週期算（2026-12-18 Cody 選建議）：日 K 原始價、週／月 K 還原價；根數不夠寫「資料不足」。
"""
from export.macd_js import MACD_JS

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
.tv-chart-caption output{display:block;color:var(--ui-text);font-variant-numeric:tabular-nums;text-wrap:balance}
.tv-chart-caption output:empty,.tv-chart-history-status:empty{display:none}
@media(max-width:820px){.tv-chart{height:400px}.tv-chart-macd-legend{font-size:.66rem;max-width:calc(100% - 64px)}}
@media(max-width:820px){.tv-chart-caption output{order:2;flex-basis:100%}}
@media(max-width:540px){.tv-chart-ranges button{flex:1;min-width:44px;padding-inline:3px}}
"""

STOCK_CHART_JS = r"""
// 個股圖表只在第一次開啟個股詳情時載入；價格與成交量仍完全使用本專案資料。
// 固定版本避免 CDN 的 breaking change 讓已產生的靜態頁突然失效。
const LIGHTWEIGHT_CHARTS_SRC = 'https://cdn.jsdelivr.net/npm/lightweight-charts@5.2.0/dist/lightweight-charts.standalone.production.js';
let _lightweightChartsPromise = null;
let _stockChart = null;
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
async function renderStockKChart(root, {s = {}, payload, keep, market = '', failText = 'K 線載入失敗，請重新開啟個股詳情。'}) {
  const emerging = market === 'emerging';
  const pick = (id, key) => root.querySelector('#' + id) || root.querySelector('[data-chart="' + key + '"]');
  const container = pick('stockTvChart', 'plot');
  const status = pick('stockTvChartStatus', 'status');
  const historyStatus = pick('stockChartHistoryStatus', 'history');
  const periodStatus = pick('stockChartPeriodStatus', 'period');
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
      timeScale: {borderColor: color('--ui-line'), timeVisible: false},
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
      priceFormat: {type: 'volume'}, priceScaleId: '',
    });
    volumes.priceScale().applyOptions({scaleMargins: {top: 0.78, bottom: 0}});
    const volumeColor = color('--ui-ink-2');
    const upColor = color('--ui-up');
    // MACD 子圖（pane 1）：只畫線跟數字，不標交叉（spec 2026-12-16-macd.md）
    const lineOpts = {lineWidth: 1, priceLineVisible: false, lastValueVisible: false, crosshairMarkerVisible: false};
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
    const data = {day:mergeStockChartPoints(s, []), wk:[], mo:[]};
    // 週／月 K 只顯示 1 年，前幾年的還原收盤只給 MACD 暖機（12-18 Debugger 🔴、Cody 選多帶資料）
    const warm = {day:[], wk:[], mo:[]};
    let period = 'day';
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
      const visible = daily ? data.day.slice(-STOCK_CHART_SESSIONS[selected]) : data[period];
      ranges.hidden = !daily;
      periods.forEach(b => b.setAttribute('aria-pressed', String(b.dataset.chartPeriod === period)));
      buttons.forEach(b => b.setAttribute('aria-pressed', String(Number(b.dataset.chartMonths) === selected)));
      const missing = adjMissing ? '還原資料缺，週／月 K 為原始價' : '';
      const tail = `1 年 · 最後一根：本${period === 'wk' ? '週' : '月'}進行中`;
      periodStatus.textContent = emerging
        ? `成交均價（興櫃沒有開盤、收盤價）· 原始價${daily ? '' : ' · ' + tail}`
        : daily ? ['日 K 原始價', missing].filter(Boolean).join(' · ') : `${missing || '還原價'} · ${tail}`;
      eventText.textContent = '';
      markers.setMarkers([]);
      candles.setData(visible.map(({time, open, high, low, close}) => ({
        time, open, high, low, close, ...(!emerging && close === open ? {color: upColor, wickColor: upColor} : {})
      })));
      if (avgLine) avgLine.setData(visible.map(({time, close}) => ({time, value: close})));
      volumes.setData(visible.map(point => ({
        time: point.time,
        value: Number.isFinite(Number(point.volume)) ? Number(point.volume) : 0,
        color: volumeColor,
      })));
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
      priceGuide.applyOptions({price: last?.close ?? 0, lineVisible: !!last, axisLabelVisible: !!last});
      if (visible.length) chart.timeScale().fitContent();
      status.hidden = visible.length > 0;
      if (daily) {
        markedBars = visible.filter(p => events.has(p.time));
        markers.setMarkers(markedBars.map(p => ({
          id:p.time, time:p.time, position:'aboveBar', shape:'circle', size:0,
          color:color('--ui-text'), text:events.get(p.time)[1],
        })));
      }
    }

    buttons.forEach(button => {
      button.disabled = Number(button.dataset.chartMonths) > 3;
      button.addEventListener('click', () => {
        if (button.disabled) return;
        userSelected = true;
        selected = Number(button.dataset.chartMonths);
        showRange();
      });
    });
    periods.forEach(button => {
      button.disabled = button.dataset.chartPeriod !== 'day';
      button.addEventListener('click', () => {
        if (button.disabled) return;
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
      macdReady = true;
      for (const row of stock.events || []) {
        if (Array.isArray(row) && row.length === 6) events.set(row[0], row);
      }
      periods.forEach(b => { b.disabled = !data[b.dataset.chartPeriod].length; });
      buttons.forEach(b => { b.disabled = false; });
      historyStatus.textContent = '';
      if (!userSelected) selected = 9;
    } else {
      historyStatus.textContent = stock == null && location.protocol === 'file:'
        ? SC_FILE_HISTORY_ERROR : '長期資料尚未產生';
    }
    showRange();
    if (!data.day.length) status.textContent = '走勢資料不足';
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
STOCK_CHART_JS = STOCK_CHART_JS.replace(_LOADER_VAR, _LOADER_VAR + MACD_JS, 1)
assert MACD_JS in STOCK_CHART_JS
