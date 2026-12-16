"""期貨／選擇權結算日、MSCI 調整日行事曆（純函式）。

規格：docs/superpowers/specs/2026-12-16-settlement-calendar.md。規則原文（期交所 TXO／TX 契約規格）：
- 月契約：交割月份第 3 個星期三；週三選：其餘星期三（「每月第一個星期三除外」的掛牌規則 → 第三個星期三只有月契約）；
  週五選：每個星期五。遇假日「以其最近之次一營業日為最後交易日」。到期契約當天 13:30 收盤、沒有盤後交易。
- 美股月選擇權：第三個星期五；NYSE 那天休市（耶穌受難日、六月節觀察日）提前到星期四。
- MSCI：生效日前一個台股交易日收盤調整。
"""
import csv
import io
import re
from datetime import date, timedelta

_WEEKDAYS = "一二三四五六日"
_OPEN_DAY_WORDS = ("開始交易", "最後交易")      # 證交所清單裡有開盤的日子
TW_LABELS = {"tw_month": "台指月結", "txo_wed": "週三選", "txo_fri": "週五選"}
LABELS = {**TW_LABELS, "us_opex": "美股月選", "msci": "MSCI 尾盤"}


def _roc(s: str) -> date:
    s = s.strip()
    return date(int(s[:-4]) + 1911, int(s[-4:-2]), int(s[-2:]))


def parse_twse_holidays(rows: list) -> set:
    """證交所 OpenAPI 開休市日 → 休市日集合（名稱含「開始交易／最後交易」的是有開盤的日子，排除）。"""
    return {_roc(r["Date"]) for r in rows if not any(w in r.get("Name", "") for w in _OPEN_DAY_WORDS)}


def horizon_end(rows: list) -> date:
    """證交所休市資料涵蓋到哪一年年底；超過就不推（不知道那年的假日）。"""
    return date(max(_roc(r["Date"]).year for r in rows), 12, 31)


def is_business_day(d: date, holidays: set) -> bool:
    return d.weekday() < 5 and d not in holidays


def next_business_day(d: date, holidays: set) -> date:
    """d 本身是營業日就回 d，否則往後找。"""
    while not is_business_day(d, holidays):
        d += timedelta(days=1)
    return d


def prev_business_day(d: date, holidays: set) -> date:
    """d 之前（不含 d）最近的營業日。"""
    d -= timedelta(days=1)
    while not is_business_day(d, holidays):
        d -= timedelta(days=1)
    return d


def _nth_weekday(year: int, month: int, weekday: int, n: int) -> date:
    first = date(year, month, 1)
    return first + timedelta(days=(weekday - first.weekday()) % 7 + 7 * (n - 1))


def _months(start: date, end: date):
    y, m = start.year, start.month
    while (y, m) <= (end.year, end.month):
        yield y, m
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)


def _event(d: date, kind: str, holidays: set, **extra) -> dict:
    return {"date": d.isoformat(), "kind": kind, "label": LABELS[kind],
            "prev_business_day": prev_business_day(d, holidays).isoformat(), **extra}


def tw_events(start: date, end: date, holidays: set) -> list:
    """台指月結、週三選、週五選（已依假日順延），只留 start～end。"""
    out = []
    for y, m in _months(start - timedelta(days=7), end):
        third_wed = _nth_weekday(y, m, 2, 3)
        out.append((third_wed, "tw_month"))
        d = _nth_weekday(y, m, 2, 1)
        while d.month == m:
            if d != third_wed:
                out.append((d, "txo_wed"))
            d += timedelta(days=7)
        d = _nth_weekday(y, m, 4, 1)
        while d.month == m:
            out.append((d, "txo_fri"))
            d += timedelta(days=7)
    # 週契約順延後落在月結日：期交所不掛（2026 春節 202602F2／F3 都沒掛，Debugger 12-16 用 optIndxFSP 核對）
    month_days = {next_business_day(n, holidays) for n, k in out if k == "tw_month"}
    events, seen = [], set()
    for nominal, kind in out:
        actual = next_business_day(nominal, holidays)
        if kind != "tw_month" and actual in month_days:
            continue
        if start <= actual <= end and (actual, kind) not in seen:   # 長假兩個週契約順延到同一天：只列一次（沒有先例，待 2027-01-22 核對）
            seen.add((actual, kind))
            events.append(_event(actual, kind, holidays))
    return events


def _easter(y: int) -> date:
    """格里曆復活節（Anonymous Gregorian algorithm）。"""
    a, b, c = y % 19, y // 100, y % 100
    d, e = b // 4, b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = c // 4, c % 4
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l) // 451
    month = (h + l - 7 * m + 114) // 31
    day = (h + l - 7 * m + 114) % 31 + 1
    return date(y, month, day)


def _nyse_closed_fridays(y: int) -> set:
    """只算會落在第三個星期五（15～21 日）的 NYSE 休市：耶穌受難日、六月節（遇六提前到五）。"""
    juneteenth = date(y, 6, 19)
    if juneteenth.weekday() == 5:
        juneteenth -= timedelta(days=1)
    return {_easter(y) - timedelta(days=2), juneteenth}


def us_opex_events(start: date, end: date, holidays: set | None = None) -> list:
    """美股月選擇權到期日（美東日期）；prev_business_day 用台股交易日（判斷台灣「明天」用）。"""
    holidays = holidays or set()
    events = []
    for y, m in _months(start, end):
        d = _nth_weekday(y, m, 4, 3)
        if d in _nyse_closed_fridays(y):
            d -= timedelta(days=1)
        if start <= d <= end:
            events.append(_event(d, "us_opex", holidays))
    return events


_MSCI_ROW = re.compile(r"\|\s*(\d{2})-(\d{2})-(\d{4})\s*\|\s*(\d{2})-(\d{2})-(\d{4})")


def msci_events(csv_text: str, holidays: set, start: date, end: date) -> list:
    """MSCI ir_dates.csv → 生效日前一個台股交易日（尾盤調整）。一列都解析不到就丟 ValueError。"""
    rows = []
    for rec in csv.reader(io.StringIO(csv_text)):
        mt = _MSCI_ROW.search("|".join(rec))
        if mt:
            mo1, d1, y1, mo2, d2, y2 = (int(x) for x in mt.groups())
            rows.append((date(y1, mo1, d1), date(y2, mo2, d2)))
    if not rows:
        raise ValueError("MSCI ir_dates.csv 解析不到任何日期")
    events = []
    for announce, effective in rows:
        tw_day = prev_business_day(effective, holidays)
        if start <= tw_day <= end:
            events.append(_event(tw_day, "msci", holidays, effective=effective.isoformat(), announce=announce.isoformat()))
    return events


def build_calendar(today: date, twse_rows: list, msci_csv: str, extra_holidays: set | None = None) -> dict:
    holidays = parse_twse_holidays(twse_rows) | set(extra_holidays or ())
    end = horizon_end(twse_rows)
    events = (tw_events(today, end, holidays) + us_opex_events(today, end, holidays)
              + msci_events(msci_csv, holidays, today, end))
    order = list(LABELS)
    events.sort(key=lambda e: (e["date"], order.index(e["kind"])))
    return {"generated": today.isoformat(), "horizon_end": end.isoformat(), "events": events}


def _md(iso: str) -> str:
    d = date.fromisoformat(iso)
    return f"{d.month}/{d.day}（{_WEEKDAYS[d.weekday()]}）"


def _describe(e: dict) -> str:
    if e["kind"] in TW_LABELS:
        return f"{e['label']} 13:30"
    if e["kind"] == "us_opex":
        return "美股月選擇權到期（美東，台灣隔天清晨）"
    return f"MSCI 調整尾盤（{date.fromisoformat(e['effective']).month}/{date.fromisoformat(e['effective']).day} 生效）"


def today_line(cal: dict, today: date) -> str | None:
    """晨報用：今天的台股結算／MSCI 尾盤。"""
    evs = [e for e in cal["events"] if e["date"] == today.isoformat() and e["kind"] != "us_opex"]
    if not evs:
        return None
    text = "、".join(_describe(e) for e in evs)
    tail = "，到期那組今天沒有夜盤" if any(e["kind"] in TW_LABELS for e in evs) else ""
    return f"今天結算：{text}{tail}"


def tomorrow_line(cal: dict, today: date) -> str | None:
    """收盤摘要用：下一個台股交易日（今天＝prev_business_day）的結算，含美股月選。"""
    evs = [e for e in cal["events"] if e["prev_business_day"] == today.isoformat()]
    if not evs:
        return None
    by_day = {}
    for e in evs:
        by_day.setdefault(e["date"], []).append(_describe(e))
    parts = [f"{_md(d)}：{'、'.join(v)}" for d, v in sorted(by_day.items())]
    return "結算提醒｜下個交易日 " + "；".join(parts)
