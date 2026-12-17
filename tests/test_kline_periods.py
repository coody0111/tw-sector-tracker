"""以交易日為準，價格先逐日還原，量仍用原始張數。"""
from datetime import date


def test_kline_across_month_holidays_and_unfinished_week():
    from processors.kline_periods import period_bars

    # 8/31 週一，9/2 休市，9/3 起還原因子為 1。次週只有 9/8 週二。
    rows = [
        [date(2026, 8, 31), 100, 106, 92, 104, 10],
        [date(2026, 9, 1), 104, 108, 100, 100, 20],
        [date(2026, 9, 3), 50, 51, 48, 49, 50],
        [date(2026, 9, 4), 49, 55, 47, 52, 30],
        [date(2026, 9, 8), 54, 56, 53, 55, 0],
    ]
    weeks, months = period_bars(rows, [0.5, 0.5, 1, 1, 1])
    assert weeks == [["2026-08-31", 50, 55, 46, 52, 110], ["2026-09-08", 54, 56, 53, 55, 0]]
    assert months == [["2026-08-31", 50, 53, 46, 52, 10], ["2026-09-01", 52, 56, 47, 55, 100]]
    assert rows[0][1:] == [100, 106, 92, 104, 10]
    assert period_bars([], []) == ([], [])
