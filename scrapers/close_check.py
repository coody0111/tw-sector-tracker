"""收盤那輪的兩個檢查，有問題就進執行摘要的警告（Telegram 會發）。2026-12-30：錯的收盤存了兩個月沒人知道。

- recheck_previous_close：重抓前一個交易日的官方收盤，逐欄比對已存的收盤檔。官方事後更正、我們寫錯、缺股票都抓得到。
- unexplained_base_jumps：今天的漲跌基準跟前一筆收盤差超過 5%，事件表卻沒有除權息／減資／變更面額＝還原價會錯。
只通知、不自動改歷史。
"""
import logging
from datetime import date
from pathlib import Path

import pandas as pd

from scrapers.official_prices import fetch_tpex_day, fetch_twse_day

logger = logging.getLogger(__name__)

FIELDS = {"close": "收盤", "open": "開盤", "high": "最高", "low": "最低", "volume": "成交量"}
CHANGE_TOLERANCE = 0.005     # 漲跌：事件表的參考價沒進位，跟官方差在 0.5% 內算同一個
PCT_TOLERANCE = 0.02         # 漲跌幅存到小數兩位
BASE_JUMP = 0.05
BASE_JUMP_AFTER_GAP = 0.10   # 前一天沒成交的股票，上櫃參考價本來就會漂移，跳得更大才提醒
SHOW = 5      # 通知最多列幾檔


def _first_difference(row: dict) -> str | None:
    """一檔的已存值 vs 官方，回第一個不同的欄位；都一樣回 None。官方沒給漲跌（除權息日）就不比漲跌。"""
    for field, label in FIELDS.items():
        ours, theirs = row[field], row[f"{field}_official"]
        if pd.isna(ours) != pd.isna(theirs) or abs(ours - theirs) > 1e-6:
            return f"{row['stock_id']} {label} {ours:g}／官方 {theirs:g}"
    ours, theirs = row["change"], row["change_official"]
    if pd.notna(theirs) and not abs(ours - theirs) <= row["close"] * CHANGE_TOLERANCE:
        return f"{row['stock_id']} 漲跌 {ours:g}／官方 {theirs:g}"
    expected = ours / (row["close"] - ours) * 100
    if not abs(row["change_pct"] - expected) <= PCT_TOLERANCE:
        return f"{row['stock_id']} 漲跌幅 {row['change_pct']:g}%／應為 {expected:.2f}%"
    return None


def compare_close(saved: pd.DataFrame, official: pd.DataFrame, universe: set) -> list[str]:
    """已存的收盤檔 vs 官方：回傳問題說明，沒有問題回空 list。"""
    both = saved.merge(official, on="stock_id", suffixes=("", "_official")).to_dict("records")
    diffs = [text for text in map(_first_difference, both) if text]
    problems = []
    if diffs:
        problems.append(f"{len(diffs)} 檔跟官方不同（{'、'.join(diffs[:SHOW])}）")
    have, want = set(saved["stock_id"]), set(official["stock_id"]) & universe
    for label, ids in (("少了", want - have), ("多了官方沒有的", have - set(official["stock_id"]))):
        if ids:
            problems.append(f"{label} {len(ids)} 檔（{'、'.join(sorted(ids)[:SHOW])}）")
    return problems


def recheck_previous_close(day: date, universe: set, prices_dir: Path = Path("data/daily_prices")) -> str | None:
    """核對 day 之前最近一個收盤檔。沒問題回 None；有問題、或抓不到官方沒核對成，回一句警告。"""
    earlier = sorted(p for p in Path(prices_dir).glob("????-??-??.csv") if p.stem < day.isoformat())
    if not earlier:
        return None
    path = earlier[-1]
    previous = date.fromisoformat(path.stem)
    try:
        markets = [fetch_twse_day(previous), fetch_tpex_day(previous)]
        if not all(markets):
            return f"{previous} 收盤沒核對成（官方沒給資料）"
        problems = compare_close(pd.read_csv(path, dtype={"stock_id": str}), pd.DataFrame(markets[0] + markets[1]), universe)
    except Exception as exc:       # 核對失敗（被擋、收盤檔壞掉）不能擋收盤流程，但要讓人知道沒核對
        logger.warning("收盤核對 %s 失敗：%s: %s", previous, type(exc).__name__, exc)
        return f"{previous} 收盤沒核對成（{type(exc).__name__}）"
    if not problems:
        logger.info("收盤核對：%s 跟官方完全一致", previous)
        return None
    return f"{previous} 收盤核對有問題：" + "；".join(problems) + f"。修正指令 python main.py --refetch-close {previous}"


def unexplained_base_jumps(con, day: date, event_refs: dict) -> str | None:
    """day 有成交的股票：漲跌基準（close − change）跟前一筆收盤差超過 5%（前一個交易日沒成交的要超過 10%），而前一筆收盤之後到今天都沒有事件
    （遇颱風假順延，事件表寫的是原定日期：2026-07-10 → 07-13）。"""
    rows = con.execute("""
        SELECT t.stock_id, t.close - t.change AS base, p.close AS prev, CAST(p.last AS VARCHAR)
        FROM daily_prices t
        JOIN (SELECT stock_id, arg_max(close, date) AS close, max(date) AS last FROM daily_prices WHERE date < ? GROUP BY stock_id) p USING (stock_id)
        WHERE t.date = ? AND p.close > 0 AND t.change IS NOT NULL
          AND abs((t.close - t.change) / p.close - 1) >
              CASE WHEN p.last = (SELECT max(date) FROM daily_prices WHERE date < ?) THEN ? ELSE ? END
        ORDER BY t.stock_id""", [day, day, day, BASE_JUMP, BASE_JUMP_AFTER_GAP]).fetchall()
    event_days: dict = {}
    for when, sid in event_refs:
        event_days.setdefault(sid, []).append(when)
    rows = [(sid, base, prev) for sid, base, prev, last in rows
            if not any(last < when <= day.isoformat() for when in event_days.get(sid, ()))]
    if not rows:
        return None
    shown = "、".join(f"{sid} {prev:g}→{base:g}" for sid, base, prev in rows[:SHOW])
    return f"{len(rows)} 檔參考價跳動超過 5%、沒有除權息或減資紀錄，近期漲跌可能不準（{shown}）"
