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

// 每根回 {dif, macd, osc}；訊號線算不出來的暖機段回 null（不畫不準的值）。OSC = DIF − MACD（不乘 2）。
function computeMacd(closes, fast = 12, slow = 26, signal = 9) {
  const ef = macdEma(closes, fast), es = macdEma(closes, slow);
  const dif = ef.map((a, i) => (a === null || es[i] === null) ? null : a - es[i]);
  const sig = macdEma(dif, signal);
  return dif.map((d, i) => sig[i] === null ? null : {dif: d, macd: sig[i], osc: d - sig[i]});
}
"""
