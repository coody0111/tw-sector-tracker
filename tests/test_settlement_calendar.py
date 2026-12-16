"""結算日行事曆（spec：docs/superpowers/specs/2026-12-16-settlement-calendar.md）。"""
from datetime import date

from processors import settlement_calendar as sc

# 2027 證交所開休市日（OpenAPI 原樣欄位，12-16 抓的節錄）
TWSE_ROWS = [
    {"Date": "1160101", "Name": "中華民國開國紀念日"},
    {"Date": "1160104", "Name": "國曆新年開始交易日"},
    {"Date": "1160201", "Name": "農曆春節前最後交易日"},
    {"Date": "1160202", "Name": "市場無交易，僅辦理結算交割作業。"},
    {"Date": "1160203", "Name": "市場無交易，僅辦理結算交割作業。"},
    *[{"Date": f"11602{d:02d}", "Name": "農曆除夕及春節"} for d in range(4, 11)],
    {"Date": "1160211", "Name": "農曆春節後開始交易日"},
    {"Date": "1160228", "Name": "和平紀念日"},
    {"Date": "1160301", "Name": "和平紀念日"},
    {"Date": "1160609", "Name": "端午節"},
    {"Date": "1160915", "Name": "中秋節"},
    {"Date": "1161231", "Name": "117年中華民國開國紀念日"},
]
MSCI_CSV = '''MSCI Announces the Next Eight Index Review Dates,,,,
#BOD,,,,
Quarter|Event|Announcement Date|Effective Date,,,,
"Feb, 2027|""Index Review""|02-09-2027|03-01-2027",,,,
"May, 2027|""Index Review""|05-10-2027|05-28-2027",,,,
'''
HOL = sc.parse_twse_holidays(TWSE_ROWS) | {date(2026, 12, 25)}


def _on(events, d, kind):
    return any(e["date"] == d.isoformat() and e["kind"] == kind for e in events)


def test_parse_twse_holidays_keeps_closures_only():
    assert date(2027, 2, 2) in HOL and date(2027, 2, 10) in HOL and date(2027, 9, 15) in HOL
    assert date(2027, 1, 4) not in HOL and date(2027, 2, 1) not in HOL and date(2027, 2, 11) not in HOL


def test_horizon_end_is_last_year_covered():
    assert sc.horizon_end(TWSE_ROWS) == date(2027, 12, 31)


def test_monthly_third_wednesday_and_no_weekly_that_day():
    ev = sc.tw_events(date(2026, 12, 14), date(2026, 12, 31), HOL)
    assert _on(ev, date(2026, 12, 16), "tw_month")
    assert not _on(ev, date(2026, 12, 16), "txo_wed")
    assert _on(ev, date(2026, 12, 23), "txo_wed") and _on(ev, date(2026, 12, 18), "txo_fri")


def test_holiday_moves_to_next_business_day():
    ev = sc.tw_events(date(2026, 12, 14), date(2027, 12, 31), HOL)
    assert _on(ev, date(2026, 12, 28), "txo_fri") and not _on(ev, date(2026, 12, 25), "txo_fri")
    # 2/3 市場無交易、2/4～2/10 春節：週三選、週五選都到 2/11
    assert _on(ev, date(2027, 2, 11), "txo_wed") and _on(ev, date(2027, 2, 11), "txo_fri")
    # 2/3、2/10 兩個週三選都順延到 2/11：同一天同一類只列一次
    assert sum(1 for e in ev if e["date"] == "2027-02-11" and e["kind"] == "txo_wed") == 1
    assert _on(ev, date(2027, 9, 16), "tw_month") and not _on(ev, date(2027, 9, 15), "tw_month")


def test_prev_business_day_skips_holidays_and_weekends():
    ev = sc.tw_events(date(2026, 12, 14), date(2027, 3, 31), HOL)
    e = next(x for x in ev if x["date"] == "2027-02-11" and x["kind"] == "txo_wed")
    assert e["prev_business_day"] == "2027-02-01"


def test_us_opex_moves_to_thursday_on_nyse_holiday():
    ev = sc.us_opex_events(date(2027, 1, 1), date(2027, 12, 31))
    assert _on(ev, date(2027, 6, 17), "us_opex")       # 6/19（六）六月節 → 6/18（五）休
    assert _on(ev, date(2027, 1, 15), "us_opex")
    ev26 = sc.us_opex_events(date(2026, 4, 1), date(2026, 4, 30))
    assert _on(ev26, date(2026, 4, 17), "us_opex")      # 2026 耶穌受難日 4/3，不影響
    ev24 = sc.us_opex_events(date(2025, 4, 1), date(2025, 4, 30))
    assert _on(ev24, date(2025, 4, 17), "us_opex")      # 2025 耶穌受難日 4/18＝第三個週五 → 4/17


def test_msci_uses_tw_day_before_effective():
    ev = sc.msci_events(MSCI_CSV, HOL, date(2026, 12, 16), date(2027, 12, 31))
    assert _on(ev, date(2027, 2, 26), "msci") and _on(ev, date(2027, 5, 27), "msci")
    e = next(x for x in ev if x["date"] == "2027-02-26")
    assert e["effective"] == "2027-03-01"


def test_msci_unparseable_raises():
    import pytest
    with pytest.raises(ValueError):
        sc.msci_events("garbage", HOL, date(2026, 12, 16), date(2027, 12, 31))


def test_build_calendar_sorted_and_bounded():
    cal = sc.build_calendar(date(2026, 12, 16), TWSE_ROWS, MSCI_CSV, extra_holidays={date(2026, 12, 25)})
    ds = [e["date"] for e in cal["events"]]
    assert ds == sorted(ds) and ds[0] == "2026-12-16" and ds[-1] <= "2027-12-31"
    assert cal["horizon_end"] == "2027-12-31" and cal["generated"] == "2026-12-16"
    assert {e["kind"] for e in cal["events"]} == {"tw_month", "txo_wed", "txo_fri", "us_opex", "msci"}


def test_reminder_lines():
    cal = sc.build_calendar(date(2026, 12, 16), TWSE_ROWS, MSCI_CSV, extra_holidays={date(2026, 12, 25)})
    assert "台指月結" in sc.today_line(cal, date(2026, 12, 16))
    assert "沒有夜盤" in sc.today_line(cal, date(2026, 12, 16))
    nxt = sc.tomorrow_line(cal, date(2026, 12, 17))       # 12/18（五）週五選＋美股月選
    assert "週五選" in nxt and "美股月選" in nxt
    assert sc.today_line(cal, date(2026, 12, 19)) is None
    # 週四晚上提醒週一（12/25 休市，12/24 → 12/28）
    assert "12/28" in sc.tomorrow_line(cal, date(2026, 12, 24))


def test_weekly_that_lands_on_monthly_day_is_not_listed():
    """2026 春節 2/12～2/22 休市：202602F2（2/13）、F3（2/20）順延會撞月結 2/23，期交所沒掛（optIndxFSP 實際）。"""
    hol = {date(2026, 2, d) for d in range(12, 23)} | {date(2026, 2, 27)}   # 2/28（六）和平紀念日 → 2/27 補假
    ev = sc.tw_events(date(2026, 2, 1), date(2026, 3, 6), hol)
    on_223 = [e["kind"] for e in ev if e["date"] == "2026-02-23"]
    assert on_223 == ["tw_month"]
    assert _on(ev, date(2026, 2, 11), "txo_wed") and _on(ev, date(2026, 2, 25), "txo_wed")
    assert _on(ev, date(2026, 3, 2), "txo_fri")        # 202602F4（2/27 休市）順延 3/2，有掛
