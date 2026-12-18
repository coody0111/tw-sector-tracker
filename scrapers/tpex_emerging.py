"""興櫃行情（櫃買中心官方）。spec docs/superpowers/specs/2026-12-18-emerging-stocks.md §2。

興櫃沒有開盤、收盤價：只存最高、最低、成交均價、量（股）、金額（元）。
每日全體一次（約 16:30 更新）；歷史每檔每月一次（只給回補用）。
"""
from collections import Counter
from datetime import date

import requests

LATEST_URL = "https://www.tpex.org.tw/openapi/v1/tpex_esb_latest_statistics"
HISTORY_URL = "https://www.tpex.org.tw/www/zh-tw/emerging/historical"
TIMEOUT = 30


class EmergingDataError(RuntimeError):
    """櫃買回傳格式不對或是空的：這輪不寫、等下一輪。"""


def _num(text) -> float | None:
    s = str(text or "").replace(",", "").strip()
    try:
        value = float(s)
    except ValueError:
        return None
    return value


def _roc(text: str) -> date:
    """'1151217' 或 '115/12/17' → 2026-12-17。"""
    s = str(text).strip()
    parts = s.split("/") if "/" in s else [s[:-4], s[-4:-2], s[-2:]]
    year, month, day = (int(p) for p in parts)
    return date(year + 1911, month, day)


def _price_row(stock_id: str, day: date, high, low, avg, volume, amount) -> dict | None:
    """沒成交（量 0、均價 0 或缺）那天不算一根。"""
    high, low, avg, volume = _num(high), _num(low), _num(avg), _num(volume)
    if not volume or not avg or avg <= 0 or high is None or low is None:
        return None
    amount = _num(amount)
    return {"stock_id": stock_id, "date": day, "high": high, "low": low, "avg": avg,
            "volume": int(volume), "amount": int(amount) if amount else round(avg * volume)}


def fetch_latest(get=requests.get) -> tuple[date, list[tuple[str, str]], list[dict]]:
    """每日全體 → (資料日期, [(代號, 名稱)] 全部名單, 有成交的價格列)。
    每日資料沒有成交金額，金額用 均價×量 估（週月彙總用；歷史回補用官方金額）。"""
    resp = get(LATEST_URL, timeout=TIMEOUT)
    resp.raise_for_status()
    data = resp.json()
    if not isinstance(data, list) or not data:
        raise EmergingDataError("興櫃每日資料是空的")
    days = Counter(str(r.get("Date", "")).strip() for r in data)
    if len(days) != 1:
        raise EmergingDataError(f"興櫃每日資料日期不一致：{dict(days)}")
    day = _roc(next(iter(days)))
    names, rows = [], []
    for r in data:
        sid = str(r.get("SecuritiesCompanyCode", "")).strip()
        if not sid:
            continue
        names.append((sid, str(r.get("CompanyName", "")).strip()))
        row = _price_row(sid, day, r.get("Highest"), r.get("Lowest"), r.get("Average"),
                         r.get("TransactionVolume"), None)
        if row:
            rows.append(row)
    return day, sorted(names), sorted(rows, key=lambda x: x["stock_id"])


def fetch_month(stock_id: str, year: int, month: int, get=requests.get) -> list[dict]:
    """單檔單月歷史。欄位：日期、成交股數、成交金額、最高、最低、均價、筆數（後面是盤後，不用）。"""
    resp = get(HISTORY_URL, params={"code": stock_id, "date": f"{year}/{month:02d}/01", "response": "json"},
               timeout=TIMEOUT)
    resp.raise_for_status()
    data = resp.json()
    if isinstance(data, dict) and str(data.get("stat", "")).startswith("查無"):
        return []                       # 上興櫃之前的月份：本來就沒有，不是失敗（12-18 Debugger 🟡2）
    tables = data.get("tables") if isinstance(data, dict) and data.get("stat") == "ok" else None
    if not tables:
        raise EmergingDataError(f"興櫃歷史 {stock_id} {year}-{month:02d} 格式不對")
    rows = []
    for r in tables[0].get("data") or []:
        row = _price_row(stock_id, _roc(r[0]), r[3], r[4], r[5], r[1], r[2])
        if row:
            rows.append(row)
    return rows
