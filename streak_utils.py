"""共用的連續天數（streak）計算工具。"""
import pandas as pd


def calc_streak(values) -> int:
    """計算末端連買(正)或連賣(負)天數；正值代表連續買超，負值代表連續賣超。

    `screener/patterns.py` 與 `processors/performance.py` 原本各自維護一份完全等價
    的實作，合併成這支共用函式避免以後改一處漏改另一處。
    """
    values = list(values)
    if not values:
        return 0
    if values[-1] > 0:
        streak = 0
        for v in reversed(values):
            if v > 0:
                streak += 1
            else:
                break
        return streak
    elif values[-1] < 0:
        streak = 0
        for v in reversed(values):
            if v < 0:
                streak += 1
            else:
                break
        return -streak
    return 0


LOT = 1000


def inst_streak(shares) -> int:
    """外資／投信連買(正)、連賣(負)天數。單日買賣超不到 1 張（1,000 股）當作 0，會中斷連續
    （2026-12-30 Cody：研揚 12/10 只買超 15 股也算一天，籌碼排行寫 21 日、個股頁 13 日）。
    籌碼頁排行、首頁側欄、個股籌碼頁都用這支；shares 單位是股，缺值當 0。"""
    return calc_streak([0 if pd.isna(v) or abs(v) < LOT else v for v in shares])


def inst_days(dates, stock_ids, exchange_map: dict) -> dict:
    """{交易所: 該交易所有公布法人資料的日子（舊→新）}。某交易所當天還沒公布，那天就不在它的清單裡，
    不會把整個市場當成沒買賣。查不到交易所的股票（ETF 等）用 None：只算每個交易所都公布了的日子。
    那天要有過半股票（分母＝這批資料裡該交易所出現過的股票）有資料才算公布：只看有沒有任何一檔的話，
    一檔標錯交易所就會讓整個市場歸零（2026-12-30 Cody）。"""
    seen = {}
    for day, sid in zip(dates, stock_ids):
        ex = exchange_map.get(str(sid))
        if isinstance(ex, str) and ex:
            seen.setdefault(ex, {}).setdefault(day, set()).add(str(sid))
    days = {}
    for ex, by_day in seen.items():
        total = len(set().union(*by_day.values()))
        days[ex] = {d for d, sids in by_day.items() if len(sids) * 2 > total}
    common = set.intersection(*days.values()) if days else set()
    return {**{ex: sorted(v) for ex, v in days.items()}, None: sorted(common)}


def on_days(dates, shares, days) -> list:
    """把一檔股票的買賣超排到 days 上，沒有列的日子＝0（那天沒有法人買賣，或停牌），連買會中斷（2026-12-30 Cody）。
    days 之前沒有的日子不補；股票自己有、days 沒有的日子照算。"""
    own = dict(zip(dates, shares))
    if not own:
        return []
    first = min(own)
    return [own.get(d, 0) for d in sorted(set(own) | {d for d in days if d >= first})]
