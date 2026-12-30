"""共用的連續天數（streak）計算工具。"""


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
    return calc_streak([v if v is not None and abs(v) >= LOT else 0 for v in shares])   # NaN >= LOT 是 False
