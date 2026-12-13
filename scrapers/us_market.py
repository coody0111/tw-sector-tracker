"""美股指數、台積電 ADR、美元兌台幣：Yahoo 行情網址（chart API，直接用 requests，不用 yfinance 套件）。

2026-12-06 Cody 同意的例外：只准抓 ALLOWED_SYMBOLS（美股、ADR、匯率），給早上 08:00 開盤前訊息用。
台股（.TW／.TWO）一律走 TWSE／TPEx 官方，tests/test_data_source_boundary.py 會擋。
"""
import logging
from datetime import datetime, timedelta, timezone

import requests

logger = logging.getLogger(__name__)

CHART_URL = "https://query1.finance.yahoo.com/v8/finance/chart/{symbol}"
ALLOWED_SYMBOLS = {"^SOX": "費半", "^IXIC": "那斯達克", "^GSPC": "S&P 500", "TSM": "台積電 ADR", "TWD=X": "美元兌台幣"}
_HEADERS = {"User-Agent": "Mozilla/5.0", "Accept": "application/json"}


def parse_chart(payload: dict) -> dict | None:
    """最後兩根日 K 的收盤：{date（交易所當地日期）, close, prev_close, change_pct, price}；不到兩根回 None。
    price 是 Yahoo 最新報價（匯率的日 K 收盤會停在當天亞洲時段，換算 ADR 用 price）。"""
    try:
        result = payload["chart"]["result"][0]
        meta = result["meta"]
        offset = meta.get("gmtoffset") or 0
        bars = [(ts, c) for ts, c in zip(result["timestamp"], result["indicators"]["quote"][0]["close"])
                if c is not None]
    except (KeyError, IndexError, TypeError):
        return None
    if len(bars) < 2:
        return None
    (ts, close), (_, prev) = bars[-1], bars[-2]
    day = (datetime.fromtimestamp(ts, timezone.utc) + timedelta(seconds=offset)).date()
    return {"date": day.isoformat(), "close": close, "prev_close": prev, "change_pct": (close - prev) / prev * 100,
            "price": meta.get("regularMarketPrice") or close}


def fetch_quote(symbol: str) -> dict | None:
    if symbol not in ALLOWED_SYMBOLS:
        raise ValueError(f"{symbol} 不在 us_market 允許清單（台股要走 TWSE／TPEx 官方）")
    resp = requests.get(CHART_URL.format(symbol=symbol), params={"range": "5d", "interval": "1d"},
                        headers=_HEADERS, timeout=20)
    resp.raise_for_status()
    return parse_chart(resp.json())


def fetch_quotes(symbols=tuple(ALLOWED_SYMBOLS)) -> dict:
    """{symbol: quote 或 None}；單一檔失敗記 log、不影響其他檔。不在允許清單的先擋，一個都不抓（2026-12-09）。"""
    bad = [s for s in symbols if s not in ALLOWED_SYMBOLS]
    if bad:
        raise ValueError(f"{'、'.join(bad)} 不在 us_market 允許清單（台股要走 TWSE／TPEx 官方）")
    quotes = {}
    for sym in symbols:
        try:
            quotes[sym] = fetch_quote(sym)
        except requests.RequestException as exc:  # 含回應不是 JSON；不在允許清單的 ValueError 照樣丟出去
            logger.warning("Yahoo 行情 %s 抓取失敗：%s", sym, exc)
            quotes[sym] = None
    return quotes
