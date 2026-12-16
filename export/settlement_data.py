"""結算日行事曆產出：data/settlement_calendar.json（Telegram 用）＋docs/settlement.json（頁首 JS 讀）。
規格：docs/superpowers/specs/2026-12-16-settlement-calendar.md。收盤那輪呼叫一次。
任何一個來源抓不到 → 丟例外、兩個檔都不動（上一版的日期仍是未來的官方日期；不用預設值頂替，鐵律 7）。"""
import json
from datetime import date
from pathlib import Path

from processors.settlement_calendar import build_calendar

DATA_PATH = Path("data/settlement_calendar.json")
DOCS_PATH = Path("docs/settlement.json")
# 證交所 OpenAPI 每年 12 月就只回明年：今年剩下的休市日從這份累積檔來（Debugger 12-16 🟡2：2027-12-24、12-31 會不見）
HOLIDAY_CACHE = Path("data/twse_holidays.json")


def _merge_rows(new_rows: list, cache_path: Path) -> list:
    """以 Date 合併舊快取與這次抓到的列（同一天以新的為準）。快取壞掉就只用新的。"""
    try:
        old = json.loads(cache_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        old = []
    merged = {str(r["Date"]).strip(): r for r in old if isinstance(r, dict) and "Date" in r and "Name" in r}
    merged.update({str(r["Date"]).strip(): r for r in new_rows})
    return [merged[k] for k in sorted(merged)]


def _extra_holidays() -> set:
    """今年剩下的休市日：證交所 OpenAPI 已經換成明年，今年的用 config.TAIWAN_HOLIDAYS（含 2026-12-25）。"""
    from config import TAIWAN_HOLIDAYS
    return {date.fromisoformat(d) for d in TAIWAN_HOLIDAYS}


def publish(today: date, fetch_holidays, fetch_msci, data_path: Path = DATA_PATH, docs_path: Path = DOCS_PATH,
            extra_holidays: set | None = None, holiday_cache: Path = HOLIDAY_CACHE) -> bool:
    """回傳有沒有改寫檔案（內容沒變不重寫）。休市日快取只在這輪全部成功後才更新。"""
    rows = _merge_rows(fetch_holidays(), holiday_cache)
    cal = build_calendar(today, rows, fetch_msci(),
                         extra_holidays=_extra_holidays() if extra_holidays is None else extra_holidays)
    holiday_cache.parent.mkdir(parents=True, exist_ok=True)
    holiday_cache.write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
    text = json.dumps(cal, ensure_ascii=False, indent=1)
    if docs_path.exists() and docs_path.read_text(encoding="utf-8") == text and data_path.exists():
        return False
    for p in (data_path, docs_path):
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
    return True


def load(path: Path = DATA_PATH) -> dict | None:
    """Telegram 用；沒有檔或壞掉回 None（呼叫端不加那行、記 log）。"""
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
