"""從單檔原始日 K 產出週、月 K。輸入按交易日遞增，日期為 date。"""


def period_bars(rows, multipliers) -> tuple[list, list]:
    """每日 OHLC 先按當日乘數還原，量不調整。以期間第一個實際交易日標記。"""
    weeks, months = [], []
    last_week = last_month = None
    for (day, op, hi, lo, close, vol), factor in zip(rows, multipliers, strict=True):
        week = day.isocalendar()[:2]  # ISO 年與週，週一至週日，跨年也不拆週
        month = (day.year, day.month)
        op, hi, lo, close = op * factor, hi * factor, lo * factor, close * factor
        for bars, new_period in ((weeks, week != last_week), (months, month != last_month)):
            if new_period:
                bars.append([day.isoformat(), op, hi, lo, close, vol])
            else:
                bar = bars[-1]
                bar[2] = max(bar[2], hi)
                bar[3] = min(bar[3], lo)
                bar[4] = close
                if vol is not None:
                    bar[5] = (bar[5] or 0) + vol
        last_week, last_month = week, month
    return weeks, months
