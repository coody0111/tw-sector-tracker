"""興櫃週／月線：最高、最低取極值，均價用 成交金額合計 ÷ 成交股數合計（量加權），量相加。
期間以第一個實際交易日標記；週是 ISO 週（週一～週日），跟上市櫃 processors/kline_periods.py 同一套分法。"""


def period_bars(rows) -> tuple[list, list]:
    """rows：[(日期, 高, 低, 均價, 量, 金額)]，日期遞增 → (週線, 月線)，每根 [日期, 高, 低, 均價, 量]。"""
    out = {"wk": [], "mo": []}
    last = {"wk": None, "mo": None}
    sums = {"wk": None, "mo": None}
    for day, high, low, avg, volume, amount in rows:
        keys = {"wk": day.isocalendar()[:2], "mo": (day.year, day.month)}
        for kind, key in keys.items():
            bars = out[kind]
            if key != last[kind]:
                bars.append([day.isoformat(), high, low, avg, volume])
                sums[kind] = [amount, volume]
            else:
                bar = bars[-1]
                bar[1] = max(bar[1], high)
                bar[2] = min(bar[2], low)
                sums[kind][0] += amount
                sums[kind][1] += volume
                bar[4] = sums[kind][1]
                bar[3] = round(sums[kind][0] / sums[kind][1], 4) if sums[kind][1] else avg
            last[kind] = key
    return out["wk"], out["mo"]
