"""圖牆兩套規則獨立回測，預設為筆電煙霧測試。"""
from __future__ import annotations

import argparse
from pathlib import Path
import sys

import duckdb
import numpy as np
import pandas as pd

if __package__ in (None, ""):  # 同時支援直接執行與 python -m
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from recommend.data import adj_multiplier, event_factors, read_events_asof
from recommend.regime import REGIME_MA, below_ma_dates
from recommend.ticks import limit_down_price, limit_up_price
from research.wall_backtests.reports import SMOKE, Sample, collect, write_report
from research.wall_backtests import _paths, nigong, rules_kell, rules_nifeng
from research.wall_backtests.engine import HORIZON, LIQUIDITY, START, TURNOVER_DAYS

OHLC = ["open", "high", "low", "close"]
KEYS = ["stock_id", "date"]


def _limits(px, ev):
    """漲停採官方價，缺值才按原始前收估算。跌停維持 base、ref、前收的順序。"""
    previous = px.groupby("stock_id", sort=False).close.shift()
    reference = previous.copy()
    up = pd.Series(np.nan, index=px.index)
    if ev is not None:
        known = ev.drop_duplicates(KEYS, keep="last").set_index(KEYS)
        info = px[KEYS].join(known, on=KEYS)
        reference = info.get("base", info.ref).fillna(info.ref).fillna(previous)
        if "limit_up" in info:
            up = info.limit_up.where(np.isfinite(info.limit_up) & info.limit_up.gt(0))
    refs = pd.unique(reference[reference.gt(0)])
    closes = pd.unique(previous[previous.gt(0) & np.isfinite(previous)])
    upper = up.fillna(previous.map({x: limit_up_price(x) for x in closes}))
    lower = reference.map({x: limit_down_price(x) for x in refs})
    flat = px.high.eq(px.low) & px.open.eq(px.high) & px.close.eq(px.high)
    px["limit_up"] = (px.close - upper).abs() < 1e-6
    px["locked_up"] = flat & px.limit_up
    # 只供對照。先用未還原的四價與前收判斷，不能用還原價模擬網站。
    px["site_locked_up"] = flat & px.close.gt(previous)
    px["locked_down"] = flat & ((px.close - lower).abs() < 1e-6)


def _benchmark(px):
    """進場日為第 1 日。此處的未來欄位只供評分，永不進入規則。"""
    g = px.groupby("stock_id", sort=False)
    px["end20"] = g.close.shift(1 - HORIZON)
    daily = px.end20 / px.open - 1
    # B2 全池的流動性與暖機在進場前一日檢查，不套策略或季線方向。
    turnover = px.raw_close * px.volume * 1000
    liquid = turnover.groupby(px.stock_id, sort=False).transform(
        lambda s: s.shift(2).rolling(TURNOVER_DAYS).mean().ge(LIQUIDITY))
    warm = g.high.transform(lambda s: s.shift(2).rolling(120).count().eq(120))
    valid = liquid & warm & g.close.shift(61).notna() & px.volume.gt(0)
    pool = daily.where(valid).groupby(px.date)
    px["pool20"] = pool.transform("mean")
    px["pool_n"] = pool.transform("count")


def prepare_panel(prices, events, taiex=None):
    """單一市場日曆。空列不補價，不把未來資料放進均線或選股。"""
    px = prices.sort_values(KEYS).reset_index(drop=True).copy()
    px["date"] = pd.to_datetime(px.date)
    if px.empty or px.duplicated(KEYS).any():
        raise ValueError("行情為空或代號日期重複")
    if "meta_sector" not in px:
        px["meta_sector"] = np.nan
    if events is not None:
        events = events.copy()
        events["date"] = pd.to_datetime(events.date)
        events = events.loc[events.date <= px.date.max()].reset_index(drop=True)
    _limits(px, events)
    px["raw_close"] = px.close
    if events is not None:
        factors = event_factors(events, px)
        multiplier = adj_multiplier(px, factors)
        px[OHLC] = px[OHLC].mul(multiplier, axis=0)
    valid = (np.isfinite(px[OHLC]).all(axis=1) & px.low.gt(0)
             & px.high.ge(px[["open", "close"]].max(axis=1))
             & px.low.le(px[["open", "close"]].min(axis=1)))
    px.loc[~valid, OHLC + ["raw_close"]] = np.nan
    sectors = px.groupby("stock_id").meta_sector.first()
    grid = pd.MultiIndex.from_product([px.stock_id.unique(), sorted(px.date.unique())], names=KEYS)
    px = px.set_index(KEYS).reindex(grid).reset_index()
    for field in ("limit_up", "locked_up", "locked_down", "site_locked_up"):
        px[field] = px[field].eq(True)
    px["meta_sector"] = px.stock_id.map(sectors)
    change = px.close / px.groupby("stock_id").close.shift(20) - 1
    ranks = change.groupby([px.date, px.meta_sector]).rank(method="min", ascending=False)
    px["leader"] = ranks.eq(1).where(ranks.notna(), None)
    px["regime"] = "未知"
    if taiex is not None:
        tx = taiex[["date", "close"]].dropna().sort_values("date").drop_duplicates("date")
        rows = [{"date": pd.Timestamp(r.date).date().isoformat(), "close": float(r.close)}
                for r in tx.itertuples()]
        below = below_ma_dates(rows)
        labels = {pd.Timestamp(r["date"]): "季線下" if r["date"] in below else "季線上"
                  for r in rows[REGIME_MA-1:]}
        px["regime"] = px.date.map(labels).fillna("未知")
    _benchmark(px)
    return px


def load_market(data, taiex_path, formal):
    db = data / "screener.db"
    with duckdb.connect(str(db), read_only=True) as con:
        prices = con.execute("SELECT stock_id,date,open,high,low,close,volume FROM daily_prices").df()
    if prices.empty:
        raise ValueError("daily_prices 沒有資料")
    universe = pd.read_csv(data / "stock_universe.csv", dtype=str, usecols=["stock_id", "meta_sector"])
    prices = prices.merge(universe, on="stock_id", how="inner", validate="many_to_one")
    if prices.empty:
        raise ValueError("股票池與行情沒有交集")
    first, last = pd.Timestamp(prices.date.min()), pd.Timestamp(prices.date.max())
    path = data / "corporate_events.csv"
    ev = read_events_asof(path, last).reset_index(drop=True) if path.exists() else None
    tx = None
    if taiex_path and taiex_path.exists():
        # 與 B2 共用桌電自己的加權快取，另支援 date,close CSV。
        tx = (pd.read_pickle(taiex_path) if taiex_path.suffix == ".pkl"
              else pd.read_csv(taiex_path))
        tx["date"] = pd.to_datetime(tx.date)
    if formal:
        if first > pd.Timestamp(START):
            raise ValueError("正式資料未涵蓋 " + START)
        if ev is None or ev.empty:
            raise ValueError("正式模式缺 corporate_events.csv 事件")
        if tx is None or tx.empty:
            raise ValueError("正式模式缺加權歷史")
    notes = [f"行情 {first.date()} 至 {last.date()}，名單 {len(universe)} 檔，"
             f"實際有行情 {prices.stock_id.nunique()} 檔。"]
    if ev is None or ev.empty:
        notes.append("沒有可用事件，沿用庫內價格，未還原，事件附近數字僅供驗流程。")
    else:
        notes.append("事件還原 OHLC，成交量與成交值使用原始資料。")
    if tx is None:
        notes.append("缺加權歷史，季線位置列未知。")
    day_sizes = prices.groupby("date").size()
    notes.append(f"最少行情日 {day_sizes.idxmin().date()} 有 {day_sizes.min()} 檔，"
                 "各進場日的有效比較檔數見 CSV pool_n。")
    panel = prepare_panel(prices, ev, tx)
    replay = nigong.replay(data, panel.date.unique(), tx, progress=formal)
    panel["ng_candidate"] = pd.Series(pd.NA, index=panel.index, dtype="boolean")
    if replay.available:
        known = panel.date.isin(replay.available)
        keys = pd.MultiIndex.from_frame(panel.loc[known, KEYS])
        panel.loc[known, "ng_candidate"] = keys.isin(list(replay.candidates))
    panel.attrs["ng_coverage"] = replay.description
    return panel, " ".join(notes)


def run(panel, out, notes, formal):
    out.mkdir(parents=True, exist_ok=True)
    has_ng = "ng_candidate" in panel and panel.ng_candidate.notna().any()
    for name, module in (("nifeng", rules_nifeng), ("kell", rules_kell)):
        groups = module.GROUPS
        controls = rules_nifeng.CONTROLS if module is rules_nifeng else ()
        main = next(iter(groups))
        samples = {k: Sample() for k in groups}
        for group in controls:
            samples[group] = None if group.startswith("NG-") and not has_ng else Sample()
        for _, stock in panel.groupby("stock_id", sort=False):
            df = stock.reset_index(drop=True)
            features = module.indicators(df, groups[main])
            for group, params in groups.items():
                result = module.backtest(df, params, features)
                collect(samples[group], df, result, example=group == main)
            for group in controls:
                if samples[group] is not None:
                    result = rules_nifeng.control(df, group, features)
                    collect(samples[group], df, result)
        info = notes
        if controls:
            info += " " + panel.attrs.get("ng_coverage", "")
        write_report(out, name, samples, info, formal)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--formal", action="store_true", help="只在桌電正式資料執行")
    mode.add_argument("--smoke", action="store_true", help="預設，筆電試跑")
    parser.add_argument("--taiex", type=Path, default=_paths.TAIEX)
    args = parser.parse_args(argv)
    data = _paths.data_dir(args.formal)
    out = _paths.RESEARCH if args.formal else _paths.WORK
    if out.resolve() != out or out.is_relative_to(data):
        raise ValueError("拒絕將報表寫至資料目錄或經連結改道")
    for path in out.glob("wall_*"):
        if path.is_symlink():
            raise ValueError("拒絕覆蓋符號連結")
    panel, notes = load_market(data, args.taiex, args.formal)
    run(panel, out, notes, args.formal)
    print(("桌電正式回測" if args.formal else SMOKE), out)


if __name__ == "__main__":
    main()
