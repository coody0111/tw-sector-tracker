"""瀏覽器端 MACD（跟 processors/indicators.py 同一套算法；tests/test_macd.py 對答案）。

規格：docs/superpowers/specs/2026-12-16-macd.md。只畫線跟數字，不標交叉、不當訊號。
插進頁面時是一般字串（不是 f-string），大括號不用跳脫。
"""

MACD_PARAMS = (12, 26, 9)

MACD_JS = r"""
function macdEma(values, n) {
  const out = new Array(values.length).fill(null);
  const start = values.findIndex(v => v !== null);
  if (start < 0 || values.length - start < n) return out;
  const seed = start + n - 1;
  let prev = 0;
  for (let i = start; i <= seed; i++) prev += values[i];
  prev /= n;
  out[seed] = prev;
  const alpha = 2 / (n + 1);
  for (let i = seed + 1; i < values.length; i++) {
    prev = alpha * values[i] + (1 - alpha) * prev;
    out[i] = prev;
  }
  return out;
}

// 參數（2026-12-17 Cody：要能自己調）：整數 2～100、快線 < 慢線；不合法回 null（不套用）
const MACD_DEFAULT = Object.freeze({fast: 12, slow: 26, signal: 9});
const MACD_STORAGE_KEY = 'tw.macdParams';
function parseMacdParams(raw) {
  if (!raw || typeof raw !== 'object') return null;
  const p = {fast: Number(raw.fast), slow: Number(raw.slow), signal: Number(raw.signal)};
  const ok = Object.values(p).every(v => Number.isInteger(v) && v >= 2 && v <= 100);
  return ok && p.fast < p.slow ? p : null;
}
// 存在這台瀏覽器；讀不到、壞掉或不合法就用預設
function loadMacdParams() {
  try { return parseMacdParams(JSON.parse(localStorage.getItem(MACD_STORAGE_KEY))) || {...MACD_DEFAULT}; }
  catch (error) { return {...MACD_DEFAULT}; }
}
function saveMacdParams(params) {
  try { localStorage.setItem(MACD_STORAGE_KEY, JSON.stringify(params)); } catch (error) { /* 無痕模式存不了就只套用這次 */ }
}

// 顏色照 TradingView MACD 預設（2026-12-17 Cody：「1 跟 2 都照 TradingView 改」）：
// DIF 藍、訊號線橘；柱子四色＝正且變大／正且變小／負且往上（縮小）／負且往下（擴大）
// 柱子改紅正綠負，跟 K 線紅漲綠跌一致（2026-12-17 Cody：「一致 就跟台股一樣」）
const MACD_COLORS = Object.freeze({
  dif: '#2962FF', signal: '#FF6D00',
  growAbove: '#FF5A5F', fallAbove: '#FFCDD2', growBelow: '#BBF7D0', fallBelow: '#22C55E',
});
// TradingView 的判斷：比前一根大叫 grow；第一根沒有前一根，算 fall
function macdBarColor(osc, prevOsc) {
  const rising = Number.isFinite(prevOsc) && prevOsc < osc;
  if (osc >= 0) return rising ? MACD_COLORS.growAbove : MACD_COLORS.fallAbove;
  return rising ? MACD_COLORS.growBelow : MACD_COLORS.fallBelow;
}

// 每根回 {dif, macd, osc}；訊號線算不出來的暖機段回 null（不畫不準的值）。OSC = DIF − MACD（不乘 2）。
function computeMacd(closes, fast = 12, slow = 26, signal = 9) {
  const ef = macdEma(closes, fast), es = macdEma(closes, slow);
  const dif = ef.map((a, i) => (a === null || es[i] === null) ? null : a - es[i]);
  const sig = macdEma(dif, signal);
  return dif.map((d, i) => sig[i] === null ? null : {dif: d, macd: sig[i], osc: d - sig[i]});
}
"""
