"""加權季線濾網（規格 §9，2026-12-08 Cody「go」）：訊號日加權收盤沒站上 60 日均線 → 不推薦、不記成績單。

回測（scratchpad review/regime.py，突破策略 2025-01～2026-12 已出場 2,131 筆）：季線下 112 筆
2025 −0.91R／2026 −1.44R，季線上 +1.25R／+1.14R；均線改 40／90／120 都一樣，不是挑出來的單點。
擋不掉 2026-06～10 季線上的虧損月；季線下樣本只來自約 3 段行情。
"""
from datetime import date

import pandas as pd

REGIME_MA = 60


def below_ma_dates(rows: list, n: int = REGIME_MA) -> set:
    """rows：由舊到新的 {"date", "close"}。回傳收盤 ≤ 含當天的 n 日均線的日子（ISO 字串）；不足 n 筆的日子不判斷。"""
    out = set()
    closes = [float(r["close"]) for r in rows]
    for i in range(n - 1, len(rows)):
        if closes[i] <= sum(closes[i - n + 1:i + 1]) / n:
            d = rows[i]["date"]
            out.add(d.isoformat() if isinstance(d, date) else str(d)[:10])
    return out


def drop_paused(signals: pd.DataFrame, paused: set) -> pd.DataFrame:
    """拿掉訊號日在 paused（ISO）裡的訊號。"""
    keep = ~signals["date"].map(lambda d: pd.Timestamp(d).date().isoformat() in paused).astype(bool)
    return signals[keep]
