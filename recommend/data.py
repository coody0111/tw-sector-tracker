"""從 DuckDB 載入「股票×日期」面板（唯讀）。"""
import logging
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd

from scrapers.twse_events import is_share_count_event

logger = logging.getLogger(__name__)
DB_PATH = "data/screener.db"
UNIVERSE_PATH = "data/stock_universe.csv"
EVENTS_PATH = "data/corporate_events.csv"   # scrapers/twse_events.py：上市三張表＋上櫃除權息表


def read_events_asof(path, day) -> pd.DataFrame:
    """標示用事件表。缺欄時交由呼叫端略過該標示，不視為無事件。"""
    events = pd.read_csv(path, dtype={"stock_id": str})
    missing = {"stock_id", "date", "pre_close", "ref"} - set(events)
    if missing:
        raise ValueError("事件表缺欄 " + ", ".join(sorted(missing)))
    return events[pd.to_datetime(events["date"]) <= pd.Timestamp(day)]


def event_factors(events: pd.DataFrame, px: pd.DataFrame) -> pd.DataFrame:
    """每筆除權息／減資／變更面額事件的還原因子＝漲跌基準 ÷ 事件前收盤（規格 §11 報酬用還原價）。
    漲跌基準 base 跟 change_pct 同一個（scrapers/twse_events.py：官方漲停價對得上參考價就是參考價，現金增資等
    不對稱事件是開盤競價基準）；用參考價的話不對稱事件還原後當天會出現假大漲（Debugger 2026-10-27：6225 08-18 +62.5%）。
    base 缺（舊事件表）退回參考價。前收缺（TWT84U 補的那幾筆）用行情裡事件日前一筆收盤。回傳 stock_id, date, factor。"""
    ev = events[["stock_id", "date", "pre_close", "ref"] + (["base"] if "base" in events.columns else [])].copy()
    ev["base"] = ev["base"].fillna(ev["ref"]) if "base" in ev.columns else ev["ref"]
    ev["date"] = pd.to_datetime(ev["date"]).astype("datetime64[ns]")
    need = ev["pre_close"].isna()
    if need.any():
        prices = px[["stock_id", "date", "close"]].astype({"date": "datetime64[ns]"}).sort_values("date")
        prev = pd.merge_asof(ev[need].reset_index().sort_values("date"), prices, on="date", by="stock_id",
                             direction="backward", allow_exact_matches=False)     # 事件日「之前」最後一筆收盤
        ev.loc[prev["index"], "pre_close"] = prev["close"].to_numpy()
    ev["factor"] = ev["base"] / ev["pre_close"]
    ev = ev[np.isfinite(ev["factor"]) & (ev["factor"] > 0)]
    return ev.drop_duplicates(["stock_id", "date"], keep="last")[["stock_id", "date", "factor"]]


def adj_multiplier(px: pd.DataFrame, factors: pd.DataFrame) -> pd.Series:
    """還原乘數：某天價格 × 這天之後所有事件因子的連乘＝以最新價位為基準的還原價（事件當天不乘自己）。"""
    out = np.ones(len(px))
    pos = px.groupby("stock_id").indices
    for sid, e in factors.sort_values("date").groupby("stock_id"):
        if sid not in pos:
            continue
        idx = pos[sid]
        suffix = np.append(np.cumprod(e["factor"].to_numpy()[::-1])[::-1], 1.0)
        k = np.searchsorted(e["date"].to_numpy("datetime64[ns]"), px["date"].to_numpy("datetime64[ns]")[idx], side="right")
        out[idx] = suffix[k]
    return pd.Series(out, index=px.index)


def adjusted_close(px: pd.DataFrame, events_path: str | None = None) -> pd.Series:
    """px（stock_id, date, close）的還原收盤，以最新價位為基準；沒有事件表就回原始收盤並警告。
    多日漲跌一律用這個，不要直接拿原始收盤相除（6870 變更面額被算成 20 天 −75%，2026-12-30）。"""
    path = Path(events_path or EVENTS_PATH)
    if not path.exists():
        logger.warning("沒有除權息／減資事件表 %s，漲跌用原始收盤", path)
        return px["close"]
    frame = px.assign(date=pd.to_datetime(px["date"]).astype("datetime64[ns]"), stock_id=px["stock_id"].astype(str))
    events = read_events_asof(path, frame["date"].max())
    return frame["close"] * adj_multiplier(frame, event_factors(events, frame))


def share_count_events(start, end, events_path: str | None = None) -> set:
    """start 之後（不含當天）到 end 之間有減資或變更面額的股票。"""
    path = Path(events_path or EVENTS_PATH)
    if not path.exists():
        return set()
    events = read_events_asof(path, end)
    hit = (pd.to_datetime(events["date"]) > pd.Timestamp(start)) & events["src"].map(is_share_count_event)
    return set(events.loc[hit, "stock_id"])


def load_panel(db_path: str = DB_PATH, universe_path: str = UNIVERSE_PATH, start: str | None = None,
               events_path: str | None = None, *, allow_writable_fallback: bool = True,
               require_events: bool = False) -> pd.DataFrame:
    """行情＋法人＋外資持股＋集保（asof，含資料日當天）＋股票池。
    big_date 是對到的那份集保資料日；total_shares 在集保資料之前用該股最早一筆往回補（規格 §3）。
    require_events 供必須使用還原價的研究指定，實際讀取時缺檔就中止。"""
    where = "WHERE date >= ?" if start else ""
    args = [start] if start else []
    try:
        con = duckdb.connect(db_path, read_only=True)
    except duckdb.ConnectionException:
        if not allow_writable_fallback:
            raise
        # 同一個程序已有讀寫連線時不能再開唯讀（DuckDB 限制），改用一般連線；這裡只做 SELECT
        con = duckdb.connect(db_path)
    try:
        px = con.execute(f"SELECT stock_id, date, open, high, low, close, volume, change FROM daily_prices {where}", args).df()
        inst = con.execute(f"SELECT stock_id, date, foreign_net, trust_net FROM institutional {where}", args).df()
        fh = con.execute(f"SELECT stock_id, date, foreign_pct FROM foreign_holdings {where}", args).df()
        sh = con.execute("SELECT stock_id, date, lv12_15_pct AS big_pct, total_shares FROM shareholder "
                         "WHERE total_shares > 0").df()
    finally:
        con.close()
    for t in (px, inst, fh, sh):
        t["date"] = pd.to_datetime(t["date"])
    px = px.reset_index(drop=True)
    try:
        events = pd.read_csv(events_path or EVENTS_PATH, dtype={"stock_id": str})
        px["adj"] = adj_multiplier(px, event_factors(events, px))
    except FileNotFoundError:
        if require_events:
            raise
        px["adj"] = 1.0                                   # 沒有事件表：還原價＝原始價
    sh["big_date"] = sh["date"]
    df = px.merge(inst, on=["stock_id", "date"], how="left").merge(fh, on=["stock_id", "date"], how="left")
    df = pd.merge_asof(df.sort_values("date"), sh.sort_values("date"), on="date", by="stock_id",
                       direction="backward", allow_exact_matches=True)
    first = sh.sort_values("date").groupby("stock_id")["total_shares"].first()
    df["total_shares"] = df["total_shares"].fillna(df["stock_id"].map(first))
    uni = pd.read_csv(universe_path, dtype=str, encoding="utf-8-sig")[["stock_id", "stock_name", "meta_sector"]]
    df = df.merge(uni, on="stock_id", how="inner")
    return df.sort_values(["stock_id", "date"]).reset_index(drop=True)
