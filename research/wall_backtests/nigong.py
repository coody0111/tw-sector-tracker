"""§6 逐日借用現行逆轟頁，僅讀取收盤資料，不讀寫實盤持倉或發布頁面。"""
from __future__ import annotations

from dataclasses import dataclass, field
import sys
from types import FunctionType, SimpleNamespace

import duckdb
import numpy as np
import pandas as pd

from config import TAIEX_HEAVYWEIGHTS
from export import momentum_generator as page
from processors import observation_scores, performance
from screener import signals
from .engine import START


@dataclass
class Replay:
    available: set[pd.Timestamp] = field(default_factory=set)
    candidates: set[tuple[str, pd.Timestamp]] = field(default_factory=set)
    gaps: dict[str, list] = field(default_factory=dict)

    @property
    def description(self):
        n = len(self.available)
        total = n + sum(map(len, self.gaps.values()))
        text = f"逆轟頁可重建 {n}/{total} 個交易日。"
        for reason, days in self.gaps.items():
            text += f"缺{reason} {len(days)} 日（首日 {days[0].date()}，末日 {days[-1].date()}）。"
        if self.gaps:
            text += "缺日不補舊值，未重建日不能解讀為無候選。"
        return text


def _index_changes(tx, days):
    """同 scrapers.taiex，漲跌幅為百分點。單有收盤時限相鄰市場日，缺日不跨越。"""
    if tx is None or tx.empty:
        return {}
    rows = tx.set_index("date", verify_integrity=True).sort_index()
    close = rows.close
    if "change_pct" in rows:
        pct = rows.change_pct
    else:
        if "change" in rows:
            change = rows.change
        else:
            # 同一對相鄰日須在兩份日曆都連續，避免把跨日漲跌送進大盤判定。
            previous_day = days.to_series().shift()
            same_previous = rows.index.to_series().shift().eq(previous_day.reindex(rows.index))
            change = close.diff().round(2).where(same_previous)
        previous = close - change
        pct = (change / previous.where(previous.gt(0)) * 100).map(lambda x: round(float(x), 2))
    return pct[close.gt(0) & np.isfinite(close) & np.isfinite(pct)].to_dict()


def _scores(universe, db, day):
    """原觀察分只查最新日。限縮該函式私有連線的三張表，其餘 SQL 和權重照舊。"""
    def connect(path, *, read_only):
        if not read_only:
            raise ValueError("逆轟重播只允許唯讀")
        con = duckdb.connect(path, read_only=True)
        try:
            # 只在本次連線註冊暫存關聯。全名指向原表，關閉即釋放。
            for table in ("daily_prices", "institutional", "margin"):
                con.register(table, con.sql(
                    f"SELECT * FROM screener.main.{table} WHERE date <= DATE '{day}'"))
            return con
        except Exception:
            con.close()
            raise

    # 原函式沒有 as_of 或連線參數。沿用同一份程式碼，只替換這次呼叫
    # 的 duckdb 名稱，避免改動產品模組或其他執行緒的 duckdb.connect。
    calc = observation_scores.calc_meta_observation_scores
    scope = dict(calc.__globals__, duckdb=SimpleNamespace(connect=connect))
    asof = FunctionType(calc.__code__, scope, calc.__name__, calc.__defaults__, calc.__closure__)
    return asof(universe, db_path=db)


def _candidates(db, path, universe, day, prices, change):
    breadth = performance.calc_market_breadth(prices)
    concentration = performance.calc_capital_concentration(prices, TAIEX_HEAVYWEIGHTS)
    regime = performance.classify_market_regime(
        change, breadth["breadth_ratio"], concentration["divergence"])
    permission = page.market_permission(
        {**regime, **breadth, **concentration, "taiex_change_pct": change},
        index_date=day, price_date=day)["permission"]
    scores = _scores(universe, db, day)
    if not scores:
        return None
    states = {sector: page.classify_sector_state(row) for sector, row in scores.items()}
    momentum = signals.scan_momentum_health(day, db_path=db, universe_path=path)
    bullish = signals.scan_bullish_alignment_new_high(day, db_path=db, universe_path=path)
    # 先產全量網站候選。各組的模擬持倉與出場優先序在 engine 分別處理。
    rows = page.build_decision_table(momentum, bullish, permission, states)
    return {row["stock_id"] for row in rows if row["final_label"] == "進場候選"}


def replay(data, days, tx, *, progress=False):
    """兩套出場共用一次重播。缺輸入和網站確實沒有候選分開記。"""
    result = Replay()
    days = pd.DatetimeIndex(days).unique().sort_values()
    changes = _index_changes(tx, days)
    days = days[days >= pd.Timestamp(START)]
    if not any(day in changes for day in days):
        if len(days):
            result.gaps["加權漲跌幅"] = list(days)
        return result
    path = str(data / "stock_universe.csv")
    universe = pd.read_csv(path, dtype=str)
    missing = {"stock_id", "stock_name", "meta_sector", "exchange"} - set(universe)
    db = str(data / "screener.db")
    with duckdb.connect(db, read_only=True) as con:
        schema = con.execute("SELECT table_name, column_name FROM information_schema.columns").fetchall()
        for table, fields in {"daily_prices": ["change_pct"], "margin": [],
                              "institutional": ["foreign_net"]}.items():
            for col in ["date", "stock_id", *fields]:
                if (table, col) not in schema:
                    missing.add(f"{table}.{col}")
        if missing:
            result.gaps["、".join(sorted(missing))] = list(days)
            return result
        dates = {t: set(pd.to_datetime(con.execute(f"SELECT DISTINCT date FROM {t}").df().date))
                 for t in ("institutional", "margin")}
        for i, date in enumerate(days):
            if progress and i % 25 == 0:
                print(f"逆轟頁逐日重播 {i + 1}/{len(days)}，{date.date()}", file=sys.stderr, flush=True)
            absent = [t for t in dates if date not in dates[t]]
            if date not in changes:
                absent.append("加權漲跌幅")
            if absent:
                result.gaps.setdefault("、".join(absent), []).append(date)
                continue
            day = date.date().isoformat()
            prices = con.execute("SELECT stock_id, change_pct FROM daily_prices WHERE date = ?", [day]).df()
            prices = prices[prices.stock_id.isin(universe.stock_id)]
            if not prices.change_pct.notna().any():
                result.gaps.setdefault("個股漲跌幅", []).append(date)
                continue
            candidates = _candidates(db, path, universe, day, prices, changes[date])
            if candidates is None:
                result.gaps.setdefault("族群觀察分", []).append(date)
                continue
            result.available.add(date)
            result.candidates.update((sid, date) for sid in candidates)
    return result
