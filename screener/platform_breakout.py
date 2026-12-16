"""bt_platform_vs_high.py 的 B2 季線上標記，只讀，不參與推薦或排序。"""
import logging

import duckdb
import pandas as pd

from recommend import data

logger = logging.getLogger(__name__)


def platform_keys(prices: pd.DataFrame, taiex: pd.DataFrame) -> set:
    """回傳 (股號, 日期)。即時僅用訊號日可得資料，研究的 r20 是事後評分用。"""
    if prices.empty or taiex.empty:
        return set()
    px = prices.sort_values(["stock_id", "date"]).reset_index(drop=True)
    sid = px.stock_id
    ac = (px.close * px.adj).groupby(sid)
    high = (px.high * px.adj).groupby(sid)
    prev = ac.shift(1)
    hi120 = high.transform(lambda s: s.shift(1).rolling(120).max())
    ret60 = prev / ac.shift(61) - 1
    rng20 = (ac.transform(lambda s: s.shift(1).rolling(20).max()) /
             ac.transform(lambda s: s.shift(1).rolling(20).min()) - 1)
    traded = px.volume.where(px.volume > 0)
    v20 = traded.groupby(sid).transform(lambda s: s.shift(1).rolling(20, min_periods=15).mean())
    turn = px.volume * 1000 * px.close
    liq = turn.groupby(sid).transform(lambda s: s.shift(1).rolling(20).mean()) >= 1e8
    tx = taiex.sort_values("date").set_index("date").close
    ma60 = tx.rolling(60).mean()
    above = px.date.map((tx > ma60).where(ma60.notna()))
    close = px.close * px.adj
    b2 = ((px.date >= "2020-07-01") & px.date.isin(tx.index) & liq & (close > hi120) &
          (rng20 > 0.15) & (ret60 < 0.30) & (close > prev * 1.03) & (px.volume / v20 >= 2))
    # 同股先按日曆日去重，再切大盤季線。季線下的首次突破也佔用 28 天。
    last, keys = {}, set()
    for i in px.index[b2]:
        stock, day = sid.at[i], px.at[i, "date"]
        if stock in last and (day - last[stock]).days < 28:
            continue
        last[stock] = day
        if pd.notna(above.at[i]) and above.at[i]:
            keys.add((stock, day))
    return keys


def today_ids(ids, day, history, *, db_path=None, events_path=None):
    """只算已入選卡片，兩頁共用相同的原始量價、事件還原與當輪加權指數。"""
    if not ids or not history:
        return set()
    try:
        day = pd.Timestamp(day)
        tx = pd.DataFrame(history)
        tx["date"] = pd.to_datetime(tx.date)
        tx = tx[tx.date <= day]
        if len(tx) < 60 or tx.date.max() != day:
            return set()
        ev = pd.read_csv(events_path or data.EVENTS_PATH, dtype={"stock_id": str})
        ev = ev[ev.stock_id.isin(ids) & (pd.to_datetime(ev.date) <= day)]
        with duckdb.connect(str(db_path or data.DB_PATH), read_only=True) as con:
            px = con.execute("SELECT stock_id, date, close, high, volume FROM daily_prices "
                             "WHERE stock_id IN (SELECT unnest(?)) AND date <= ? ORDER BY stock_id, date",
                             [sorted(ids), day.date()]).df()
        px["date"] = pd.to_datetime(px.date)
        px["adj"] = data.adj_multiplier(px, data.event_factors(ev, px))
        return {sid for sid, dt in platform_keys(px, tx) if dt == day}
    except (OSError, duckdb.Error, KeyError, ValueError, TypeError) as exc:
        logger.warning("平台突破資料不完整，本輪不標示：%s", exc)
        return set()
