"""族群個股彈窗與個股籌碼頁共用的量價圖。每個頁面同時只掛載一張圖。"""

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
.tv-chart{width:100%;height:360px}
.tv-chart-status{position:absolute;z-index:2;inset:0;display:grid;place-items:center;background:var(--ui-surface-2);color:var(--ui-ink-3);font-family:var(--ui-sans);font-size:.78rem}
.tv-chart-status[hidden]{display:none}
.tv-attribution{display:inline-flex;margin-top:5px;margin-left:auto;order:1;color:var(--ui-ink-3);font-size:.75rem;text-decoration:none}
.tv-attribution:hover{color:var(--ui-ink-2);text-decoration:underline}
.tv-chart-ranges[hidden]{display:none}
.tv-chart-ranges button:not(:disabled):hover{border-color:var(--ui-muted)}
.tv-chart-caption{display:flex;flex-wrap:wrap;align-items:baseline;justify-content:space-between;gap:2px 12px;margin-top:6px;font-size:.8rem;color:var(--ui-ink-2)}
.tv-chart-caption output{display:block;color:var(--ui-text);font-variant-numeric:tabular-nums;text-wrap:balance}
.tv-chart-caption output:empty,.tv-chart-history-status:empty{display:none}
@media(max-width:820px){.tv-chart{height:300px}}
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

function stockKChartHTML(name) {
  return `<div class="tv-chart-shell">
    <div class="tv-chart-controls">
      <div class="tv-chart-ranges" role="group" aria-label="K 線週期">
        <button type="button" data-chart-period="day" aria-pressed="true">日 K</button>
        <button type="button" data-chart-period="wk" aria-pressed="false" disabled>週 K</button>
        <button type="button" data-chart-period="mo" aria-pressed="false" disabled>月 K</button>
      </div>
      <div id="stockChartRanges" class="tv-chart-ranges" role="group" aria-label="日 K 區間">
        <button type="button" data-chart-months="3" aria-pressed="true">3 個月</button>
        <button type="button" data-chart-months="6" aria-pressed="false" disabled>6 個月</button>
        <button type="button" data-chart-months="9" aria-pressed="false" disabled>9 個月</button>
        <button type="button" data-chart-months="12" aria-pressed="false" disabled>12 個月</button>
      </div>
    </div>
    <div class="tv-chart-plot">
      <div id="stockTvChartStatus" class="tv-chart-status" role="status">K 線載入中…</div>
      <div id="stockTvChart" class="tv-chart" aria-label="${scEsc(name)} K 線與成交量"></div>
    </div>
    <p id="stockChartHistoryStatus" class="tv-chart-history-status" role="status">正在讀取較長日 K…</p>
    <div class="tv-chart-caption">
      <span id="stockChartPeriodStatus" role="status"></span>
      <a class="tv-attribution" href="https://www.tradingview.com/" target="_blank" rel="noopener noreferrer">圖表技術由 TradingView 提供</a>
      <output id="stockChartEvent"></output>
    </div>
  </div>`;
}

function stockEventText(row) {
  if (!row) return '';
  const [day, , kind, before, reference, base] = row;
  return `${day} ${kind} · 事件前收盤 ${before ?? '—'} · 參考價 ${reference ?? '—'} · 漲跌基準 ${base ?? '—'}`;
}

async function renderStockKChart(root, {s = {}, payload}) {
  const container = root.querySelector('#stockTvChart');
  const status = root.querySelector('#stockTvChartStatus');
  const historyStatus = root.querySelector('#stockChartHistoryStatus');
  const periodStatus = root.querySelector('#stockChartPeriodStatus');
  const eventText = root.querySelector('#stockChartEvent');
  const ranges = root.querySelector('#stockChartRanges');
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
    const candles = chart.addSeries(LightweightCharts.CandlestickSeries, {
      upColor: color('--ui-up'), downColor: color('--ui-down'), borderVisible: false,
      wickUpColor: color('--ui-up'), wickDownColor: color('--ui-down'),
      priceLineVisible: false, lastValueVisible: false,
    });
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
    const markers = LightweightCharts.createSeriesMarkers(candles, []);
    const events = new Map();
    const data = {day:mergeStockChartPoints(s, []), wk:[], mo:[]};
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
    chart.subscribeCrosshairMove(describeEvent);
    chart.subscribeClick(describeEvent);

    function showRange() {
      const daily = period === 'day';
      const visible = daily ? data.day.slice(-STOCK_CHART_SESSIONS[selected]) : data[period];
      ranges.hidden = !daily;
      periods.forEach(b => b.setAttribute('aria-pressed', String(b.dataset.chartPeriod === period)));
      buttons.forEach(b => b.setAttribute('aria-pressed', String(Number(b.dataset.chartMonths) === selected)));
      const missing = adjMissing ? '還原資料缺，週／月 K 為原始價' : '';
      periodStatus.textContent = daily ? ['日 K 原始價', missing].filter(Boolean).join(' · ')
        : `${missing || '還原價'} · 1 年 · 最後一根：本${period === 'wk' ? '週' : '月'}進行中`;
      eventText.textContent = '';
      markers.setMarkers([]);
      candles.setData(visible.map(({time, open, high, low, close}) => ({
        time, open, high, low, close, ...(close === open ? {color: upColor, wickColor: upColor} : {})
      })));
      volumes.setData(visible.map(point => ({
        time: point.time,
        value: Number.isFinite(Number(point.volume)) ? Number(point.volume) : 0,
        color: volumeColor,
      })));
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
    if (data.day.length) showRange();
    _stockChart = chart;
    if ('ResizeObserver' in window) {
      _stockChartResizeObserver = new ResizeObserver(entries => {
        const width = Math.floor(entries[0].contentRect.width);
        if (width > 0) chart.applyOptions({width});
      });
      _stockChartResizeObserver.observe(container);
    }
    const stock = await payload;
    if (!container.isConnected) return;
    const history = stockHistoryPoints(stock?.ohlcv);
    if (history.length) {
      data.day = mergeStockChartPoints(s, history);
      data.wk = stockHistoryPoints(stock.wk);
      data.mo = stockHistoryPoints(stock.mo);
      adjMissing = !!stock.adj_missing;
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
    status.textContent = 'K 線載入失敗，請重新開啟個股詳情。';
    console.error(error);
  }
}
"""
