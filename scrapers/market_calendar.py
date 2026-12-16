"""結算日行事曆的外部資料：證交所未來休市日（OpenAPI）、MSCI 季度調整日期（官方 CSV）。
規格：docs/superpowers/specs/2026-12-16-settlement-calendar.md。抓不到就丟例外，呼叫端這輪不更新（鐵律 7）。"""
import requests

TWSE_HOLIDAYS_URL = "https://openapi.twse.com.tw/v1/holidaySchedule/holidaySchedule"
MSCI_DATES_URL = "https://app2.msci.com/eqb/pressreleases/archive/ir_dates.csv"
_TWSE_HEADERS = {"User-Agent": "Mozilla/5.0", "Accept": "application/json"}   # 跟 scrapers/taifex.py 一樣
_MSCI_HEADERS = {"User-Agent": "tw-sector-tracker", "Accept": "text/csv"}


def fetch_twse_holidays(timeout: int = 30) -> list:
    """回 OpenAPI 原樣列（Date 是民國 yyyMMdd、Name）；空清單或格式不對丟 ValueError。"""
    resp = requests.get(TWSE_HOLIDAYS_URL, headers=_TWSE_HEADERS, timeout=timeout)
    resp.raise_for_status()
    rows = resp.json()
    check_twse_holidays(rows)
    return rows


MIN_HOLIDAY_ROWS = 10   # 一整年的開休市日正常 25～30 列


def check_twse_holidays(rows) -> None:
    """殘缺資料不收（Debugger 12-16 🟡3：餵一列空名稱也會整年沒有休市日）：至少 10 列、每列有日期與名稱、要有春節。"""
    if (not isinstance(rows, list) or len(rows) < MIN_HOLIDAY_ROWS
            or not all(isinstance(r, dict) and str(r.get("Date", "")).strip().isdigit() and str(r.get("Name", "")).strip() for r in rows)
            or not any("春節" in r["Name"] for r in rows)):
        raise ValueError("證交所開休市日資料殘缺（少於 10 列、缺日期／名稱、或沒有春節）")


def fetch_msci_review_dates(timeout: int = 30) -> str:
    resp = requests.get(MSCI_DATES_URL, headers=_MSCI_HEADERS, timeout=timeout)
    resp.raise_for_status()
    resp.encoding = resp.encoding or "utf-8"
    return resp.text
