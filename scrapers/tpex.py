import requests
import pandas as pd
from datetime import date

from scrapers.twse import roc_to_ymd

TPEX_URL = "https://www.tpex.org.tw/openapi/v1/tpex_mainboard_quotes"


def fetch_daily_prices(trade_date: date) -> pd.DataFrame:
    resp = requests.get(TPEX_URL, timeout=30)
    resp.raise_for_status()
    data = resp.json()

    if not data:
        raise ValueError(f"TPEx returned empty data")

    df = pd.DataFrame(data)

    # TPEx API 不收日期參數，只回最新一天：日期帶在每列的 Date（民國 1151228），由呼叫端比對
    if df.empty:
        raise ValueError("TPEx: empty DataFrame")

    close = pd.to_numeric(df["Close"].str.replace(",", ""), errors="coerce")
    change = pd.to_numeric(df["Change"].str.replace(",", ""), errors="coerce").fillna(0)
    prev_close = close - change
    change_pct = (change / prev_close * 100).round(2)
    volume = (
        pd.to_numeric(df["TradingShares"].str.replace(",", ""), errors="coerce")
        .fillna(0).astype(int) // 1000
    )

    result = pd.DataFrame({
        "stock_id": df["SecuritiesCompanyCode"].str.strip(),
        "stock_name": df["CompanyName"].str.strip(),
        "close": close,
        "change": change,
        "change_pct": change_pct,
        "volume": volume,
        "open": pd.to_numeric(df["Open"].str.replace(",", ""), errors="coerce"),
        "high": pd.to_numeric(df["High"].str.replace(",", ""), errors="coerce"),
        "low": pd.to_numeric(df["Low"].str.replace(",", ""), errors="coerce"),
        "quote_date": roc_to_ymd(df["Date"]) if "Date" in df.columns else "",
    })

    return result.dropna(subset=["close"]).reset_index(drop=True)
