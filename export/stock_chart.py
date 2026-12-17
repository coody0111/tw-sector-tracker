"""個股 K 棒（日 K、成交量、MACD）：首頁個股卡跟自選股卡片共用一份（2026-12-17，規格 docs/superpowers/specs/2026-12-17-watchlist-chart-chips.md）。

- `STOCK_CHART_JS`：載入 Lightweight Charts、合併內嵌與 `stocks/<代號>.json` 的日 K、`mountStockChart(s, 讀檔 promise, 元素)`、
  `stockChartShellHtml(名稱, 是否用首頁舊 id)` 產外框。含 `MACD_JS`。
- `STOCK_CHART_CSS`：`.tv-*` 樣式；顏色先用首頁別名（--panel-2…），沒有就用共用頁首的 --ui-*。
一般字串（不是 f-string），插進 f-string 頁面時當值帶入。
"""
from export.macd_js import MACD_JS

STOCK_CHART_CSS = """
.tv-chart-shell{position:relative;margin:14px 0 12px;padding:10px 10px 6px;border:1px solid var(--border,var(--ui-line));border-radius:6px;background:var(--panel-2,var(--ui-surface-2))}
.tv-chart-controls{display:flex;flex-wrap:wrap;align-items:center;gap:4px 8px;margin-bottom:6px}
.tv-chart-ranges{display:flex;flex-wrap:wrap;gap:4px}
.tv-chart-ranges button{min-height:44px;min-width:44px;padding:4px 8px;border:1px solid var(--border-2,var(--ui-border-strong));border-radius:6px;background:var(--panel,var(--ui-surface));color:var(--ink,var(--ui-text));font:inherit;font-size:.78rem;cursor:pointer}
.tv-chart-ranges button[aria-pressed="true"]{border-color:var(--ink-2,var(--ui-muted));font-weight:700}
.tv-chart-ranges button:disabled{color:var(--ink-3,var(--ui-muted));border-style:dashed;cursor:default}
.tv-chart-ranges button:focus-visible{outline:2px solid var(--ink-2,var(--ui-muted));outline-offset:2px}
.tv-chart-history-status{margin:0;color:var(--ink-2,var(--ui-muted));font-size:.78rem}
.tv-chart-plot{position:relative}
.tv-chart{width:100%;height:480px}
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
.tv-chart-status{position:absolute;z-index:2;inset:0;display:grid;place-items:center;background:var(--panel-2,var(--ui-surface-2));color:var(--ink-3,var(--ui-muted));font-family:var(--sans,var(--ui-sans));font-size:.78rem}
.tv-chart-status[hidden]{display:none}
.tv-attribution{display:inline-flex;margin-top:5px;color:var(--ink-3,var(--ui-muted));font-size:.62rem;text-decoration:none}
.tv-attribution:hover{color:var(--ink-2,var(--ui-muted));text-decoration:underline}
@media (max-width:820px){.tv-chart{height:400px}.tv-chart-macd-legend{font-size:.66rem;max-width:calc(100% - 64px)}}
"""

_CHART_JS = r"""
const LIGHTWEIGHT_CHARTS_SRC = 'https://cdn.jsdelivr.net/npm/lightweight-charts@5.2.0/dist/lightweight-charts.standalone.production.js';
let _lightweightChartsPromise = null;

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

// 首頁個股卡的元素（舊 id）；自選股每張卡片用 stockChartEls(卡片) 找自己的
function homeStockChartEls() {
  const byId = id => document.getElementById(id);
  return {
    container: byId('stockTvChart'), status: byId('stockTvChartStatus'),
    historyStatus: byId('stockChartHistoryStatus'), ranges: byId('stockChartRanges'),
    legend: byId('stockMacdLegend'), params: byId('stockMacdParams'),
    keep(chart, observer) { _stockChart = chart; _stockChartResizeObserver = observer; },
    failText: 'K 線載入失敗，請重新開啟個股詳情。',
  };
}

function stockChartEls(root) {
  const q = name => root.querySelector('[data-chart="' + name + '"]');
  return {container: q('plot'), status: q('status'), historyStatus: q('history'), ranges: q('ranges'),
    legend: q('legend'), params: q('params'), keep() {}};
}

// 共用 K 棒外框：首頁（legacyIds）沿用舊 id；自選股不給 id，靠 data-chart 找
function stockChartShellHtml(label, legacyIds) {
  const id = name => legacyIds ? ` id="${name}"` : '';
  return `<div class="tv-chart-shell">
        <div class="tv-chart-controls">
          <div${id('stockChartRanges')} data-chart="ranges" class="tv-chart-ranges" role="group" aria-label="K 線區間">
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
          <p${id('stockChartHistoryStatus')} data-chart="history" class="tv-chart-history-status" role="status">正在讀取較長日 K…</p>
        </div>
        <div class="tv-chart-plot">
          <div${id('stockTvChartStatus')} data-chart="status" class="tv-chart-status" role="status">K 線載入中…</div>
          <div${id('stockTvChart')} data-chart="plot" class="tv-chart" aria-label="${label}日 K、成交量與 MACD"></div>
          <p${id('stockMacdLegend')} data-chart="legend" class="tv-chart-macd-legend" aria-live="off"></p>
        </div>
        <p class="tv-chart-note">MACD：DIF＝快線 EMA−慢線 EMA、MACD＝DIF 的訊號線 EMA、柱＝DIF−MACD；預設 12/26/9，參數存在這台瀏覽器；用原始收盤價算，除權息日會有落差。</p>
        <a class="tv-attribution" href="https://www.tradingview.com/" target="_blank" rel="noopener noreferrer">圖表技術由 TradingView 提供</a>
      </div>`;
}

const MACD_PARAMS_EVENT = 'tw-macd-params';

async function mountStockChart(s, stockData, els = homeStockChartEls()) {
  const {container, status, historyStatus, ranges} = els;
  if (!container || !status || !historyStatus || !ranges) return;
  const buttons = [...ranges.querySelectorAll('button[data-chart-months]')];

  try {
    const LightweightCharts = await ensureLightweightCharts();
    if (!container.isConnected) return;
    const styles = getComputedStyle(document.documentElement);
    // 首頁有 --panel-2 這些別名；其他頁（自選股）沒有，退回共用頁首的 --ui-* 色票
    const FALLBACK = {'--panel-2': '--ui-surface-2', '--ink-2': '--ui-muted', '--border': '--ui-line',
      '--border-2': '--ui-border-strong', '--bg': '--ui-bg'};
    const color = name => styles.getPropertyValue(name).trim()
      || (FALLBACK[name] ? styles.getPropertyValue(FALLBACK[name]).trim() : '');
    const chart = LightweightCharts.createChart(container, {
      width: container.clientWidth,
      height: container.clientHeight,
      layout: {
        background: {type: LightweightCharts.ColorType.Solid, color: color('--panel-2')},
        textColor: color('--ink-2'),
        fontFamily: 'ui-monospace, "IBM Plex Mono", "Cascadia Code", monospace',
        attributionLogo: true,
      },
      grid: {
        vertLines: {color: color('--border')},
        horzLines: {color: color('--border')},
      },
      rightPriceScale: {borderColor: color('--border-2')},
      timeScale: {borderColor: color('--border-2'), timeVisible: false},
      crosshair: {mode: LightweightCharts.CrosshairMode.Normal},
    });
    const candles = chart.addSeries(LightweightCharts.CandlestickSeries, {
      upColor: color('--ui-up'), downColor: color('--ui-down'), borderVisible: false,
      wickUpColor: color('--ui-up'), wickDownColor: color('--ui-down'),
      priceLineVisible: false, lastValueVisible: false,
    });
    candles.priceScale().applyOptions({scaleMargins: {top: 0.08, bottom: 0.28}});
    const priceGuide = candles.createPriceLine({
      price: 0, color: color('--ink-2'), axisLabelTextColor: color('--bg'),
      lineVisible: false, axisLabelVisible: false,
    });

    const volumes = chart.addSeries(LightweightCharts.HistogramSeries, {
      priceFormat: {type: 'volume'}, priceScaleId: '',
    });
    volumes.priceScale().applyOptions({scaleMargins: {top: 0.78, bottom: 0}});
    const volumeColor = color('--ink-2');
    const upColor = color('--ui-up');
    // MACD 子圖（pane 1）：只畫線跟數字，不標交叉（spec 2026-12-16-macd.md）
    const lineOpts = {lineWidth: 1, priceLineVisible: false, lastValueVisible: false, crosshairMarkerVisible: false};
    const oscSeries = chart.addSeries(LightweightCharts.HistogramSeries, {
      priceLineVisible: false, lastValueVisible: false, priceFormat: {type: 'price', precision: 2, minMove: 0.01},
    }, 1);
    const difSeries = chart.addSeries(LightweightCharts.LineSeries, {...lineOpts, color: MACD_COLORS.dif}, 1);
    const sigSeries = chart.addSeries(LightweightCharts.LineSeries, {...lineOpts, color: MACD_COLORS.signal}, 1);
    const macdPane = chart.panes()[1];
    if (macdPane) macdPane.setHeight(window.matchMedia('(max-width:820px)').matches ? 90 : 110);
    const macdLegend = els.legend;
    const fmtMacd = v => (v >= 0 ? ' ' : '') + v.toFixed(2);
    // 只有內嵌的短資料時暖機不夠、數字不準（12-16 Debugger：60 根算出 1.91，正確 2.19）→ 長期資料到了才畫
    let macdReady = false;
    let macdParams = loadMacdParams();
    const macdName = () => `MACD(${macdParams.fast},${macdParams.slow},${macdParams.signal})`;
    // 手機：參數已寫在「MACD 參數」按鈕上，數字列省掉前綴、維持一行，少蓋子圖（12-17 Debugger 🟡2）；
    // 名稱跟數字之間用不換行空白，真的要換行也不會把「DIF」和數字拆開（🟡1）
    const compactLegend = window.matchMedia('(max-width:820px)').matches;
    const pair = (name, v) => `${name} ${fmtMacd(v).trim()}`;
    const macdText = row => {
      const head = compactLegend ? '' : `${macdName()}  `;
      if (!macdReady) return `${head}MACD 需要長期資料`;
      if (!row) return `${head}資料不足`;
      return head + [pair('DIF', row.dif), pair('MACD', row.macd), pair('OSC', row.osc)].join(compactLegend ? ' ' : '  ');
    };
    let lastMacd = null;
    function placeMacdLegend() {
      const pricePane = chart.panes()[0];
      if (macdLegend && pricePane) macdLegend.style.top = (pricePane.getHeight() + 4) + 'px';
    }
    chart.subscribeCrosshairMove(param => {
      if (!macdLegend) return;
      const dif = param.seriesData?.get(difSeries), sig = param.seriesData?.get(sigSeries);
      const hovered = (dif && Number.isFinite(dif.value) && sig && Number.isFinite(sig.value))
        ? {dif: dif.value, macd: sig.value, osc: dif.value - sig.value} : null;
      macdLegend.textContent = macdText(param.time === undefined ? lastMacd : hovered);
    });
    let points = mergeStockChartPoints(s, []);
    let selected = 3;
    let userSelected = false;
    function showRange(months) {
      selected = months;
      const visible = points.slice(-STOCK_CHART_SESSIONS[months]);
      candles.setData(visible.map(({time, open, high, low, close}) => ({
        time, open, high, low, close, ...(close === open ? {color: upColor, wickColor: upColor} : {})
      })));
      volumes.setData(visible.map(point => ({
        time: point.time,
        value: Number.isFinite(Number(point.volume)) ? Number(point.volume) : 0,
        color: volumeColor,
      })));
      // MACD 用全部歷史算、再切顯示區間（前面的資料拿來暖機）；算不出來的暖機段留空不畫
      // 柱子顏色要看前一根，所以用全部歷史算好顏色再切（區間第一根也看得到前一根）
      const macdAll = macdReady
        ? computeMacd(points.map(point => point.close), macdParams.fast, macdParams.slow, macdParams.signal) : [];
      const barColors = macdAll.map((row, i) => row ? macdBarColor(row.osc, macdAll[i - 1]?.osc) : null);
      const keep = rows => rows.slice(-visible.length || points.length);
      const macdRows = keep(macdAll), macdBarColors = keep(barColors);
      const macdVisible = visible.map((point, i) => ({time: point.time, row: macdRows[i] || null, color: macdBarColors[i]}));
      oscSeries.setData(macdVisible.map(({time, row, color: barColor}) => row
        ? {time, value: row.osc, color: barColor} : {time}));
      difSeries.setData(macdVisible.map(({time, row}) => row ? {time, value: row.dif} : {time}));
      sigSeries.setData(macdVisible.map(({time, row}) => row ? {time, value: row.macd} : {time}));
      lastMacd = macdVisible.length ? macdVisible[macdVisible.length - 1].row : null;
      if (macdLegend) macdLegend.textContent = macdText(lastMacd);
      requestAnimationFrame(placeMacdLegend);
      const last = visible[visible.length - 1];
      priceGuide.applyOptions({price: last?.close ?? 0, lineVisible: !!last, axisLabelVisible: !!last});
      if (visible.length) chart.timeScale().fitContent();
      status.hidden = visible.length > 0;
      buttons.forEach(button => button.setAttribute('aria-pressed', String(Number(button.dataset.chartMonths) === months)));
    }
    buttons.forEach(button => {
      button.disabled = Number(button.dataset.chartMonths) > 3;
      button.addEventListener('click', () => {
        if (button.disabled) return;
        userSelected = true;
        showRange(Number(button.dataset.chartMonths));
      });
    });
    // MACD 參數面板：不合法就不套用、說明原因；合法就存起來並重畫
    const paramsBox = els.params;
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
        showRange(selected);
      };
      // 同一頁好幾張圖（自選股）：改一張，其他張一起換（2026-12-18 Debugger 🟡1）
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
    showRange(3);
    let observer = null;
    if ('ResizeObserver' in window) {
      observer = new ResizeObserver(entries => {
        const width = Math.floor(entries[0].contentRect.width);
        if (width > 0) chart.applyOptions({width});
        requestAnimationFrame(placeMacdLegend);
      });
      observer.observe(container);
    }
    els.keep(chart, observer);
    const payload = await stockData;
    if (!container.isConnected) return;
    const history = stockHistoryPoints(payload?.ohlcv);
    if (history.length) {
      points = mergeStockChartPoints(s, history);
      macdReady = true;
      buttons.forEach(button => { button.disabled = false; });
      historyStatus.textContent = '';
      showRange(userSelected ? selected : 9);
    } else {
      historyStatus.textContent = '長期資料尚未產生';
    }
    if (!points.length) status.textContent = '走勢資料不足';
  } catch (error) {
    if (!container.isConnected) return;
    status.hidden = false;
    status.setAttribute('role', 'alert');
    status.textContent = els.failText || 'K 線載入失敗，請重新整理頁面。';
    console.error(error);
  }
}

"""

_LOADER_VAR = "let _lightweightChartsPromise = null;" + chr(10)
# MACD 函式放在載入器變數後面（跟搬家前的首頁順序一樣）
STOCK_CHART_JS = _CHART_JS.replace(_LOADER_VAR, _LOADER_VAR + MACD_JS, 1)
assert MACD_JS in STOCK_CHART_JS
