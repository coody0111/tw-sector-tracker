"""技術指標（純函式）。MACD 規格：docs/superpowers/specs/2026-12-16-macd.md。

瀏覽器那份在 export/macd_js.py（MACD_JS），兩份算法一樣，tests/test_macd.py 逐根對答案。
"""
from __future__ import annotations

FAST, SLOW, SIGNAL = 12, 26, 9


def ema(values: list[float | None], n: int) -> list[float | None]:
    """EMA，α = 2/(n+1)；第一個值用前 n 個有效值的簡單平均。前面不夠 n 個的是 None。
    values 開頭可以是 None（例如 DIF 的暖機段），從第一個非 None 開始數。"""
    out: list[float | None] = [None] * len(values)
    start = next((i for i, v in enumerate(values) if v is not None), None)
    if start is None or len(values) - start < n:
        return out
    seed = start + n - 1
    window = values[start:seed + 1]
    if any(v is None for v in window):
        raise ValueError("EMA 輸入中間不能有缺值")
    prev = sum(window) / n
    out[seed] = prev
    alpha = 2 / (n + 1)
    for i in range(seed + 1, len(values)):
        v = values[i]
        if v is None:
            raise ValueError("EMA 輸入中間不能有缺值")
        prev = alpha * v + (1 - alpha) * prev
        out[i] = prev
    return out


def macd(closes: list[float], fast: int = FAST, slow: int = SLOW, signal: int = SIGNAL) -> list[dict | None]:
    """每根回 {dif, macd, osc}；訊號線還算不出來的前 slow+signal-2 根回 None（不畫不準的值）。
    OSC = DIF − MACD（台灣券商口徑，不乘 2）。"""
    ef, es = ema(closes, fast), ema(closes, slow)
    dif = [None if a is None or b is None else a - b for a, b in zip(ef, es)]
    sig = ema(dif, signal)
    return [None if s is None else {"dif": d, "macd": s, "osc": d - s} for d, s in zip(dif, sig)]
