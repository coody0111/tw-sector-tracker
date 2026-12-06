"""台指期：期交所 OpenAPI 近月一般盤行情與三大法人未平倉；期交所網站的夜盤（盤後交易時段）行情。
OpenAPI 只回最新一個交易日，週變化要靠排程每天存進 data/futures_daily.csv 累積（recommend.weekly_chips）。"""
import re
from datetime import date

import requests

QUOTES_URL = "https://openapi.taifex.com.tw/v1/DailyMarketReportFut"
INSTITUTIONS_URL = "https://openapi.taifex.com.tw/v1/MarketDataOfMajorInstitutionalTradersDetailsOfFuturesContractsBytheDate"
_HEADERS = {"User-Agent": "Mozilla/5.0", "Accept": "application/json"}
_ITEMS = {"外資及陸資": "foreign_net", "投信": "trust_net", "自營商": "dealer_net"}


def _to_int(val) -> int | None:
    try:
        return int(float(str(val).replace(",", "").strip()))
    except ValueError:
        return None


def parse_snapshot(quotes: list, institutions: list) -> dict | None:
    """近月 TX 一般盤（週選與價差單的月份欄不是純數字）＋同一天三大法人臺股期貨未平倉淨額；缺一項回 None。"""
    rows = [q for q in quotes if q.get("Contract", "").strip() == "TX" and q.get("TradingSession") == "一般"
            and q.get("ContractMonth(Week)", "").strip().isdigit()]
    if not rows:
        return None
    q = min(rows, key=lambda x: x["ContractMonth(Week)"].strip())
    raw = q["Date"].strip()
    nets = {_ITEMS[x["Item"].strip()]: _to_int(x["OpenInterest(Net)"]) for x in institutions
            if x.get("ContractCode", "").strip() == "臺股期貨" and x.get("Date", "").strip() == raw and x.get("Item", "").strip() in _ITEMS}
    if len(nets) != len(_ITEMS):
        return None
    return {"date": f"{raw[:4]}-{raw[4:6]}-{raw[6:8]}", "contract": q["ContractMonth(Week)"].strip(), "close": _to_int(q["Last"]),
            "settle": _to_int(q["SettlementPrice"]), "change": _to_int(q["Change"]), "volume": _to_int(q["Volume"]),
            "open_interest": _to_int(q["OpenInterest"]), **nets}


def fetch_futures_snapshot() -> dict | None:
    quotes = requests.get(QUOTES_URL, headers=_HEADERS, timeout=30)
    quotes.raise_for_status()
    institutions = requests.get(INSTITUTIONS_URL, headers=_HEADERS, timeout=30)
    institutions.raise_for_status()
    return parse_snapshot(quotes.json(), institutions.json())


# 夜盤：OpenAPI 要到隔天傍晚才有，早上 08:00 開盤前訊息改抓期交所網站的行情表（2026-12-06 Cody）。
# 夜盤歸在「下一個交易日」：查 12/07（一）拿到的是 12/04（五）15:00～12/05 05:00 那一段。
NIGHT_URL = "https://www.taifex.com.tw/cht/3/futDailyMarketReport"
_NIGHT_SESSION = re.compile(r"(\d{4})/(\d{2})/(\d{2})(?:\s|&nbsp;)*15:00~次日05:00")
_ROW = re.compile(r"<tr[^>]*>(.*?)</tr>", re.S | re.I)
_CELL = re.compile(r"<td[^>]*>(.*?)</td>", re.S | re.I)
_NOISE = re.compile(r"<[^>]+>|&nbsp;|[\s▲▼%]")


def _to_float(val) -> float | None:
    try:
        return float(str(val).replace(",", ""))
    except ValueError:
        return None


def parse_night_report(html: str) -> dict | None:
    """期交所網站「盤後交易時段行情表」的近月 TX：收盤、相對前一個日盤結算價的漲跌、高低、成交量。
    查無資料、近月沒成交回 None。"""
    m = _NIGHT_SESSION.search(html)
    if not m:
        return None
    for row in _ROW.findall(html):
        cells = [_NOISE.sub("", c) for c in _CELL.findall(row)]
        if len(cells) < 9 or cells[0] != "TX" or not cells[1].isdigit():
            continue
        close, change = _to_int(cells[5]), _to_int(cells[6])
        if close is None or change is None:
            return None
        return {"session_date": f"{m[1]}-{m[2]}-{m[3]}", "contract": cells[1], "open": _to_int(cells[2]),
                "high": _to_int(cells[3]), "low": _to_int(cells[4]), "close": close, "change": change,
                "change_pct": _to_float(cells[7]), "volume": _to_int(cells[8]), "prev_settle": close - change}
    return None


def fetch_night_session(trade_date: date) -> dict | None:
    """trade_date 這個交易日歸屬的夜盤（前一個交易日 15:00～隔天 05:00）。"""
    resp = requests.post(NIGHT_URL, data={"queryType": "2", "marketCode": "1", "commodity_id": "TX",
                                          "queryDate": trade_date.strftime("%Y/%m/%d")},
                         headers={"User-Agent": "Mozilla/5.0"}, timeout=30)
    resp.raise_for_status()
    resp.encoding = "utf-8"
    return parse_night_report(resp.text)
