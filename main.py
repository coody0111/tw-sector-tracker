import argparse
import json
import logging
import os
import random
import subprocess
import sys
import time
import pandas as pd
import requests
from datetime import date, datetime, timedelta
from pathlib import Path

from scrapers.moneydj import scrape_industry_sectors
from scrapers.daily_prices import fetch_prices_for_stocks
from scrapers.realtime import fetch_realtime_prices
from scrapers.chips import fetch_institutional_tpex, fetch_margin_all_tpex, fetch_foreign_holding_tpex, TPExBlockedError, TWSEBlockedError
from scrapers.official_prices import fetch_official_close, is_official_csv
from scrapers.twse_events import load_event_refs
from scrapers.taiex import fetch_taiex_history, fetch_taiex_index
from scrapers.backfill import backfill_twse_monthly, backfill_chips, backfill_yfinance
from processors.changes import detect_changes
from processors.performance import calc_sector_performance, calc_meta_performance, calc_universe_performance, calc_cumulative_meta, calc_volume_changes, calc_meta_signals, calc_meta_chips_signals, get_stock_chips_ranking, get_margin_divergence, calc_market_breadth, calc_capital_concentration, classify_market_regime, calc_meta_heatgrid_windows, calc_stock_sparklines, calc_meta_rank_history, calc_avg20_close
from processors.oliver_structure import analyze_market_history, calc_oliver_market_structure
from storage.csv_writer import CsvWriter
from export.index_generator import generate as generate_index_html
from export.watchlist_generator import generate as generate_watchlist_html
from export.recommend_generator import generate as generate_recommend_html
from export.heat_generator import generate as generate_heat_html
from export.heat_section import patch_index as patch_index_heat
from export.report_generator import generate as generate_report_html
from export.chips_generator import generate as generate_chips_html
from export.momentum_generator import (
    market_permission, classify_sector_state, build_sector_priority,
    build_decision_table, selloff_risk_zone, build_streak_cards,
    generate as generate_momentum_html,
)
from processors.observation_scores import calc_meta_observation_scores
from screener.database import init_db, import_csv_prices, import_sector_stocks, get_chips_today
from screener.institutional import scan_institutional, SCAN_LOOKBACK
from screener.signals import scan_volume_turnover, scan_momentum_health, scan_bullish_alignment_new_high, scan_consecutive_limit_up
from screener.backtest import run_backtest, print_summary as print_backtest_summary, CHIPS_RULES
from storage.duck import connect_rw
from subproc import run_tree

UNIVERSE_PATH = Path("data/stock_universe.csv")


def _prev_trading_day(d: date) -> date:
    """回前一個交易日（跳過週末與國定假日）。"""
    from config import is_trading_day
    d -= timedelta(days=1)
    while not is_trading_day(d.isoformat()):
        d -= timedelta(days=1)
    return d


def _carry_forward_quotes(prices_df: pd.DataFrame, saved_csv: Path) -> tuple[pd.DataFrame, dict]:
    """盤中：這輪即時行情沒抓到、但今天前幾輪抓過的股票，沿用前一輪的報價（time、fetched_at 欄留當時的值）。
    回傳 (合併後的行情, {stock_id: 那筆報價是幾點抓的})。用 fetched_at 不用 time：time 是 mis 的最後成交時間，
    冷門股 09:22 抓到、最後一筆 09:08 成交，卡片會標成「09:08 報價」像是舊了 14 分鐘（2026-12-03 Debugger 🟡1）。
    舊行情檔沒有 fetched_at（或空白）才退回 time。2026-12-03 Cody 選「沿用上一輪」：mis 不穩的日子（12/02 失敗 201 批）
    每輪只抓到幾十到幾百檔，而且每輪都會覆蓋今天的行情檔，前一輪抓到的也被洗掉，族群卡片整群消失。
    只用在盤中；收盤要的是真正的收盤價，抓不完整就讓 healthcheck 抓到、用官方回補。"""
    if not saved_csv.exists():
        return prices_df, {}
    try:
        prev = pd.read_csv(saved_csv, dtype={"stock_id": str})
    except Exception as exc:
        logger.warning("讀今天前一輪行情失敗，這輪不沿用: %s", exc)
        return prices_df, {}
    if prices_df is None or prices_df.empty:              # 這輪整個沒抓到：整份沿用
        prices_df = prev.iloc[0:0]
    missing = prev[~prev["stock_id"].isin(set(prices_df["stock_id"]))]
    if missing.empty:
        return prices_df, {}
    def _when(col):
        return missing[col].astype(str).where(missing[col].notna(), "") if col in missing.columns else pd.Series([""] * len(missing), index=missing.index)
    fetched, traded = _when("fetched_at"), _when("time")
    carried = {sid: (f if f and f != "nan" else t) for sid, f, t in zip(missing["stock_id"], fetched, traded)}
    merged = pd.concat([prices_df, missing[[c for c in prices_df.columns if c in missing.columns]]], ignore_index=True)
    logger.info("即時行情：這輪沒抓到 %d 檔，沿用今天前一輪的報價（最早 %s）", len(missing),
                min((t for t in carried.values() if t and t != "nan"), default="?"))
    return merged, carried


def _quote_trade_date(prices_df) -> date | None:
    """行情資料自己標的交易日（quote_date 欄，YYYYMMDD；即時源與官方收盤都有），取最多股票的那個日期。
    是不是今天的行情只看這個日期，不從股價推測：2330 平盤曾讓整輪收盤退回前一交易日
    （2026-12-28、10/19、10/07）。沒有日期回 None，呼叫端不寫、等下一輪。"""
    if prices_df is None or prices_df.empty or "quote_date" not in prices_df.columns:
        return None
    parsed = pd.to_datetime(prices_df["quote_date"].astype(str), format="%Y%m%d", errors="coerce").dropna()
    if parsed.empty:
        return None
    return parsed.mode().iloc[0].date()


class PricesNotReadyError(RuntimeError):
    """收盤行情還沒到齊或無法確認日期：這輪不寫、不 push。訊息會直接出現在 Telegram 失敗通知。"""


EXIT_PRICES_NOT_READY = 75   # scripts/run_scheduled.py 看到這個結束碼會等一下再重試收盤
MIN_MARKET_RATIO = 0.8       # 每個市場至少要抓到股票池的這個比例（正常 98% 以上）


def _incomplete_markets(prices_df, exchanges: dict | None) -> list[str]:
    """抓到的檔數低於股票池 MIN_MARKET_RATIO 的市場，例如「TPEx 5/521 檔」。"""
    got = set(prices_df["stock_id"])
    pools: dict[str, list] = {}
    for sid, market in (exchanges or {}).items():
        if isinstance(market, str):
            pools.setdefault(market, []).append(sid)
    counts = {market: (len(got.intersection(ids)), len(ids)) for market, ids in sorted(pools.items())}
    return [f"{market} {n}/{total} 檔" for market, (n, total) in counts.items() if n < total * MIN_MARKET_RATIO]


def _official_close(trade_date: date, quotes: pd.DataFrame, universe: set) -> pd.DataFrame:
    """收盤檔一律用官方收盤價；還沒公布、被擋、網路錯誤就中止等下一輪，不拿即時報價頂替。"""
    refs = {sid: ref for (day, sid), ref in load_event_refs().items() if day == trade_date.isoformat()}
    try:
        official = fetch_official_close(trade_date, quotes, universe, refs)
    except (TWSEBlockedError, TPExBlockedError, requests.RequestException, ValueError) as exc:
        raise PricesNotReadyError(f"官方收盤抓不到：{type(exc).__name__}: {exc}") from exc
    if official is None:
        raise PricesNotReadyError(f"官方收盤還沒公布 {trade_date} 的資料")
    return official


def _check_close_quality(day: date, universe: set, warnings: list) -> None:
    """收盤那輪：核對前一天的收盤、找沒有事件紀錄的參考價跳動，有問題進警告（Telegram）。"""
    import duckdb
    from scrapers.close_check import recheck_previous_close, unexplained_base_jumps
    found = [recheck_previous_close(day, universe)]
    try:
        con = duckdb.connect("data/screener.db", read_only=True)
        try:
            found.append(unexplained_base_jumps(con, day, load_event_refs()))
        finally:
            con.close()
    except duckdb.Error as exc:
        logger.warning("參考價跳動檢查失敗：%s", exc)
        found.append("參考價跳動沒檢查成")
    warnings.extend(w for w in found if w)


def _ensure_official_close(day: date) -> bool:
    """推薦發布前：訊號日的收盤檔必須是官方收盤。收盤那輪沒跑成時（11/30、12/01 就用了 14:59 的報價）在這裡補抓、
    匯入 DB；補不到回 False，這輪不發，等下一次排程。"""
    path = Path(f"data/daily_prices/{day.isoformat()}.csv")
    if is_official_csv(path):
        return True
    if not path.exists():
        logger.warning("找不到 %s 的收盤檔，推薦先不發", day)
        return False
    universe_df = pd.read_csv(UNIVERSE_PATH, encoding="utf-8-sig", dtype={"stock_id": str})
    try:
        official = _official_close(day, pd.read_csv(path, dtype={"stock_id": str}), set(universe_df["stock_id"]))
        incomplete = _incomplete_markets(official, dict(zip(universe_df["stock_id"], universe_df["exchange"])))
        if incomplete:
            raise PricesNotReadyError("收盤行情沒抓齊：" + "、".join(incomplete))
    except PricesNotReadyError as exc:
        logger.warning("%s 還沒有官方收盤，推薦先不發：%s", day, exc)
        return False
    CsvWriter(base_dir="data").write_daily_prices(official, day)
    import_csv_prices(incremental=True)
    logger.info("%s 的收盤已補成官方收盤（%d 檔）", day, len(official))
    return True


def _retry_fetch(fn, *args, retries: int = 3, backoff: tuple = (1.0, 3.0), retry_on=(Exception,), **kwargs):
    """通用重試小幫手：對 retry_on 型別的例外重試 retries 次，每次退避在 backoff 秒數範圍內
    隨機（比照 scrapers/shareholder.py 既有的 TDCC 抓取重試模式，已驗證穩定）。

    背景（debug-tasks.md #6）：TWSE/TPEx 籌碼資料抓取偶發單邊整批失敗（例：2026-07-13
    TPEx 三大法人/融資融券當下完全正常，但當次抓取因暫時性網路問題整批漏掉），且
    institutional/margin 的 TPEx 端 API 只能查「當下」、沒有歷史回補路徑，失敗一次
    當天資料就永久遺失，值得多花幾秒重試。

    retries 次全部失敗時，把最後一次的例外原樣往外拋——呼叫端既有的 except 分支（例如
    TWSE 的『尚未發布』ValueError 判斷、日期回退邏輯）不用跟著改。"""
    last_exc = None
    for attempt in range(retries):
        try:
            return fn(*args, **kwargs)
        except retry_on as exc:
            last_exc = exc
            if attempt < retries - 1:
                time.sleep(random.uniform(*backoff))
    raise last_exc

LOG_DIR = Path("logs")


def _logging_handlers() -> list[logging.Handler]:
    """建立 console handler，並在 log 檔可寫時額外啟用 file handler。"""
    handlers: list[logging.Handler] = [logging.StreamHandler(sys.stdout)]
    try:
        LOG_DIR.mkdir(exist_ok=True)
        handlers.insert(0, logging.FileHandler(LOG_DIR / "run.log", encoding="utf-8"))
    except OSError as exc:
        print(f"Warning: 無法寫入 {LOG_DIR / 'run.log'}，本次只輸出到終端：{exc}", file=sys.stderr)
    return handlers


def _configure_logging() -> None:
    """只在應用程式尚未設定 logging 時建立 handler。"""
    if logging.getLogger().handlers:
        return
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        handlers=_logging_handlers(),
    )


_configure_logging()
logger = logging.getLogger(__name__)


def _update_chips_db(trade_date: date, stock_ids: list, warnings: list | None = None) -> None:
    """每日收盤後更新籌碼資料庫。warnings 是選填的可變 list：抓取/寫入失敗時除了
    logger.warning 照舊記錄，也會附一筆簡短訊息進這個 list，讓呼叫端（run()）能把
    「三大法人/融資融券資料實際上沒進資料庫」這種資料完整性問題，一併放進
    --summary-json 的 warnings 欄位、進而出現在排程通知的「資料異常」提示裡——
    2026-08-27 全分支 review 抓到的殘留項目：舊版這些例外只寫 log，Telegram 摘要
    看不到，會顯示「資料完整性：正常」但其實資料沒收到（見
    docs/design/plans/2026-08-26-scheduler-telegram-notifications.md 最終
    review 記錄）。"""
    try:
        init_db()
        # incremental=True：只匯「DB 缺的日期 + 最新兩天」，不再每天重讀 400+ 個 CSV
        # 把 41 萬筆原樣覆蓋回去（實測 6.69s → 0.14s，且不再隨歷史線性變慢）。
        # 缺漏自我修復的行為保留在 _incremental_csv_files() 裡，沒有弄丟。
        n = import_csv_prices(incremental=True)
        logger.info("DuckDB: 匯入行情 %d 筆", n)
        import_sector_stocks()
    except Exception as exc:
        logger.warning("DuckDB 行情匯入失敗: %s", exc)
        if warnings is not None:
            warnings.append("DuckDB 行情匯入失敗")

    try:
        # backfill_chips()：回看14個交易日、逐日逐來源(三大法人/融資融券/外資持股%)
        # 各自判斷缺不缺、只補真的缺的(已有資料的日期直接跳過，多數天真正要打API的
        # 只有0~1天)。取代原本各自「單日抓取+今日尚未發布就fallback抓前一天」的寫法：
        # 那種寫法只能補「今天」，任何一天忘記跑(機器沒開、連假、程式當掉)就會留下永久
        # 缺口，除非事後手動下--backfill-chips——2026-09-02發現margin/foreign_holdings
        # 缺口遠比institutional嚴重(近60天分別缺19天/25天)，根因就是從沒有這種每日
        # 自動回補、只能等人手動補。這裡不特判星期幾，任何一天漏跑隔天一跑就自動補齊。
        chips_written = backfill_chips(days=14)
        logger.info(
            "籌碼回補：三大法人%d／融資融券%d／外資持股%%%d 個交易日",
            chips_written["institutional"], chips_written["margin"], chips_written["foreign_holdings"],
        )
    except Exception as exc:
        logger.warning("籌碼回補失敗: %s", exc)
        if warnings is not None:
            warnings.append("籌碼資料（TWSE 三大法人/融資融券/外資持股%）回補失敗")

    try:
        # TPEx OpenAPI 沒有日期參數，只回傳當下這支 API 認定的「今天」，可能跟 trade_date 對不上
        # （例如 TPEx 還沒更新），所以用回應裡自己的 date 欄位為準，不強套 trade_date。
        # DELETE 只刪這批 TPEx stock_id，避免把上面剛寫入的 TWSE 同日資料誤刪。
        inst_tpex_df = _retry_fetch(fetch_institutional_tpex)
        if not inst_tpex_df.empty:
            resp_dates = inst_tpex_df["date"].unique().tolist()
            if len(resp_dates) > 1:
                logger.warning("TPEx 三大法人回應包含多個日期 %s，只留最新一天", resp_dates)
                inst_tpex_df = inst_tpex_df[inst_tpex_df["date"] == max(resp_dates)]
            resp_date = inst_tpex_df["date"].iloc[0]
            if resp_date != trade_date.isoformat():
                logger.info("TPEx 三大法人目前是 %s（跟預期交易日 %s 不同天，可能尚未更新）", resp_date, trade_date)
            import duckdb
            con = connect_rw("data/screener.db")
            con.execute(
                "DELETE FROM institutional WHERE date = ? AND stock_id IN (SELECT stock_id FROM inst_tpex_df)",
                [resp_date],
            )
            con.execute("INSERT INTO institutional SELECT * FROM inst_tpex_df")
            con.close()
            logger.info("TPEx 三大法人寫入 %d 筆（%s）", len(inst_tpex_df), resp_date)
    except Exception as exc:
        logger.warning("TPEx 三大法人寫入失敗: %s", exc)
        if warnings is not None:
            warnings.append("三大法人（TPEx）資料寫入失敗")

    try:
        margin_tpex_df = _retry_fetch(fetch_margin_all_tpex)
        if not margin_tpex_df.empty:
            resp_dates = margin_tpex_df["date"].unique().tolist()
            if len(resp_dates) > 1:
                logger.warning("TPEx 融資融券回應包含多個日期 %s，只留最新一天", resp_dates)
                margin_tpex_df = margin_tpex_df[margin_tpex_df["date"] == max(resp_dates)]
            resp_date = margin_tpex_df["date"].iloc[0]
            if resp_date != trade_date.isoformat():
                logger.info("TPEx 融資融券目前是 %s（跟預期交易日 %s 不同天，可能尚未更新）", resp_date, trade_date)
            import duckdb
            con = connect_rw("data/screener.db")
            con.execute(
                "DELETE FROM margin WHERE date = ? AND stock_id IN (SELECT stock_id FROM margin_tpex_df)",
                [resp_date],
            )
            con.execute("INSERT INTO margin SELECT * FROM margin_tpex_df")
            con.close()
            logger.info("TPEx 融資融券寫入 %d 筆（%s）", len(margin_tpex_df), resp_date)
    except Exception as exc:
        logger.warning("TPEx 融資融券寫入失敗: %s", exc)
        if warnings is not None:
            warnings.append("融資融券（TPEx）資料寫入失敗")

    try:
        # TPEx 沒有日期參數，只回傳「當下」的排行表；用回應自己的 date 為準，不強套 trade_date。
        # DELETE 只刪這批 TPEx stock_id，避免誤刪上面剛寫入的 TWSE 同日資料。
        fh_tpex_df = _retry_fetch(fetch_foreign_holding_tpex)
        if not fh_tpex_df.empty:
            resp_dates = fh_tpex_df["date"].unique().tolist()
            if len(resp_dates) > 1:
                logger.warning("TPEx 外資持股%% 回應包含多個日期 %s，只留最新一天", resp_dates)
                fh_tpex_df = fh_tpex_df[fh_tpex_df["date"] == max(resp_dates)]
            resp_date = fh_tpex_df["date"].iloc[0]
            import duckdb
            con = connect_rw("data/screener.db")
            con.execute(
                "DELETE FROM foreign_holdings WHERE date = ? AND stock_id IN (SELECT stock_id FROM fh_tpex_df)",
                [resp_date],
            )
            con.execute("INSERT INTO foreign_holdings SELECT * FROM fh_tpex_df")
            con.close()
            logger.info("TPEx 外資持股%% 寫入 %d 筆（%s）", len(fh_tpex_df), resp_date)
    except Exception as exc:
        logger.warning("TPEx 外資持股%% 寫入失敗: %s", exc)


_EMERGING_DB_PATH = "data/screener.db"


def _update_emerging_db(trade_date: date, warnings: list | None = None) -> None:
    """興櫃每日行情（2026-12-18 Cody，spec 2026-12-18-emerging-stocks.md）：收盤那輪抓一次全體。
    資料日期不是今天就這輪不寫（鐵律 7）；失敗只記警告，不擋其他流程。"""
    from scrapers import tpex_emerging
    from storage import emerging
    try:
        init_db()
        con = connect_rw(_EMERGING_DB_PATH)
        try:
            n = emerging.update_daily(con, trade_date, fetch=tpex_emerging.fetch_latest)
        finally:
            con.close()
    except Exception as exc:
        logger.warning("興櫃行情更新失敗（下次收盤重試）：%s", exc)
        if warnings is not None:
            warnings.append("興櫃行情更新失敗")
        return
    if n is None:
        logger.warning("興櫃 %s 的行情還沒出，這輪不寫；之後要補可跑 python main.py --backfill-emerging 1", trade_date)
    else:
        logger.info("興櫃行情 %s 寫入 %d 檔", trade_date, n)


def _emerging_watch_rows() -> dict:
    """自選股頁的興櫃行情（只讀）；DB 讀不到就回空，不擋頁面。"""
    import duckdb as _ddb
    from export.emerging_data import watchlist_rows
    from storage import emerging
    try:
        con = _ddb.connect(_EMERGING_DB_PATH, read_only=True)
    except Exception as exc:
        logger.warning("自選股頁讀不到興櫃行情：%s", exc)
        return {}
    try:
        return watchlist_rows(con, emerging.read_universe())
    except Exception as exc:
        logger.warning("自選股頁讀不到興櫃行情：%s", exc)
        return {}
    finally:
        con.close()


def _emerging_pause() -> None:
    time.sleep(random.uniform(0.3, 0.8))


def backfill_emerging(months: int = 24, today: date | None = None) -> None:
    """興櫃歷史回補（只從命令列：python main.py --backfill-emerging 24）。每檔每月一次，只寫興櫃自己的表。"""
    from scrapers import tpex_emerging
    from storage import emerging
    today = today or date.today()
    init_db()
    _, names, _ = tpex_emerging.fetch_latest()
    emerging.write_universe(names)
    # 中斷後重跑：已經有 60 天前資料的股票做過了，跳過（每檔全部月份抓完才寫，2026-12-19 回補中斷在 220/376）
    con = connect_rw(_EMERGING_DB_PATH)
    try:
        done = emerging.ids_with_data_before(con, today - timedelta(days=60))
    finally:
        con.close()
    if done:
        logger.info("興櫃回補：%d 檔已經有歷史，跳過", len(done))
    names = [(sid, name) for sid, name in names if sid not in done]
    first = (today.year * 12 + today.month - 1) - (months - 1)
    span = [(m // 12, m % 12 + 1) for m in range(first, today.year * 12 + today.month)]
    logger.info("=== 興櫃回補 %d 檔 × %d 個月（%d-%02d 起）===", len(names), len(span), *span[0])
    total = failed = 0
    skipped: list[str] = []
    for i, (sid, _) in enumerate(names, 1):
        rows, stock_failed = [], False
        for year, month in span:
            for attempt in range(3):
                try:
                    rows += tpex_emerging.fetch_month(sid, year, month)
                    break
                except Exception as exc:
                    if attempt == 2:
                        failed += 1
                        stock_failed = True
                        logger.warning("  %s %d-%02d 抓不到：%s", sid, year, month, exc)
                    _emerging_pause()
            _emerging_pause()
        if stock_failed:                # 整檔不寫：下次重跑才會再補這檔（寫一半會被當成做完而跳過，12-19 Debugger 🟡）
            skipped.append(sid)
            continue
        con = connect_rw(_EMERGING_DB_PATH)
        try:
            total += emerging.upsert(con, rows)
        finally:
            con.close()
        if i % 20 == 0 or i == len(names):
            logger.info("  [%d/%d] 累計 %d 筆，失敗 %d 個月", i, len(names), total, failed)
    logger.info("=== 興櫃回補完成：%d 筆，失敗 %d 個月 ===", total, failed)
    if skipped:
        logger.warning("興櫃回補有 %d 檔沒寫（有月份抓不到），再跑一次同樣的指令會補：%s", len(skipped), "、".join(skipped))


def _backfill_emerging_shareholder() -> None:
    """興櫃集保：TDCC 最新一週還沒有就抓一次（約 379 檔），存興櫃自己的表，不進上市櫃的 shareholder。"""
    import scrapers.shareholder as sh
    from storage import emerging
    names = emerging.read_universe()
    available = sh.get_available_dates() if names else []
    if not available:
        return
    con = connect_rw(_EMERGING_DB_PATH)
    try:
        have = emerging.shareholder_stock_ids(con, available[0])
    finally:
        con.close()
    missing = [sid for sid, _ in names if sid not in have]   # 只補這週還沒有的（上次失敗的那幾檔，12-18 Debugger 🟡3）
    if not missing:
        return
    rows = sh.fetch_shareholder_weekly(missing, date_str=available[0])
    con = connect_rw(_EMERGING_DB_PATH)
    try:
        n = emerging.save_shareholder(con, rows)
    finally:
        con.close()
    logger.info("興櫃集保 %s 寫入 %d 檔", available[0], n)


def _update_shareholder_db(realtime: bool, warnings: list | None = None) -> None:
    """集保大戶資料回補：TDCC 週更（通常週五），跟籌碼三表一樣容易「忘記跑就永久缺口」
    （2026-09-07 實測發現，缺口比籌碼還嚴重——完全沒有自動流程時曾經缺了3週）。

    只在收盤模式跑（not realtime）：_backfill_shareholder() 遇到真的缺週時單週要抓
    1036支股票、耗時20-30分鐘，放進每15分鐘一次的盤中流程會嚴重拖慢intraday節奏；
    沒有缺週時它會立刻查完DB返回，幾乎零成本，收盤模式每天跑一次不會有負擔。"""
    if realtime:
        return
    try:
        _backfill_shareholder(weeks=4)
    except Exception as exc:
        logger.warning("集保大戶資料回補失敗: %s", exc)
        if warnings is not None:
            warnings.append("集保大戶資料回補失敗")
    try:
        _backfill_emerging_shareholder()
    except Exception as exc:
        logger.warning("興櫃集保抓取失敗（下次收盤重試）：%s", exc)


def _build_run_summary(
    trade_date: date,
    realtime: bool,
    market_regime: dict | None,
    flow_watch: list,
    html_updated: bool,
    git_pushed: bool,
    started_at,
    finished_at,
    warnings: list,
    recommend: dict | None = None,
    flow_watch_missing: list | None = None,
) -> dict:
    """組出 --summary-json 要寫的執行摘要（見 docs/scheduler.md §6）。純函式、不寫檔，
    方便單元測試。盤中模式（realtime=True）不帶 flow_watch 欄位——那是收盤摘要專屬的
    純觀察內容，2026-08-26 跟 Cody 確認盤中不監控這類沒有過半勝率的內容（見 §7.1）。
    market_regime 目前只有中文 tier 字串（如「小漲」），沒有另外的英文 enum，
    market_regime/market_regime_label 兩個欄位暫時填相同值。"""
    tier = (market_regime or {}).get("tier")
    summary = {
        "status": "success",
        "mode": "intraday" if realtime else "close",
        "started_at": started_at.isoformat(),
        "finished_at": finished_at.isoformat(),
        "trade_date": trade_date.isoformat(),
        "market_regime": tier,
        "market_regime_label": tier,
        "warnings": warnings,
        "html_updated": html_updated,
        "git_pushed": git_pushed,
        "duration_seconds": round((finished_at - started_at).total_seconds()),
    }
    if not realtime:
        summary["flow_watch"] = flow_watch
        summary["flow_watch_missing"] = flow_watch_missing or []
        if recommend is not None:
            summary["recommend"] = recommend
    return summary


# git pull／push 要連網，一定要有逾時：11/03 22:00 一次 push 卡了 22 小時，排程鎖跟著不放、11/04 整天沒跑。
# stdin 關掉＋GIT_TERMINAL_PROMPT=0：要帳密時直接失敗，不會在 pythonw 底下等一個沒人看得到的提示。
GIT_NET_TIMEOUT_SEC = 120
_GIT_NET = {
    "timeout": GIT_NET_TIMEOUT_SEC,
    "stdin": subprocess.DEVNULL,
    "env": {**os.environ, "GIT_TERMINAL_PROMPT": "0"},
}


def _push_html(trade_date: date, failures: list | None = None) -> bool:
    """回傳這次是否真的把 HTML 推上遠端。任何一步失敗（沒有變動、rebase 衝突、
    網路問題、git 指令本身出錯）都算沒有推送成功，回傳 False——呼叫端（run()）靠這個
    回傳值決定 summary 的 git_pushed 欄位，不能只看「有沒有呼叫 push()」這個意圖
    （見 finding 6：silent push 失敗卻讓 Telegram 收盤訊息誤報「網站已更新」）。
    個別 git 步驟失敗時仍維持原本 swallow-and-log 的行為，只是額外多記一個
    success flag。

    failures：真的失敗（不含「沒有變動」）時把原因 append 進去，排程靠它發 Telegram
    （2026-11-04：盤中改成每輪都推，推不上去要讓 Cody 知道；index.lock 殘留也會在這裡現形）。"""
    success = True

    def _fail(reason: str) -> None:
        if failures is not None:
            failures.append(reason)
    try:
        import os
        # 推之前把頁首不是最新版的頁面（每週籌碼、歷史存檔）換新；失敗只記 log，不擋推送（2026-12-05 Cody）
        try:
            from export.page_shell import refresh_pages
            refreshed, _ = refresh_pages()
            if refreshed:
                logger.info("頁首換新 %d 頁", len(refreshed))
        except Exception as exc:
            logger.warning("頁首換新失敗：%s", exc)
        files_to_add = ["docs/index.html", "docs/chips.html"]
        if os.path.exists("docs/patterns.html"):
            files_to_add.append("docs/patterns.html")
        if os.path.exists("docs/momentum.html"):
            files_to_add.append("docs/momentum.html")
        if os.path.exists("docs/watchlist.html"):
            files_to_add.append("docs/watchlist.html")
        if os.path.exists("docs/recommend.html"):
            files_to_add.append("docs/recommend.html")
        if os.path.exists("docs/heat.html"):
            files_to_add.append("docs/heat.html")
        if os.path.exists("docs/report.html"):
            files_to_add += ["docs/report.html", "docs/reports"]
        if os.path.exists("docs/weekly.html"):
            files_to_add += ["docs/weekly.html", "docs/weekly"]
        if os.path.exists("docs/stocks"):
            files_to_add.append("docs/stocks")      # 個股籌碼 JSON（_publish_stock_chips）
        if os.path.exists("docs/settlement.json"):
            files_to_add.append("docs/settlement.json")   # 結算日行事曆（_publish_settlement_calendar）
        subprocess.run(["git", "add"] + files_to_add, check=True)
        # 只看這幾個產出檔有沒有變動（限定範圍，不受其他 staged 變更影響判斷）
        result = subprocess.run(["git", "diff", "--cached", "--quiet", "--"] + files_to_add)
        if result.returncode == 0:
            logger.info("No HTML changes to push.")
            return False
        # 只 commit 這幾個檔（明確限定範圍）——避免把當下其他 staged 的變更（例如手動
        # git add/rm 到一半的東西）一起打包 commit+push 上去
        subprocess.run(
            ["git", "commit", "-m", f"update: sector performance {trade_date.isoformat()}", "--"] + files_to_add,
            check=True,
        )
        # push 前先跟遠端同步：兩台機各自 push 會分岔，先 pull --rebase 把本機這筆接到
        # 遠端最新之後再推。--autostash 保護工作區；若 rebase 撞衝突就中止並保持乾淨，
        # 本機 commit 保留、留給人工處理，不讓自動流程卡在半完成的 rebase
        try:
            pull_rc = run_tree(["git", "pull", "--rebase", "--autostash"], **_GIT_NET).returncode
        except subprocess.TimeoutExpired:
            logger.warning("git pull 超過 %d 秒沒回應，已中止", GIT_NET_TIMEOUT_SEC)
            pull_rc = -1
        if pull_rc != 0:
            def _rebase_in_progress() -> bool:
                # worktree-safe：用 git rev-parse --git-path 取正確的 git 目錄
                for name in ("rebase-merge", "rebase-apply"):
                    p = subprocess.run(
                        ["git", "rev-parse", "--git-path", name],
                        capture_output=True, text=True,
                    )
                    if p.returncode == 0 and os.path.isdir(p.stdout.strip()):
                        return True
                return False
            if _rebase_in_progress():
                # 真的有 rebase 卡住（撞衝突）才 abort，保持工作區乾淨
                subprocess.run(["git", "rebase", "--abort"])
                logger.warning(
                    "git pull --rebase 有衝突，已中止 rebase；本機 commit 已保留，"
                    "請手動 `git pull` 解衝突後再 push。"
                )
                _fail("git pull 有衝突，已中止，要手動處理")
            else:
                # 非衝突原因失敗（無 upstream／網路斷）：沒有 rebase 可 abort
                logger.warning(
                    "git pull --rebase 失敗（可能無 upstream 或網路問題）；"
                    "本機 commit 已保留，未 push。"
                )
                _fail("git pull 失敗或逾時（網路？）")
            return False
        push = run_tree(["git", "push"], **_GIT_NET)
        if push.returncode != 0:
            raise subprocess.CalledProcessError(push.returncode, push.args)
        logger.info("Pushed to GitHub Pages.")
    except Exception as exc:
        logger.warning("Git push failed: %s", exc)
        _fail("逾時" if isinstance(exc, subprocess.TimeoutExpired) else type(exc).__name__)
        success = False
    return success


def backfill_twse(months: int = 6, workers: int = 3) -> None:
    """TWSE 逐股月別補齊（STOCK_DAY 歷史 API）+ TPEx via FinMind"""
    if not UNIVERSE_PATH.exists():
        logger.error("找不到 stock_universe.csv，請先確認資料目錄。")
        return
    universe_df = pd.read_csv(UNIVERSE_PATH, encoding="utf-8-sig", dtype={"stock_id": str})
    stock_ids = universe_df["stock_id"].tolist()
    exchange_map = dict(zip(universe_df["stock_id"], universe_df["exchange"])) if "exchange" in universe_df.columns else None
    from scrapers.chips import FINMIND_TOKEN
    logger.info("=== 逐股月別補齊（往前 %d 個月，workers=%d）===", months, workers)
    n = backfill_twse_monthly(
        stock_ids, months=months, workers=workers, clean=True,
        exchange_map=exchange_map, finmind_token=FINMIND_TOKEN,
    )
    if n > 0:
        from screener.database import reimport_db
        init_db()
        imported = reimport_db()
        logger.info("DuckDB 更新：共 %d 筆", imported)
    logger.info("=== 補齊完成，共寫入/更新 %d 日 ===", n)


def backfill_yf(months: int = 19, workers: int = 3) -> None:
    """Yahoo Finance 逐股補齊（TWSE+TPEx 都支援，不需要 token）"""
    if not UNIVERSE_PATH.exists():
        logger.error("找不到 stock_universe.csv，請先確認資料目錄。")
        return
    universe_df = pd.read_csv(UNIVERSE_PATH, encoding="utf-8-sig", dtype={"stock_id": str})
    stock_ids = universe_df["stock_id"].tolist()
    exchange_map = dict(zip(universe_df["stock_id"], universe_df["exchange"])) if "exchange" in universe_df.columns else {}
    logger.info("=== Yahoo Finance 逐股補齊（往前 %d 個月，workers=%d）===", months, workers)
    n = backfill_yfinance(stock_ids, exchange_map=exchange_map, months=months, workers=workers, clean=True)
    if n > 0:
        from screener.database import reimport_db
        init_db()
        imported = reimport_db()
        logger.info("DuckDB 更新：共 %d 筆", imported)
    logger.info("=== 補齊完成，共寫入/更新 %d 日 ===", n)


def backfill_official_cli(start: date, end: date | None = None, refetch: bool = False) -> None:
    """官方逐日全市場行情回補（實際成交價），跑完（含被擋中途停下）都重新匯入 DB。
    --refetch-close 是 start＝end、refetch=True：只重抓那一天，已是官方的檔也重抓。"""
    from scrapers.official_prices import backfill_official_prices
    from screener.database import reimport_db
    if not UNIVERSE_PATH.exists():
        logger.error("找不到 stock_universe.csv，請先確認資料目錄。")
        return
    universe_df = pd.read_csv(UNIVERSE_PATH, encoding="utf-8-sig", dtype={"stock_id": str})
    logger.info("=== 官方逐日行情回補：%s 起 ===", start.isoformat())
    _refresh_twse_events(start)
    stats = backfill_official_prices(universe_df["stock_id"].tolist(), start, end, event_refs=load_event_refs(),
                                     refetch=refetch)
    if refetch and not stats["written"]:
        logger.error("%s 沒有重抓成功，收盤檔沒有變", start)
        sys.exit(1)
    if stats["written"] or stats["holidays"]:
        init_db()
        logger.info("DuckDB 重新匯入：共 %d 筆", reimport_db())
    if stats["stopped"]:
        logger.warning("被擋停在 %s，過一段時間再跑同一行指令會接著做", stats["stopped"])


def _refresh_twse_events(start: date) -> bool:
    """抓上市除權息／減資／變更面額官方參考價進事件表；失敗只警告（回補退回前收算法），回傳是否成功。"""
    from scrapers.twse_events import update_events
    try:
        update_events(start, date.today())
        return True
    except Exception as exc:
        logger.warning("上市事件參考價抓取失敗（這次用既有事件表；沒有的退回前收算漲跌）：%s: %s",
                       type(exc).__name__, exc)
        return False


def repair_ex_rights_cli(start: date = date(2020, 1, 1)) -> None:
    """一次性修復（bug-reports 2026-10-26 🟡1）：上市事件日的漲跌改用官方參考價算，修完重新匯入 DB。
    只改 change／change_pct，不重抓行情；改之前整份備份 data/daily_prices。"""
    from scrapers.official_prices import repair_event_changes
    from screener.database import reimport_db
    logger.info("=== 上市事件日漲跌修復：%s 起 ===", start.isoformat())
    if not _refresh_twse_events(start):
        logger.error("抓不到官方事件參考價，這次不修（過一段時間再跑同一行指令）")
        return
    stats = repair_event_changes(load_event_refs())
    if stats["rows"]:
        init_db()
        logger.info("DuckDB 重新匯入：共 %d 筆", reimport_db())
    _repair_price_outliers()


def _repair_price_outliers() -> None:
    """補漏：事件表沒涵蓋、漲跌仍超過 ±10.6% 的上市日子（非新股前 5 天），用 TWT84U 開盤競價基準重算。
    （2026-10-26：8101 2024-11-19 減資恢復 +450%、2321 東訊等）"""
    import duckdb
    from scrapers.official_prices import repair_event_changes
    from scrapers.twse_events import EVENTS_PATH, fetch_outlier_bases, load_event_refs, merge_events, outlier_days
    from screener.database import reimport_db
    universe_df = pd.read_csv(UNIVERSE_PATH, encoding="utf-8-sig", dtype={"stock_id": str})
    twse_ids = set(universe_df.loc[universe_df["exchange"] == "TWSE", "stock_id"])
    con = duckdb.connect("data/screener.db", read_only=True)
    try:
        prices = con.execute("SELECT stock_id, CAST(date AS VARCHAR) AS date, change_pct FROM daily_prices").df()
    finally:
        con.close()
    targets = outlier_days(prices, twse_ids, set(load_event_refs()))
    logger.info("事件表外的上市大漲跌：%d 列，查 TWT84U 開盤競價基準", len(targets))
    if not targets:
        return
    try:
        rows = fetch_outlier_bases(targets)
    except Exception as exc:
        logger.warning("TWT84U 抓取失敗，這批先不補（重跑同一行指令會再試）：%s: %s", type(exc).__name__, exc)
        return
    merge_events(rows, EVENTS_PATH)
    stats = repair_event_changes({(r["date"], r["stock_id"]): r["base"] for r in rows})
    if stats["rows"]:
        init_db()
        logger.info("DuckDB 重新匯入：共 %d 筆", reimport_db())


def backtest_recommend_cli(start: str = "2025-01-01", split: str = "2026-01-01") -> None:
    """個股推薦回測（規格 §11、§12、§6 案例庫指標），結果印到 log。唯讀 DB。"""
    from config import is_trading_day
    from recommend.backtest import blowup_rate, case_hits, catch_rate, report, run_trades, winner_episodes
    from recommend.data import load_panel
    from recommend.features import add_chip_features, add_price_features
    from recommend.strategies import ALL_STRATEGIES

    # 預熱：往前多載約 150 個交易日，讓 hi90／量比／籌碼視窗在 start 當天就有值；訊號只取 start 之後
    warmup_start = (pd.Timestamp(start) - pd.Timedelta(days=220)).date().isoformat()
    feats = add_chip_features(add_price_features(load_panel(start=warmup_start)))
    bad_days = [d for d in feats["date"].drop_duplicates() if not is_trading_day(d.date().isoformat())]
    end = feats["date"].max() - pd.offsets.BDay(30)
    eps = winner_episodes(feats, start=start, end=str(end.date()))
    # 加權季線下不推薦（13.18）：回測跟上線一樣濾掉；加權抓不到就報錯，不退回成不濾的結果（鐵律 7）
    from recommend.regime import below_ma_dates, drop_paused
    last = feats["date"].max().date()
    months = (last.year - int(warmup_start[:4])) * 12 + last.month - int(warmup_start[5:7]) + 1
    paused = below_ma_dates(fetch_taiex_history(last, months=months, pause=1.5))
    for strat in ALL_STRATEGIES:
        sig = strat.scan(feats)
        sig = sig[sig["date"] >= pd.Timestamp(start)]
        n_all = len(sig)
        sig = drop_paused(sig, paused)
        logger.info("%s：加權季線下濾掉 %d 筆訊號", strat.name, n_all - len(sig))
        r = report(run_trades(feats, sig, exclude_dates=bad_days), split_date=split)
        logger.info("=== %s：訊號 %d、已出場 %d、交易日 %d ===", strat.name, len(sig), r["n"], r["days"])
        logger.info("每筆 %.2fR｜勝率 %.0f%%｜賺賠比 %.2f｜PF %.2f｜前5%%占 %.0f%%｜單日最大占 %.0f%%｜最差10%% %.1f%%｜最多連虧 %d",
                    r["mean_r"], r["win_rate"] * 100, r["payoff"], r["pf"], r["top5_share"] * 100,
                    r["max_day_share"] * 100, r["worst10_mean"] * 100, r["max_consec_losses"])
        logger.info("樣本內 %s｜樣本外 %s", r["in_sample"], r["out_sample"])
        logger.info("分型態\n%s", r["by_type"].round(3).to_string(index=False))
        logger.info("按月\n%s", r["by_month"].round(3).to_string(index=False))
        logger.info("飆股抓到率 %.0f%%（%d 段）｜踩雷率 %.1f%%｜必考題 %s",
                    catch_rate(eps, sig, feats) * 100, len(eps), blowup_rate(sig, feats, bad_days) * 100, case_hits(sig))


def backfill_chips_cli(days: int = 14) -> None:
    """補齊過去 N 個日曆天內的三大法人/融資融券/外資持股%（上市 TWSE ＋ 上櫃 TPEx 官網報表）"""
    logger.info("=== 籌碼資料補齊（往前 %d 個日曆天）===", days)
    n = backfill_chips(days=days)
    logger.info(
        "=== 籌碼補齊完成：三大法人%d／融資融券%d／外資持股%%%d 個交易日 ===",
        n["institutional"], n["margin"], n["foreign_holdings"],
    )


def _update_shareholder() -> None:
    """抓 TDCC 集保持股分散表最新週，計算大戶持倉比例與週變化並存入 DB。"""
    from scrapers.shareholder import fetch_shareholder_weekly, save_to_db as sh_save
    init_db()
    stock_ids = pd.read_csv(UNIVERSE_PATH, dtype=str)["stock_id"].tolist()
    logger.info("=== 集保持股分散表更新（%d 支股票）===", len(stock_ids))
    rows = fetch_shareholder_weekly(stock_ids)
    n = sh_save(rows)
    logger.info("=== 集保更新完成，寫入 %d 筆 ===", n)


def _update_insider_holdings(stock_ids: list | None = None, month: date | None = None) -> None:
    """抓公開資訊觀測站內部人持股（公司派/大股東），計算月變化並存入 DB。
    stock_ids 沒給就是整個股票池；month 給定就抓那一期（補缺用），沒給就抓各股最新一期。"""
    from scrapers.insider_holdings import fetch_insider_holdings_monthly, save_to_db as ih_save
    init_db()
    from scrapers.insider_holdings import BATCH_SIZE
    if stock_ids is None:
        stock_ids = pd.read_csv(UNIVERSE_PATH, dtype=str)["stock_id"].tolist()
    logger.info("=== 內部人持股更新（%d 支股票）===", len(stock_ids))
    n, blocked_ids = 0, []
    for start in range(0, len(stock_ids), BATCH_SIZE):       # 每批抓完就存：排程逾時被砍也不會全丟
        rows, blocked = fetch_insider_holdings_monthly(stock_ids[start:start + BATCH_SIZE], month=month)
        n += ih_save(rows)
        blocked_ids += blocked
    logger.info("=== 內部人持股更新完成，寫入 %d 筆 ===", n)
    if blocked_ids:
        logger.warning(
            "=== %d 支股票被 MOPS 限流擋掉（非真正查無資料），建議稍後重跑補齊，"
            "不要當成這批股票沒有內部人持股 ===",
            len(blocked_ids),
        )


def _update_fundamentals() -> None:
    """抓 TWSE／TPEx 官方最新月營收與季報並存入 DuckDB。"""
    from scrapers.fundamentals import (
        fetch_monthly_revenue,
        fetch_financial_facts,
        save_official_fundamentals,
    )

    init_db()
    totals = {"monthly": 0, "facts": 0}
    for exchange in ("TWSE", "TPEx"):
        logger.info("=== %s 官方基本面更新 ===", exchange)
        monthly_rows = fetch_monthly_revenue(exchange)
        fact_rows = fetch_financial_facts(exchange)
        monthly_count, fact_count = save_official_fundamentals(monthly_rows, fact_rows)
        totals["monthly"] += monthly_count
        totals["facts"] += fact_count
        logger.info(
            "%s 官方基本面寫入：月營收 %d 筆、財報 facts %d 筆",
            exchange, monthly_count, fact_count,
        )
    logger.info(
        "=== 官方基本面更新完成：月營收 %d 筆、財報 facts %d 筆 ===",
        totals["monthly"], totals["facts"],
    )


RECOMMEND_PAYLOAD_PATH = Path("data/recommend_payload.json")


def _drop_today_partial(health: dict, today: date) -> dict | None:
    """盤中今天還在交易、本來就還沒抓齊：「只抓到一部分：今天」不進通知（2026-12-06 Cody；
    12/02～12/04 每天早上前幾輪都有，會變成每個交易日早上一則盤中異常）。其他問題都沒有就回 None。"""
    partial = [(d, n) for d, n in health.get("partial") or [] if d != today]
    if not (health.get("gaps") or health.get("stale") or partial or not health.get("latest")):
        return None
    return {**health, "partial": partial}


def _price_health_warning(health: dict) -> str:
    """行情體檢結果 → Telegram 警告一句（缺哪幾天、落後幾天、哪幾天只抓到一部分）。"""
    parts = []
    if health.get("missing"):
        parts.append("缺 " + "、".join(d.strftime("%m/%d") for d in health["missing"]))
    elif health.get("gaps"):
        parts.append(f"{len(health['gaps'])} 處缺漏")
    if health.get("stale"):
        parts.append(f"最新只到 {health['latest']:%m/%d}，落後 {len(health['stale'])} 個交易日")
    if health.get("partial"):
        parts.append("只抓到一部分：" + "、".join(d.strftime("%m/%d") for d, _ in health["partial"]))
    if not health.get("latest"):
        parts.append("近期完全沒有行情")
    return "行情資料" + "；".join(parts) + "，近N日指標會不準或顯示無資料，需回補"


def _latest_heat() -> dict | None:
    """最近一次推薦發布時算的族群熱度（族群 Top 10 卡片預設依它排序；收盤 15:00 時是前一個訊號日的）。"""
    try:
        return json.loads(RECOMMEND_PAYLOAD_PATH.read_text(encoding="utf-8")).get("heat")
    except Exception:
        return None


def _taiex_history(day: date, months: int = 5, **options) -> list | None:
    """到 day 為止的加權收盤（由舊到新）；抓不到回 None。"""
    try:
        # months 是含當月的日曆月：4 個月在過年後的月初湊不滿 60 筆（2025-04-08 只有 59 筆），5 個月歷史最少 72 筆
        return [r for r in fetch_taiex_history(day, months=months, **options) if str(r["date"])[:10] <= day.isoformat()]
    except Exception as exc:
        logger.warning("加權指數抓取失敗：%s", exc)
        return None


def _taiex_has_day(hist: list | None, day: date) -> bool:
    """加權歷史有訊號日那天才能判斷季線；沒有就等下一輪（鐵律 7，2026-12-08 Cody：沒有數據就等，不要拿舊的）。"""
    return bool(hist) and any(str(r["date"])[:10] == day.isoformat() for r in hist)


def _paused_dates(hist: list) -> frozenset:
    """加權在季線下的日子：推薦暫停新倉（recommend.regime，2026-12-08 Cody）。呼叫端先用 _taiex_has_day 確認有資料。"""
    from recommend.regime import below_ma_dates
    return frozenset(below_ma_dates(hist))


def _taiex_vs_ma20(day: date, hist: list | None = None) -> dict:
    """推薦頁頁首的加權指數 vs MA20（收盤流程不再跑推薦，這裡自己抓；失敗就留空）。hist：已抓好的 _taiex_history。"""
    try:
        if hist is None:
            hist = _taiex_history(day) or []
        if len(hist) < 20:
            return {}
        closes = [r["close"] for r in hist[-20:]]
        ma20 = sum(closes) / 20
        ma60 = sum(r["close"] for r in hist[-60:]) / 60 if len(hist) >= 60 else None
        return {"taiex_above_ma20": closes[-1] > ma20, "taiex_ma20_gap": closes[-1] / ma20 - 1, "taiex_close": closes[-1],
                "taiex_above_ma60": None if ma60 is None else closes[-1] > ma60,
                "taiex_ma60_gap": None if ma60 is None else closes[-1] / ma60 - 1,
                "taiex_change": hist[-1].get("change"), "taiex_change_pct": hist[-1].get("change_pct")}
    except Exception as exc:
        logger.warning("推薦頁加權指數 MA20 抓取失敗（頁首顯示 —）：%s", exc)
        return {}


def publish_recommend(push: bool = True, summary_path: str | None = None) -> dict:
    """個股推薦發布（2026-10-27 Cody：「時間一定要對齊」）：收盤 15:00 當天籌碼還沒公布，回測卻用當天籌碼，
    所以推薦不在收盤出；排程每天 20:00＋平日 08:00 跑這裡：補籌碼、補集保，訊號日 D（最新行情日）的資料
    到齊（recommend.publish.missing_inputs 為空）才跑推薦、寫成績單、產頁面、push。
    - 第一次發布 D → first=True（排程發完整推薦訊息）
    - D 已發布過、但輸入變了（舊版收盤推薦沒有 inputs_complete，或集保更新）→ 重跑，added／withdrawn 給排程發更新
    - D 已用完整資料發布過、沒有新資料 → 什麼都不做
    - 2026-11-01 Cody：下一個交易日前一晚 23:45 資料還沒齊 → 用已到資料發「暫定」（payload["missing"]），之後缺項有變再更新
    回傳（也寫進 summary_path）{"mode", "updated", "first", "added", "withdrawn", "waiting", "recommend"}。"""
    from config import is_trading_day
    from recommend.publish import latest_price_date, missing_inputs, past_deadline, shareholder_asof
    out = {"mode": "publish", "updated": False, "first": False, "added": [], "withdrawn": [], "waiting": [],
           "recommend": None}
    stock_chips_ready = False      # 個股籌碼 JSON 只在當天籌碼到齊（或過了發布期限）才重產，一晚約一次（2026-12-01 Cody：控制 git 增長）
    chips_day = None
    try:
        _save_futures_snapshot()
        ids = pd.read_csv(UNIVERSE_PATH, dtype=str, encoding="utf-8-sig")["stock_id"].tolist()
        _update_chips_db(date.today(), ids)
        _backfill_shareholder(weeks=2)
        _refresh_twse_events(date.today() - timedelta(days=40))   # 新的除權息／減資事件 → 還原價（失敗只警告）
        day = latest_price_date()
        prev = json.loads(RECOMMEND_PAYLOAD_PATH.read_text(encoding="utf-8")) if RECOMMEND_PAYLOAD_PATH.exists() else None
        same_day = prev is not None and prev.get("trade_date") == day.isoformat()
        waiting = missing_inputs(day, is_trading_day)
        stock_chips_ready = not waiting or past_deadline(datetime.now(), day, is_trading_day)
        chips_day = day
        if not _ensure_official_close(day):     # 過了發布期限也等，不用盤中報價發推薦（鐵律 7）
            out["waiting"] = [*waiting, "官方收盤"]
            out["price_blocked"] = past_deadline(datetime.now(), day, is_trading_day)     # 該發了還沒有收盤 → Telegram
            stock_chips_ready = False
        elif waiting and not past_deadline(datetime.now(), day, is_trading_day):
            logger.info("個股推薦 %s 還在等資料：%s（下次排程再試）", day, "、".join(waiting))
            out["waiting"] = waiting
        elif waiting and same_day and prev.get("missing") == waiting:
            logger.info("個股推薦 %s 已發布暫定版、缺項沒變（%s），跳過", day, "、".join(waiting))
            out["waiting"] = waiting
        elif (not waiting and same_day and prev.get("inputs_complete") and prev.get("shareholder_date") == shareholder_asof(day)
              and (_weekly_done(prev, day) or past_deadline(datetime.now(), day, is_trading_day))):
            logger.info("個股推薦 %s 已用完整資料發布過、沒有新資料，跳過", day)
        else:
            hist = _taiex_history(day)
            if _taiex_has_day(hist, day):
                out = _run_and_publish(day, prev if same_day else None, push, waiting, hist)
            else:      # 季線判斷要當天加權；沒有就等，過了發布期限也等（鐵律 7）
                logger.warning("個股推薦 %s 還沒有當天加權指數，這輪不發（下次排程再試）", day)
                out["waiting"] = [*waiting, "加權指數"]
    finally:
        weekly_failures: list = []
        out["weekly_chips"] = _sync_weekly(push, weekly_failures)
        # 籌碼資料有新的（個股籌碼 JSON 真的重寫了）才重產籌碼分析頁，兩樣一起 push 一次（2026-12-01 Cody）
        if stock_chips_ready:     # 17:00 那輪富邦可能還沒有當天分點，晚上重抓當天那段（失敗只記 log）
            _update_branch_ranges(False, refresh_latest=True)
        if stock_chips_ready and _publish_stock_chips(push=False):
            _rebuild_chips_page(chips_day)
            if push:
                _push_html(date.today(), weekly_failures)
        if weekly_failures:
            out["push_failed"] = "、".join([r for r in (out.get("push_failed"), *weekly_failures) if r])
        if summary_path:
            Path(summary_path).parent.mkdir(parents=True, exist_ok=True)
            Path(summary_path).write_text(json.dumps(out, ensure_ascii=False, default=str), encoding="utf-8")
    return out


def _save_futures_snapshot() -> None:
    """台指期每天存一筆（OpenAPI 只給最新一天），本週籌碼算未平倉週變化要用；失敗只記 log。"""
    import recommend.weekly_chips as wc
    import scrapers.taifex as taifex
    try:
        snapshot = taifex.fetch_futures_snapshot()
        if snapshot:
            wc.save_futures_snapshot(snapshot, wc.FUTURES_PATH)
    except Exception as exc:
        logger.warning("台指期抓取失敗（下次排程再存）：%s", exc)


def _weekly_done(prev: dict, day: date, reports_dir: Path = Path("docs/reports")) -> bool:
    """集保資料日的報告要有本週籌碼、而且報告頁真的產出來才算發布完成（行情或融資晚到、報告產生失敗時下次排程重跑補上；
    過了發布期限就不再重跑，見 publish_recommend）。12/06 以前的舊版 payload 沒有 weekly_date 欄位，當時週報是單獨一頁，不重跑。"""
    if prev.get("shareholder_date") != day.isoformat() or "weekly_date" not in prev:
        return True
    return prev.get("weekly_date") == day.isoformat() and (reports_dir / f"{day.isoformat()}.html").exists()


def _index_rows(day: date) -> list:
    """加權、櫃買的當日、本週、距季線（每日報告大盤段落＋本週籌碼共用）；抓不到的那列就不放。"""
    import recommend.weekly_chips as wc
    import scrapers.taiex as taiex
    rows = []
    for name, fetch in (("加權", fetch_taiex_history), ("櫃買", taiex.fetch_tpex_index_history)):
        try:
            row = wc.index_row(name, fetch(day, months=5), day.isoformat())
        except Exception as exc:
            logger.warning("%s指數抓取失敗（報告不放這列）：%s", name, exc)
            row = None
        if row:
            rows.append(row)
    return rows


def _build_weekly(day: date, payload: dict, final: bool = False) -> dict | None:
    """集保資料日的本週籌碼（2026-12-06 Cody：併進那天的每日報告）。行情或融資還沒到齊回 None，下次排程重跑。
    指數抓不到也先等下次（不然那一週的指數永遠是空的）；final＝過了發布期限，有什麼做什麼。"""
    import recommend.weekly_chips as wc
    d = day.isoformat()
    try:
        if not wc.inputs_ready(d):
            logger.info("本週籌碼 %s：行情或融資還沒到齊，下次排程再做", d)
            return None
        if not payload.get("indices") and not final:
            logger.info("本週籌碼 %s：指數沒抓到，下次排程再做", d)
            return None
        sectors = (payload.get("heat") or {}).get("sectors") or []
        weekly = wc.build_weekly(d, payload.get("indices") or [], *wc.load_futures_rows(d, wc.FUTURES_PATH), sectors)
        wc.save_weekly(weekly, wc.WEEKLY_PATH)
        return weekly
    except Exception as exc:
        logger.error("本週籌碼 %s 產生失敗（下次排程重試）：%s", d, exc)
        return None


def _latest_weekly_date(day: date) -> str | None:
    """週一～四報告「最新週報 →」連的日期：最新一份做出本週籌碼的報告日（data/weekly_chips.json），不晚於 day。
    不用集保資料日：集保資料日不是交易日（2026-02-13）那週沒有那天的報告，會連到 404（2026-12-06 Debugger 🟡）。"""
    import recommend.weekly_chips as wc
    try:
        w = wc.latest_weekly(wc.WEEKLY_PATH)
    except Exception as exc:
        logger.warning("讀最新本週籌碼失敗（報告不放最新週報連結）：%s", exc)
        return None
    return w["date"] if w and w["date"] <= day.isoformat() else None


def _sync_weekly(push: bool, push_failures: list | None = None) -> dict | None:
    """舊版週報那幾天的報告補連結、weekly.html 轉到最新週報（export.weekly_chips_generator.sync_weekly_links）；
    回傳還沒通知過的最新本週籌碼，給排程補發 Telegram 重點（週五報告那則已經帶了就不會到這裡）。失敗只記 log。"""
    import export.weekly_chips_generator as wg
    import recommend.weekly_chips as wc
    try:
        weekly = wc.latest_weekly(wc.WEEKLY_PATH)
        changed = wg.sync_weekly_links(Path("docs"), weekly["date"] if weekly else None)
        if changed:
            logger.info("每週籌碼連結更新 %d 頁", len(changed))
            if push:
                _push_html(date.today(), push_failures)
        if weekly and wc.notified_date(wc.NOTIFIED_PATH) != weekly["date"]:
            return weekly
    except Exception as exc:
        logger.error("每週籌碼連結更新失敗：%s", exc)
    return None


BRANCH_MAX_REQUESTS = 400          # 一輪最多打富邦幾次（55 檔 × 3 段 ≈ 165；第一天全新也夠）
BRANCH_MAX_CONSECUTIVE_FAILS = 5   # 連續失敗幾次就整輪停（富邦掛了，不要每檔等 20 秒逾時）
# 17:00 收盤那輪抓的時候，富邦不一定有當天分點（Debugger 🟡1）：迄日＝最新交易日的「拉回＋反彈」那段，
# 在晚上推薦那輪（refresh_latest）重抓一次——上次抓的時間早於當天這個鐘點才重抓（Cody 2026-12-07）。
BRANCH_REFRESH_HOUR = 19
BRANCH_DB_PATH = "data/screener.db"   # 呼叫當下才讀：tests/conftest.py 會導到 tmp，測試不能碰真的 DB
NIGONG_DB_PATH = "data/screener.db"   # 逆轟持有追蹤（同上，測試導到 tmp）


def _nigong_positions(day: str) -> tuple[dict, dict | None]:
    """逆轟持有追蹤：(持有中／今天出場的部位, 實盤成績)。讀不到就回空的，頁面照常產生。"""
    from recommend.nigong_track import STRATEGY, positions
    from recommend.scorecard import ensure_table, summary
    try:
        con = connect_rw(NIGONG_DB_PATH)
        try:
            ensure_table(con)
            from screener.signals import _load_universe_map
            names = _load_universe_map()
            pos = {sid: {**p, "stock_name": names.get(str(sid), {}).get("stock_name", "")}   # 不在掃描結果的也有股名
                   for sid, p in positions(con, day).items()}
            return pos, summary(con, STRATEGY)
        finally:
            con.close()
    except Exception as exc:
        logger.warning("逆轟持有追蹤讀取失敗：%s", exc)
        return {}, None


def _nigong_record(decision_table: list, day: str, positions: dict) -> int:
    """收盤那輪把進場候選記進成績單（持有中／等進場的不重複記）。"""
    from recommend.nigong_track import record_candidates
    held = {sid for sid, p in positions.items() if p.get("state") in ("持有中", "等進場")}
    con = connect_rw(NIGONG_DB_PATH)
    try:
        return record_candidates(con, decision_table, day, held)
    finally:
        con.close()


def _branch_period_needed(con, sid: str, period: str, start, end, latest, refresh_latest: bool) -> bool:
    from storage import branch_ranges as br
    if not br.has_range(con, sid, start, end):
        return True
    if not (refresh_latest and period == "after" and end == latest):
        return False
    return br.fetched_at(con, sid, start, end) < datetime.combine(end, datetime.min.time()).replace(
        hour=BRANCH_REFRESH_HOUR)


def _branch_todo(db_path: str, refresh_latest: bool = False) -> tuple[int, list]:
    """強勢股的三段區間裡要抓的 → (強勢股檔數, [(股號, [(段, 起, 迄), ...]), ...])：沒抓過的，加上
    refresh_latest 時當天傍晚前抓的「拉回＋反彈」。只開一下連線就關，抓富邦的幾分鐘不佔 DB（Telegram 查股也要用）。"""
    from processors.branch_exit import PERIODS, find_swing
    from storage import branch_ranges as br
    con = connect_rw(db_path)
    try:
        br.ensure_table(con)
        px = con.execute("SELECT stock_id, date, high, low, close, volume FROM daily_prices "
                         "WHERE date >= (SELECT max(date) FROM daily_prices) - INTERVAL 260 DAY").df()
        px["date"] = pd.to_datetime(px["date"]).dt.date
        latest = px["date"].max()
        stocks, todo = 0, []
        for sid, g in px.groupby("stock_id"):
            swing = find_swing(g)
            if swing is None:
                continue
            stocks += 1
            need = [(p, *swing["periods"][p]) for p in PERIODS
                    if _branch_period_needed(con, sid, p, *swing["periods"][p], latest, refresh_latest)]
            if need:
                todo.append((sid, need))
        return stocks, todo
    finally:
        con.close()


def _save_branch_range(db_path: str, sid: str, start, end, rows: list) -> None:
    from storage import branch_ranges as br
    con = connect_rw(db_path)
    try:
        br.save_range(con, sid, start, end, rows, datetime.now())
    finally:
        con.close()


def _close_exit_alerts(fresh_after, trade_date, universe):
    if not fresh_after:
        return []
    try:
        from notifications.exit_alerts import collect
        return collect(BRANCH_DB_PATH, fresh_after, trade_date, universe)
    except Exception:
        logger.exception("分點離場提醒略過，本輪收盤摘要照常發送")
        return []


def _branch_gap_days(db_path: str) -> int:
    """上次抓到的分點到今天之間，漏了幾個交易日（富邦停過）。沒抓過算 0。"""
    con = connect_rw(db_path)
    try:
        return con.execute("SELECT count(DISTINCT date) FROM daily_prices WHERE date > (SELECT max(end_date) FROM branch_ranges) "
                           "AND date < (SELECT max(date) FROM daily_prices)").fetchone()[0]
    finally:
        con.close()


def _update_branch_ranges(realtime: bool, db_path: str | None = None,
                          max_requests: int = BRANCH_MAX_REQUESTS, refresh_latest: bool = False,
                          fresh_after: set | None = None, warnings: list | None = None) -> dict:
    """強勢股分點（規格 docs/design/specs/2026-12-07-branch-exit.md §7）：收盤那輪補抓缺的富邦區間，
    存 branch_ranges；晚上推薦那輪 refresh_latest=True，重抓當天的「拉回＋反彈」。
    某檔一段失敗就換下一檔（不重試）；連續失敗太多次整輪停。
    失敗不影響頁面與推薦；有給 warnings（收盤那輪）就放進 Telegram 的資料異常，
    免得把「沒收到離場提醒」當成「沒有離場」。回傳 {"stocks", "fetched", "failed"}。"""
    out = {"stocks": 0, "fetched": 0, "failed": 0}
    reason, todo, complete, gap = "", [], 0, 0
    if realtime:
        return out
    db_path = db_path or BRANCH_DB_PATH
    from scrapers.fubon_branch import FubonFetchError, FubonLayoutError, fetch_range
    try:
        out["stocks"], todo = _branch_todo(db_path, refresh_latest)
        gap = _branch_gap_days(db_path)
        streak = 0
        for sid, need in todo:
            for period, start, end in need:
                if out["fetched"] + out["failed"] >= max_requests:
                    logger.warning("分點：這輪已打 %d 次富邦，剩下的下次收盤再抓", max_requests)
                    return out
                try:
                    rows = fetch_range(sid, start, end)
                except (FubonFetchError, FubonLayoutError) as exc:
                    out["failed"] += 1
                    streak += 1
                    reason = f"{type(exc).__name__}：{exc}"
                    logger.warning("分點 %s %s 抓不到：%s", sid, period, exc)
                    if streak >= BRANCH_MAX_CONSECUTIVE_FAILS:
                        logger.error("分點：富邦連續 %d 次失敗，這輪停止（下次收盤再試）", streak)
                        return out
                    break                                    # 規格 §7：該檔這次失敗，換下一檔
                streak = 0
                _save_branch_range(db_path, sid, start, end, rows)
                out["fetched"] += 1
                if fresh_after is not None and period == "after" and rows:
                    fresh_after.add(sid)
            else:
                complete += 1
    except Exception as exc:
        reason = f"{type(exc).__name__}：{exc}"
        out["failed"] += 1
        logger.error("分點更新失敗（下次收盤重試）：%s", exc)
    finally:
        if reason and warnings is not None:
            scope = f"有 {len(todo) - complete} 檔" if out["fetched"] else "全部"     # 提早停手、沒試到的也算
            warnings.append(f"分點資料{scope}抓不到，今天沒收到離場提醒不代表沒有離場（{reason[:120]}）")
        if gap and out["fetched"] and warnings is not None:
            warnings.append(f"分點資料恢復，之前漏了 {gap} 個交易日，那幾天的離場提醒有些不會補發")
        logger.info("分點：強勢股 %d 檔，新抓 %d 段、失敗 %d 段", out["stocks"], out["fetched"], out["failed"])
    return out


def _publish_stock_chips(push: bool, push_failures: list | None = None, **publish_options) -> bool:
    """個股籌碼 JSON（2026-11-30 Cody，規格 docs/design/specs/2026-11-27-stock-chips.md）：
    收盤那輪產一次（push 交給 run() 那次），推薦發布那幾輪等當晚籌碼到齊再產一次。
    資料日期沒變就跳過；失敗只記 log，不影響頁面與推薦。回傳這次有沒有寫檔。"""
    import export.emerging_data as emerging_data
    import export.stock_chips_data as stock_chips_data
    written = False
    # Kell 大盤紅燈要週線，至少一年；真的要重產時才抓，一個月停一下避免被 TWSE 擋
    publish_options.setdefault("market_history", lambda day: _taiex_history(day, months=14, pause=1.5))
    try:
        written = stock_chips_data.publish(**publish_options)
    except Exception as exc:
        logger.error("個股籌碼 JSON 產生失敗（下次排程重試）：%s", exc)
    try:                                    # 興櫃（2026-12-18）：上市櫃失敗也照樣產
        written = emerging_data.publish() or written
    except Exception as exc:
        logger.error("興櫃個股 JSON 產生失敗（下次排程重試）：%s", exc)
    if written:
        logger.info("個股籌碼 JSON 已更新 → docs/stocks/")
        if push:
            _push_html(date.today(), push_failures)
    return written


def _publish_settlement_calendar() -> bool:
    """結算日行事曆（2026-12-16 Cody，規格 docs/design/specs/2026-12-16-settlement-calendar.md）。
    證交所休市日或 MSCI 抓不到：這輪不更新、記 log，保留上一版（鐵律 7）。回傳有沒有寫檔。"""
    from export.settlement_data import publish
    from scrapers.market_calendar import fetch_msci_review_dates, fetch_twse_holidays
    try:
        written = publish(date.today(), fetch_twse_holidays, fetch_msci_review_dates)
    except Exception as exc:
        logger.warning("結算日行事曆這輪沒更新（下次排程重試）：%s", exc)
        return False
    if written:
        logger.info("結算日行事曆已更新 → docs/settlement.json")
    return written


def _new_ids(payload: dict) -> set:
    return {c["stock_id"] for g in payload.get("new") or [] for c in g["cards"]}


def _build_report(payload: dict, weekly: dict | None = None) -> dict | None:
    """每日報告失敗不能擋住推薦發布：記 log，Telegram 退回舊版推薦訊息。weekly＝集保資料日的本週籌碼。"""
    from recommend.report import build_report, chips_summary
    try:
        report = {**build_report(payload, chips_summary(payload["trade_date"], payload.get("missing"))), "weekly": weekly}
        generate_report_html(report)
        return report
    except Exception as exc:
        logger.error("每日報告產生失敗：%s", exc)
        return None


def _run_and_publish(day: date, prev: dict | None, push: bool, missing: list | None, hist: list) -> dict:
    """prev＝同一訊號日先前發布的版本（沒有就是第一次發布）；missing＝暫定發布時缺的資料；
    hist＝已確認含訊號日的加權歷史（_taiex_has_day）。"""
    from recommend.daily import run_daily
    prev_new = [c for g in prev.get("new") or [] for c in g["cards"]] if prev else None
    payload = run_daily(day=day.isoformat(), prev_new=prev_new, paused_dates=_paused_dates(hist))
    payload["inputs_complete"] = not missing
    payload["missing"] = missing or []
    from recommend.cards import mark_platform_cards
    mark_platform_cards(payload.get("new") or [], day, hist)
    payload.update(_taiex_vs_ma20(day, hist))
    try:
        from recommend.market import market_margin_ratio
        payload["margin_ratio"] = market_margin_ratio(day)          # 大盤融資維持率(估)，只顯示（2026-11-03）
    except Exception as exc:
        logger.warning("大盤融資維持率計算失敗（頁面不顯示）：%s", exc)
        payload["margin_ratio"] = None
    payload["indices"] = _index_rows(day)
    if payload.get("shareholder_date") == day.isoformat():
        from config import is_trading_day
        from recommend.publish import past_deadline
        weekly = _build_weekly(day, payload, final=past_deadline(datetime.now(), day, is_trading_day))
    else:
        weekly = None
    payload["weekly_date"] = weekly["date"] if weekly else None
    payload["latest_weekly"] = _latest_weekly_date(day)
    added = sorted(_new_ids(payload) - _new_ids(prev)) if prev else []
    payload["update_added"] = added
    # 前一版沒有 inputs_complete＝舊流程（收盤 15:00、籌碼晚一天）出的，Cody 沒看過完整版 → 當第一次發完整訊息（2026-10-27）
    first = prev is None or not (prev.get("inputs_complete") or prev.get("missing"))
    withdrawn = payload.get("withdrawn") or []
    RECOMMEND_PAYLOAD_PATH.parent.mkdir(parents=True, exist_ok=True)
    RECOMMEND_PAYLOAD_PATH.write_text(json.dumps(payload, ensure_ascii=False, default=str), encoding="utf-8")
    generate_recommend_html(payload)
    if payload.get("heat"):
        generate_heat_html(payload["heat"])                 # 舊網址 heat.html 只剩轉址
        patch_index_heat(payload["heat"])   # 族群績效頁最上方的熱度與漲幅表（同一份熱度資料）
    payload["report"] = _build_report(payload, weekly)
    logger.info("個股推薦 %s 發布（%s）：新訊號 %d 檔、有效中 %d、失效 %d；比前一版多 %s、撤回 %s",
                day, "第一次" if first else "資料更新", sum(g["count"] for g in payload["new"]),
                len(payload["active"]), len(payload["invalid"]), added or "無", [w["stock_id"] for w in withdrawn] or "無")
    push_failures: list = []
    pushed = _push_html(day, push_failures) if push else False
    return {"mode": "publish", "updated": True, "first": first, "added": added, "withdrawn": withdrawn,
            "waiting": missing or [], "recommend": payload, "git_pushed": pushed,
            "push_failed": "、".join(push_failures) or None}   # preopen 推不上去也要通知（11/03 出事的就是這條）


FUNDAMENTALS_STAMP_PATH = Path("data/fundamentals_last_update.txt")


def _update_fundamentals_db(realtime: bool, warnings: list | None = None) -> None:
    """官方月營收/季報：TWSE/TPEx bulk API(兩個交易所各一次官方彙總呼叫，不是逐股)，
    成本低，收盤模式每天跑一次沒負擔，直接更新到「目前最新」，不需要額外的月度/
    季度gate（2026-09-07比照集保大戶接進每日流程，同一批問題：忘記手動跑就永久缺口）。
    2026-10-27 Cody：一天只抓一次——同一天手動重跑 main.py 每次多花約 27 秒抓一樣的資料；
    當天成功過就跳過（data/fundamentals_last_update.txt），強制重抓用 --update-fundamentals。"""
    if realtime:
        return
    today = date.today().isoformat()
    try:
        if FUNDAMENTALS_STAMP_PATH.exists() and FUNDAMENTALS_STAMP_PATH.read_text(encoding="utf-8").strip() == today:
            logger.info("官方基本面今天（%s）已更新過，跳過", today)
            return
        _update_fundamentals()
        FUNDAMENTALS_STAMP_PATH.parent.mkdir(parents=True, exist_ok=True)
        FUNDAMENTALS_STAMP_PATH.write_text(today, encoding="utf-8")
    except Exception as exc:
        logger.warning("官方基本面更新失敗: %s", exc)
        if warnings is not None:
            warnings.append("官方基本面（月營收/季報）更新失敗")


def _insider_missing_ids(month: date) -> tuple[list, int]:
    """股票池裡 month 那一期還沒有董監持股資料的股號，以及已有的檔數。"""
    from screener.database import get_conn
    ids = pd.read_csv(UNIVERSE_PATH, dtype=str)["stock_id"].tolist()
    con = get_conn()
    have = {r[0] for r in con.execute(
        "SELECT DISTINCT stock_id FROM insider_holdings WHERE report_date = ?", [month]).fetchall()}
    return [sid for sid in ids if sid not in have], len(have & set(ids))


def _update_insider_holdings_db(realtime: bool, warnings: list | None = None, today: date | None = None,
                                force: bool = False) -> None:
    """董監持股：MOPS逐股查詢(1036支×1秒delay起跳，17～38 分鐘，還容易被限流擋掉)，資料是月更。
    「該到齊的月份」（過了 15 號申報期限是上個月，沒過是上上個月）在股票池的 90% 以上就跳過，
    不夠才只補那個月缺的股票（指定月份查詢）。
    2026-12-01 改：舊 gate 只看 MAX(report_date) 是不是上個月，11 月初只有 17 家先報了 10 月，
    之後整個 11 月都「已有資料，跳過」，10 月一直缺 1000 多檔。force：手動指令，不管比例照樣補缺。"""
    from scrapers.insider_holdings import MAX_PER_RUN, is_complete, target_month
    if realtime:
        return
    month = target_month(today or date.today())
    missing = None
    try:
        missing, have = _insider_missing_ids(month)
        if not force and is_complete(have, have + len(missing)):
            logger.info("董監持股 %s 已到齊（%d 檔），跳過", month.strftime("%Y-%m"), have)
            return
        logger.info("董監持股 %s 只有 %d 檔，缺 %d 檔", month.strftime("%Y-%m"), have, len(missing))
    except Exception as exc:
        logger.warning("董監持股到齊檢查失敗，改從股票池開頭抓 %s: %s", month.strftime("%Y-%m"), exc)
        try:
            missing = pd.read_csv(UNIVERSE_PATH, dtype=str)["stock_id"].tolist()
        except Exception as exc2:
            logger.warning("董監持股：股票池也讀不到，這輪不抓: %s", exc2)
            return
    if not force:                    # 排程每輪最多 MAX_PER_RUN 檔（收盤上限 90 分鐘）；手動指令沒有時間限制，一次補完
        missing = missing[:MAX_PER_RUN]
    try:
        _update_insider_holdings(missing, month)
    except Exception as exc:
        logger.warning("董監持股更新失敗: %s", exc)
        if warnings is not None:
            warnings.append("董監持股更新失敗")


def _backfill_fundamentals(start_year: int = 2013) -> None:
    """從 MOPS 官方來源回填 IFRS 季報與上市／上櫃月營收歷史。"""
    from scrapers.mops_xbrl import backfill_mops_xbrl
    from scrapers.mops_monthly_revenue import backfill_mops_monthly_revenue

    init_db()
    totals = backfill_mops_xbrl(start_year=start_year)
    logger.info(
        "=== MOPS XBRL 回填完成：archives %d、filings %d、raw facts %d、canonical %d；開始月營收歷史 ===",
        totals["archives"], totals["filings"], totals["raw_facts"], totals["canonical_facts"],
    )
    monthly_totals = backfill_mops_monthly_revenue(start_year=start_year)
    logger.info(
        "=== MOPS 官方基本面歷史回填完成：月營收 pages %d、versions %d、current rows %d ===",
        monthly_totals["pages"], monthly_totals["versions"], monthly_totals["current_rows"],
    )


def _generate_chips_page(trade_date: date, universe_df, meta_chips: dict, stock_chips: dict, margin_div: dict,
                         cum_data: list, meta_signals: dict, data_mode: str = "close") -> tuple[bool, list]:
    """組 docs/chips.html 的資料（法人篩選、大戶、董監）並產生頁面；回傳 (有沒有寫檔, 法人篩選結果)。
    收盤那輪（run）跟推薦發布那輪（_rebuild_chips_page，當晚籌碼到齊後）共用（2026-12-01 Cody）。"""
    try:
        inst_results = scan_institutional(trade_date.isoformat(), lookback=SCAN_LOOKBACK)
        if universe_df is not None:
            name_map = universe_df.set_index("stock_id")[["stock_name", "meta_sector"]].to_dict("index")
            # fallback: 從每日全市場名稱快取補齊 universe 以外的股票名字
            name_cache_path = Path("data/stock_names.csv")
            if name_cache_path.exists():
                try:
                    cache_df = pd.read_csv(name_cache_path, dtype=str)
                    for _, r in cache_df.iterrows():
                        if r["stock_id"] not in name_map:
                            name_map[r["stock_id"]] = {"stock_name": r["stock_name"], "meta_sector": ""}
                except Exception:
                    pass
            for row in inst_results:
                info = name_map.get(row["stock_id"], {})
                row["stock_name"] = info.get("stock_name", "")
                row["meta_sector"] = info.get("meta_sector", "")
        logger.info("法人篩選：%d 檔有籌碼資料", len(inst_results))
    except Exception as exc:
        logger.warning("法人篩選失敗: %s", exc)
        inst_results = []
    insider_rows = _load_insider_ranking_rows()
    try:
        from screener.database import get_shareholder_top
        import duckdb as _ddb
        sh_df = get_shareholder_top()
        if not sh_df.empty:
            universe = pd.read_csv(UNIVERSE_PATH, dtype=str, usecols=["stock_id", "stock_name", "meta_sector"])
            name_map = universe.set_index("stock_id")[["stock_name", "meta_sector"]].to_dict("index")

            # 價格對齊集保週期：本週/上週各自查對應日期的收盤價（不是「最新交易日」）
            _dates = pd.unique(pd.concat([sh_df["date"], sh_df["prev_date"].dropna()]))
            try:
                _con = _ddb.connect("data/screener.db", read_only=True)
                _pdf = _con.execute(
                    "SELECT stock_id, date, close FROM daily_prices WHERE date IN (SELECT UNNEST(?))",
                    [list(_dates)],
                ).fetchdf() if len(_dates) else pd.DataFrame()
                _con.close()
                _price_map = {(str(r["stock_id"]), str(r["date"])): r["close"] for _, r in _pdf.iterrows()}
            except Exception:
                _price_map = {}

            # 內部人持股（公司派/大股東）：取每支股票最新一筆月資料
            try:
                _con = _ddb.connect("data/screener.db", read_only=True)
                _ihdf = _con.execute("""
                    SELECT stock_id, company_shares, company_chg, company_pledge_pct,
                           major_holder_shares, major_holder_chg, major_holder_pledge_pct
                    FROM insider_holdings
                    QUALIFY ROW_NUMBER() OVER (PARTITION BY stock_id ORDER BY report_date DESC) = 1
                """).fetchdf()
                _con.close()
                _insider_map = {str(r["stock_id"]): r for _, r in _ihdf.iterrows()}
            except Exception:
                _insider_map = {}

            # 近5/7/10/14日累積漲跌幅：共用 get_rolling_returns()（收盤價比值法，錨最新交易日，
            # 不錨集保週期），跟 index 族群個股表用同一個算法確保兩頁「近N日」一致。
            try:
                from screener.database import get_rolling_returns
                _roll_map = get_rolling_returns((5, 7, 10, 14))
            except Exception:
                _roll_map = {}

            try:
                from screener.database import get_shareholder_trend
                _trend_map = get_shareholder_trend(weeks=5)
            except Exception:
                _trend_map = {}

            sh_rows = []
            for _, row in sh_df.iterrows():
                sid = str(row["stock_id"])
                info = name_map.get(sid, {})
                close = _price_map.get((sid, str(row["date"])))
                if close is not None and pd.isna(close):
                    close = None  # daily_prices.close 可能是 NULL→nan，洗成 None 免得 _price_cell int(nan) crash
                prev_close = _price_map.get((sid, str(row["prev_date"]))) if pd.notna(row["prev_date"]) else None
                if prev_close is not None and pd.isna(prev_close):
                    prev_close = None
                price_week_chg = (
                    round((close - prev_close) / prev_close * 100, 2)
                    if close is not None and prev_close is not None and prev_close != 0 else None
                )
                share_chg = row["share_chg"] if pd.notna(row["share_chg"]) else None
                insider = _insider_map.get(sid)
                roll = _roll_map.get(sid, {})

                sh_rows.append({
                    "stock_id":    sid,
                    "stock_name":  info.get("stock_name", ""),
                    "meta_sector": info.get("meta_sector", ""),
                    "lv12_15_pct": float(row["lv12_15_pct"]) if row["lv12_15_pct"] is not None else None,
                    "lv12_15_shares": int(row["lv12_15_shares"]) if pd.notna(row["lv12_15_shares"]) else None,
                    "share_chg":   int(share_chg) if share_chg is not None else None,
                    "week_chg":    None if pd.isna(row["week_chg"]) else float(row["week_chg"]),
                    "streak":      int(row["streak"]) if row["streak"] is not None else 0,
                    "date":        str(row["date"]),
                    "close":       float(close) if close is not None else None,
                    "change_pct":  price_week_chg,
                    "chg_5d":      roll.get(5),
                    "chg_7d":      roll.get(7),
                    "chg_10d":     roll.get(10),
                    "chg_14d":     roll.get(14),
                    "company_shares":          int(insider["company_shares"]) if insider is not None and pd.notna(insider["company_shares"]) else None,
                    "company_chg":             int(insider["company_chg"]) if insider is not None and pd.notna(insider["company_chg"]) else None,
                    "company_pledge_pct":      float(insider["company_pledge_pct"]) if insider is not None and pd.notna(insider["company_pledge_pct"]) else None,
                    "major_holder_shares":     int(insider["major_holder_shares"]) if insider is not None and pd.notna(insider["major_holder_shares"]) else None,
                    "major_holder_chg":        int(insider["major_holder_chg"]) if insider is not None and pd.notna(insider["major_holder_chg"]) else None,
                    "major_holder_pledge_pct": float(insider["major_holder_pledge_pct"]) if insider is not None and pd.notna(insider["major_holder_pledge_pct"]) else None,
                    "lv12_shares": int(row["lv12_shares"]) if pd.notna(row["lv12_shares"]) else None,
                    "lv12_pct":    float(row["lv12_pct"]) if pd.notna(row["lv12_pct"]) else None,
                    "lv12_chg":    int(row["lv12_chg"]) if pd.notna(row["lv12_chg"]) else None,
                    "lv15_shares": int(row["lv15_shares"]) if pd.notna(row["lv15_shares"]) else None,
                    "lv15_pct":    float(row["lv15_pct"]) if pd.notna(row["lv15_pct"]) else None,
                    "lv15_chg":    int(row["lv15_chg"]) if pd.notna(row["lv15_chg"]) else None,
                    "trend":       _trend_map.get(sid, []),
                })
        else:
            sh_rows = []
    except Exception as exc:
        logger.warning("大戶持倉資料載入失敗: %s", exc)
        sh_rows = []
    chips_html_written = generate_chips_html(
        trade_date, meta_chips, stock_chips,
        inst_scan=inst_results, margin_divergence=margin_div, cum_data=cum_data,
        meta_signals=meta_signals, shareholder_data=sh_rows, insider_data=insider_rows,
        data_mode=data_mode,
    )
    if chips_html_written:
        logger.info("HTML generated → docs/chips.html")
    else:
        logger.warning("docs/chips.html 沒有更新（meta_chips/stock_chips 皆為空，可能是資料源當天抓取失敗）")
    return chips_html_written, inst_results


def _rebuild_chips_page(day: date) -> bool:
    """推薦發布那輪（當晚籌碼到齊後）重產 docs/chips.html：收盤 15:00 那次用的是前一天的籌碼（2026-12-01 Cody）。
    只重算籌碼分析頁用到的資料，不動其他頁；失敗只記 log。回傳有沒有寫檔。"""
    try:
        universe_df = pd.read_csv(UNIVERSE_PATH, encoding="utf-8-sig", dtype={"stock_id": str})
        written, _ = _generate_chips_page(
            day, universe_df,
            meta_chips=calc_meta_chips_signals(universe_df), stock_chips=get_stock_chips_ranking(universe_df),
            margin_div=get_margin_divergence(universe_df), cum_data=calc_cumulative_meta(universe_df),
            meta_signals=calc_meta_signals(universe_df), data_mode="close",
        )
        return written
    except Exception as exc:
        logger.error("籌碼分析頁晚上重產失敗（下次排程重試）：%s", exc)
        return False


def _load_insider_ranking_rows(db_path: str = "data/screener.db") -> list[dict]:
    """讀取每檔最新董監持股，獨立建立排行榜資料，不依賴 TDCC 入選名單。"""
    import duckdb as _ddb

    try:
        con = _ddb.connect(db_path, read_only=True)
        insider_df = con.execute("""
            SELECT stock_id, report_date, company_shares, company_chg, company_pledge_pct,
                   major_holder_shares, major_holder_chg, major_holder_pledge_pct
            FROM insider_holdings
            QUALIFY ROW_NUMBER() OVER (PARTITION BY stock_id ORDER BY report_date DESC) = 1
        """).fetchdf()
        price_df = con.execute("""
            SELECT stock_id, close, change_pct
            FROM daily_prices
            QUALIFY ROW_NUMBER() OVER (PARTITION BY stock_id ORDER BY date DESC) = 1
        """).fetchdf()
        con.close()
    except Exception as exc:
        logger.warning("董監持股排行資料載入失敗: %s", exc)
        return []

    if insider_df.empty:
        return []
    universe = pd.read_csv(UNIVERSE_PATH, dtype=str, usecols=["stock_id", "stock_name", "meta_sector"])
    info_map = universe.set_index("stock_id")[["stock_name", "meta_sector"]].to_dict("index")
    names_path = Path("data/stock_names.csv")
    if names_path.exists():
        try:
            for row in pd.read_csv(names_path, dtype=str).itertuples():
                info_map.setdefault(str(row.stock_id), {"stock_name": row.stock_name, "meta_sector": ""})
        except Exception:
            pass
    price_df["stock_id"] = price_df["stock_id"].astype(str)
    price_map = price_df.set_index("stock_id")[["close", "change_pct"]].to_dict("index")

    rows = []
    for row in insider_df.itertuples():
        sid = str(row.stock_id)
        info, px = info_map.get(sid, {}), price_map.get(sid, {})
        rows.append({
            "stock_id": sid,
            "stock_name": info.get("stock_name", ""),
            "meta_sector": info.get("meta_sector", ""),
            "report_date": str(row.report_date)[:10],
            "close": None if pd.isna(px.get("close")) else px.get("close"),
            "change_pct": None if pd.isna(px.get("change_pct")) else px.get("change_pct"),
            "company_shares": None if pd.isna(row.company_shares) else int(row.company_shares),
            "company_chg": None if pd.isna(row.company_chg) else int(row.company_chg),
            "company_pledge_pct": None if pd.isna(row.company_pledge_pct) else float(row.company_pledge_pct),
            "major_holder_shares": None if pd.isna(row.major_holder_shares) else int(row.major_holder_shares),
            "major_holder_chg": None if pd.isna(row.major_holder_chg) else int(row.major_holder_chg),
            "major_holder_pledge_pct": None if pd.isna(row.major_holder_pledge_pct) else float(row.major_holder_pledge_pct),
        })
    return rows


def _backfill_shareholder(weeks: int = 4) -> None:
    """補齊最近 N 週視窗內、DB 還缺的集保持股分散表（只補缺的那幾週，不重抓已有的）。"""
    from scrapers.shareholder import (
        fetch_shareholder_weekly, save_to_db as sh_save, get_available_dates,
        get_existing_shareholder_dates, plan_backfill_dates, recompute_all_history,
    )
    init_db()
    stock_ids = pd.read_csv(UNIVERSE_PATH, dtype=str)["stock_id"].tolist()
    available = get_available_dates()
    existing = get_existing_shareholder_dates()
    # #7：只補「最近 weeks 週視窗內 DB 還缺的那幾週」，不再固定往回數 N 週重抓已有的；
    # 中間缺的一週（例 06-18）只要落在視窗內就會被抓回。由舊到新寫入（save_to_db 的
    # week_chg/streak 拿「DB 現有最新一筆」當基準，順序不能反）。
    target_dates = plan_backfill_dates(available, existing, weeks)
    if not target_dates:
        logger.info("=== 集保：最近 %d 週視窗內無缺週，無需回補 ===", weeks)
        return
    logger.info("=== 集保回補缺週（由舊到新）：%s ===", target_dates)
    for d_str in target_dates:
        logger.info("  抓 %s ...", d_str)
        rows = fetch_shareholder_weekly(stock_ids, date_str=d_str)
        n = sh_save(rows)
        logger.info("  %s 寫入 %d 筆", d_str, n)
    # 填的是中間缺口（例 06-18），缺口後那週（06-26）原本對到更舊的週、且被缺週防護標成
    # NULL；現在缺口補上了，全表重算一次讓每筆 week_chg/streak 接回正確的相鄰週基準。
    updated = recompute_all_history()
    logger.info("=== 集保回補完成，全表重算 week_chg/streak：%d 筆 ===", updated)


def _full_rebuild(months: int = 19, workers: int = 3) -> None:
    """
    一鍵重建歷史行情：
    Step 1  刪舊 CSV + 用 STOCK_DAY 逐股月別重抓（TWSE）+ FinMind（TPEx）
    Step 2  reimport_db：清空 DuckDB 後從乾淨 CSV 重建
    """
    if not UNIVERSE_PATH.exists():
        logger.error("找不到 stock_universe.csv")
        return

    universe_df = pd.read_csv(UNIVERSE_PATH, encoding="utf-8-sig", dtype={"stock_id": str})
    stock_ids = universe_df["stock_id"].tolist()
    exchange_map = dict(zip(universe_df["stock_id"], universe_df["exchange"])) if "exchange" in universe_df.columns else None
    from scrapers.chips import FINMIND_TOKEN
    logger.info("=== Step 1：逐股月別重抓（%d 月，workers=%d）===", months, workers)
    n = backfill_twse_monthly(
        stock_ids, months=months, workers=workers, clean=True,
        exchange_map=exchange_map, finmind_token=FINMIND_TOKEN,
    )
    logger.info("Step 1 完成：更新 %d 個交易日 CSV", n)

    if n == 0:
        logger.error("Step 1 未寫入任何 CSV，中止重建，DuckDB 維持現狀")
        return

    logger.info("=== Step 2：清空 DuckDB 並重建 ===")
    from screener.database import reimport_db
    total = reimport_db()
    logger.info("=== full-rebuild 完成：DuckDB 共 %d 筆 ===", total)


def update_sectors(limit: int = None) -> None:
    """從 MoneyDJ 更新族群成份股（耗時約 15 分鐘，每週跑一次即可）"""
    writer = CsvWriter(base_dir="data")
    logger.info("=== Updating sectors from MoneyDJ ===")

    industry_stocks = scrape_industry_sectors(limit=limit)
    logger.info("  -> %d records from %d sectors", len(industry_stocks),
                len({s.sector_code for s in industry_stocks}))

    all_records = [
        {"sector_type": s.sector_type, "sector_name": s.sector_name,
         "sector_code": s.sector_code, "stock_id": s.stock_id, "stock_name": s.stock_name}
        for s in industry_stocks
    ]
    writer.write_sector_stocks(all_records, date.today())
    logger.info("Sectors saved to data/sectors/industry_sectors.csv")
    logger.info("=== Done ===")


def run(trade_date: date = None, realtime: bool = False, push: bool = True, summary_path: str = None,
        require_today: bool = False) -> None:
    """每日執行：讀取已存族群 → 抓 TWSE+TPEx 行情 → 計算績效 → 更新網站（約 10 秒）
    require_today：收盤排程用（已確認今天是交易日），行情不是今天的就中止等重試，不當成休市。"""
    from datetime import datetime as _datetime
    _started_at = _datetime.now()
    _run_warnings: list = []
    # 以下 5 個變數只有在「if perf or meta_perf:」區塊（函式中段）真的跑到時才會被賦值，
    # 資料源全部失敗、perf/meta_perf 都是空的那天，區塊完全不會執行——先在這裡給預設值，
    # 讓 _build_run_summary() 不管有沒有跑到那個區塊都能安全讀到值，不用在使用處用
    # locals()/dir() 這種內省技巧去猜變數存不存在。
    market_regime = None
    margin_div = {}
    flow_watch = []
    flow_watch_missing: list = []
    chips_html_written = False
    exit_alerts = []
    fresh_after = set()
    push_succeeded = False
    push_failures: list = []  # _push_html 真的失敗的原因（排程拿去發 Telegram）
    recommend_payload = None
    if trade_date is None:
        trade_date = date.today()
        if trade_date.weekday() >= 5:  # 週六=5, 週日=6 → 退回上週五
            trade_date = _prev_trading_day(trade_date)

    logger.info("=== TW Sector Tracker — %s ===", trade_date.isoformat())
    writer = CsvWriter(base_dir="data")

    # 1. 讀取股票清單（優先用 stock_universe.csv，fallback MoneyDJ sectors）
    universe_df = None
    if UNIVERSE_PATH.exists():
        universe_df = pd.read_csv(UNIVERSE_PATH, encoding="utf-8-sig", dtype={"stock_id": str})
        unique_ids = universe_df["stock_id"].tolist()
        logger.info("Loaded %d stocks from stock_universe.csv.", len(unique_ids))
        # 仍讀取 sectors_df 供舊版 HTML 函式 fallback
        sectors_df = writer.read_sector_stocks("industry")
    else:
        sectors_df = writer.read_sector_stocks("industry")
        if sectors_df.empty:
            logger.error("No sector data found. Run with --update-sectors first.")
            return
        unique_ids = list(sectors_df["stock_id"].astype(str).unique())
        logger.info("Loaded %d stocks across sectors from saved data.", len(unique_ids))

    yesterday_df = sectors_df.copy() if sectors_df is not None and not sectors_df.empty else pd.DataFrame()
    all_records = sectors_df.drop(columns=["date"], errors="ignore").to_dict("records") if sectors_df is not None and not sectors_df.empty else []

    # 2. 抓 TWSE + TPEx 行情（盤中即時 or 盤後收盤）
    exch = (dict(zip(universe_df["stock_id"], universe_df["exchange"]))
            if universe_df is not None and "exchange" in universe_df else None)   # 即時行情只帶該市場前綴
    realtime_coverage = None
    if realtime:
        logger.info("Fetching real-time prices (mis.twse.com.tw)...")
        try:
            prices_df = fetch_realtime_prices(unique_ids, exchanges=exch)
            prices_df["stock_id"] = prices_df["stock_id"].astype(str)
            logger.info("  即時行情：%d 支", len(prices_df))
            realtime_coverage = (len(prices_df), len(unique_ids))
        except Exception as exc:
            logger.error("Real-time fetch failed: %s", exc)
            _run_warnings.append("即時行情抓取失敗")
            prices_df = None
    else:
        # 即時源只用來確認「行情是哪一天的」和除權息參考價；寫進收盤檔的是官方收盤（見下面 _official_close）。
        # 2026-07-09 起曾把即時源當收盤，但最後一盤沒成交的股票它沒有成交價，存進去的是買價（2026-12-29 修）。
        logger.info("Fetching prices (realtime 同源 mis.twse.com.tw)...")
        prices_df = None
        try:
            prices_df = fetch_realtime_prices(unique_ids, exchanges=exch)
            prices_df["stock_id"] = prices_df["stock_id"].astype(str)
            logger.info("  即時同源：%d 支", len(prices_df))
        except Exception as exc:
            logger.warning("realtime 同源抓取失敗，改用官方收盤 API：%s", exc)
            prices_df = None
        if prices_df is None or prices_df.empty:
            logger.info("  realtime 無資料，改用官方 TWSE+TPEx 收盤...")
            try:
                prices_df = fetch_prices_for_stocks(unique_ids, trade_date)
                prices_df["stock_id"] = prices_df["stock_id"].astype(str)
                logger.info("  TWSE+TPEx total: %d stocks", len(prices_df))
            except Exception as exc:
                logger.error("Price fetch failed: %s. Continuing without prices.", exc)
                _run_warnings.append("TWSE/TPEx 收盤價抓取失敗")
                prices_df = None

    if not realtime and (prices_df is None or prices_df.empty):
        raise PricesNotReadyError("收盤行情一檔都沒抓到")

    # 3. 寫入行情（盤前/非交易日不寫入重複資料）
    prices_are_new = True
    # 休市日保護（2026-10-22 bug-reports：07-10、09-25、09-28、10-09 被寫入前一交易日的整份複本）：
    # 排程只排除週末，國定假日照跑；即時源在休市日仍回最近交易日的報價。
    # 只看報價自己標的交易日，跟本次 trade_date 不同就不寫入。
    quote_day = _quote_trade_date(prices_df)
    if quote_day is None and prices_df is not None and not prices_df.empty:
        raise PricesNotReadyError("行情沒有標日期，無法確認是哪一天的資料")
    if require_today:
        # 只留今天的報價：整批都是前一天，或只有一個市場還停在前一天（下面的完整性檢查會抓到），都不能寫成今天
        todays = prices_df[prices_df["quote_date"].astype(str) == trade_date.strftime("%Y%m%d")]
        if todays.empty:
            raise PricesNotReadyError(f"來源的行情還停在 {quote_day}，不是今天 {trade_date}（今天臨時停市的話可忽略）")
        prices_df, quote_day = todays, trade_date
    if quote_day is not None and quote_day != trade_date:
        logger.warning("行情報價日期 %s ≠ 本次交易日 %s（休市或尚未開盤），不寫入行情", quote_day, trade_date)
        prices_are_new = False
        if quote_day < trade_date:
            trade_date = quote_day
        # 重跑過去的交易日（半夜、盤前、假日）：頁面改用那天已存好的完整收盤檔，不用這次的即時報價。
        # 2026-10-30 00:49 Cody 手動跑：mis 13 批逾時 6 批只拿到 560／1,035 檔，族群績效頁一半個股「無行情」並推上網站。
        saved_csv = Path(f"data/daily_prices/{trade_date.isoformat()}.csv")
        if saved_csv.exists():
            prices_df = pd.read_csv(saved_csv, dtype={"stock_id": str})
            logger.info("改用已存的 %s 收盤行情（%d 檔）產頁", trade_date, len(prices_df))
    saved_today = Path(f"data/daily_prices/{trade_date.isoformat()}.csv")
    if not realtime and prices_are_new:
        prices_df = _official_close(trade_date, prices_df, set(unique_ids))
        if prices_df.attrs["no_ref"]:
            _run_warnings.append("除權息缺參考價，今天沒寫入：" + "、".join(prices_df.attrs["no_ref"]))
    elif realtime and prices_are_new and is_official_csv(saved_today):
        logger.info("今天的官方收盤已經存好，這輪即時報價不覆蓋")
        prices_df, prices_are_new = pd.read_csv(saved_today, dtype={"stock_id": str}), False
    # 完整性保險絲：殘缺的收盤行情不可覆蓋已存的完整檔案、DB 與網站，等下一次重試。
    # 盤中另有沿用前一輪報價的做法，不套用。
    if not realtime and prices_are_new:
        incomplete = _incomplete_markets(prices_df, exch)
        if incomplete:
            raise PricesNotReadyError("收盤行情沒抓齊：" + "、".join(incomplete))

    stale_quotes: dict = {}
    if realtime and prices_are_new:
        prices_df, stale_quotes = _carry_forward_quotes(prices_df, saved_today)
    if prices_are_new and prices_df is not None and not prices_df.empty:
        writer.write_daily_prices(prices_df, trade_date)
        logger.info("Daily prices written.")
    if not realtime:      # 今天的減資、分割要在算近 N 日漲跌之前進事件表
        _refresh_twse_events(trade_date - timedelta(days=40))

    # 4. 偵測成份股異動
    today_df = pd.DataFrame(all_records)
    if not today_df.empty:
        today_df.insert(0, "date", trade_date.isoformat())

    changes = []
    if not yesterday_df.empty:
        changes += detect_changes(today_df, yesterday_df, "industry", trade_date.isoformat())

    if changes:
        writer.append_changes(changes)
        logger.info("%d composition changes detected.", len(changes))
    else:
        logger.info("No composition changes detected.")

    # 5. 計算族群績效 + 主族群績效
    perf = []
    meta_perf = []
    if prices_df is not None and not prices_df.empty:
        if universe_df is not None:
            # 新流程：stock_universe.csv 模式，每股只計一次
            meta_perf = calc_universe_performance(universe_df, prices_df)
            # 用 sub_sector 建立偽 sectors_df，計算小族群績效供分組區使用
            sub_sectors_df = universe_df[["stock_id", "sub_sector"]].rename(
                columns={"sub_sector": "sector_name"}
            ).copy()
            sub_sectors_df["sector_type"] = "industry"
            perf = calc_sector_performance(sub_sectors_df, prices_df)
            writer.write_sector_performance(perf, trade_date)
            # 讓 HTML 分組的個股卡片可展開：用 universe_df 建 sectors_df-like
            sectors_df = universe_df[["stock_id", "stock_name", "sub_sector"]].rename(
                columns={"sub_sector": "sector_name"}
            ).copy()
            sectors_df["sector_type"] = "industry"
            logger.info("Universe performance: %d META groups, %d sub-sectors.", len(meta_perf), len(perf))
        elif not today_df.empty:
            perf = calc_sector_performance(today_df, prices_df)
            meta_perf = calc_meta_performance(perf)
            writer.write_sector_performance(perf, trade_date)
            logger.info("Sector performance written (%d sectors, %d meta).", len(perf), len(meta_perf))

    # 6. 籌碼資料寫入 DuckDB
    _update_chips_db(trade_date, unique_ids, warnings=_run_warnings)

    # 6.2 集保大戶、6.4 董監持股：移到 step 8（頁面產生並 push 之後）才跑，見下方說明。

    # 6.3 官方基本面（月營收/季報）：bulk API成本低，收盤模式每天跑一次。
    _update_fundamentals_db(realtime, warnings=_run_warnings)

    # 6.4 個股推薦不在這裡跑（2026-10-27 Cody：「時間一定要對齊」）：收盤時當天籌碼還沒公布，
    #     改由排程 20:00＋平日 08:00 的 publish_recommend() 在資料到齊後發布。

    # 6.5 行情連續性體檢：daily_prices 缺交易日時，所有「近N日」指標都會跨過那些洞、
    # 算出偏大的漲跌幅（2026-08-28 金居 8358 顯示「5日 +100%」實為近一個月）。
    # get_rolling_returns() 等處已會擋下不可信的窗口回 None，這裡額外把狀況推到
    # log 與 summary warnings（→ Telegram），讓人知道是資料要補、不是行情真的沒動。
    try:
        from screener.data_integrity import check_price_continuity
        from screener.database import get_conn
        _con = get_conn()
        try:
            _health = check_price_continuity(_con)
        finally:
            _con.close()
        if _health["ok"]:
            logger.info(_health["message"])
        else:
            logger.warning(_health["message"])
            _notify_health = _drop_today_partial(_health, date.today()) if realtime else _health
            if _notify_health:
                _run_warnings.append(_price_health_warning(_notify_health))
    except Exception as exc:
        logger.warning("行情連續性體檢失敗（不影響本次產出）：%s", exc)

    # 6.6 籌碼落後體檢（code review 2026-11-03）：回補失敗原本只寫 log，14 天窗口過了就永久缺著也沒人知道。
    #     三大法人／融資／外資持股 × 上市／上櫃，最新到齊日落後今天超過 1 個交易日就進 Telegram 警告。
    try:
        from screener.data_integrity import chips_freshness
        from screener.database import get_conn
        if universe_df is not None and "exchange" in universe_df:
            _ids = {ex: set(universe_df.loc[universe_df["exchange"] == ex, "stock_id"].astype(str)) for ex in ("TWSE", "TPEx")}
            _con = get_conn()
            try:
                _stale_chips = chips_freshness(_con, date.today(), _ids)
            finally:
                _con.close()
            for _w in _stale_chips:
                logger.warning("籌碼落後：%s", _w)
            if _stale_chips:
                _run_warnings.append("籌碼資料" + "；".join(_stale_chips) + "，請確認回補")
    except Exception as exc:
        logger.warning("籌碼落後體檢失敗（不影響本次產出）：%s", exc)

    # 7. 產生 HTML + 推上 GitHub Pages
    if perf or meta_perf:
        try:
            chips_df = get_chips_today(trade_date.isoformat())
        except Exception:
            chips_df = pd.DataFrame()

        # Oliver 週線大盤 context：正常情況下四個月 history 的最後一筆也供既有單日 regime 使用，
        # 避免重複抓本月 FMTQIK。歷史抓取失敗時，下面仍退回原本的單日 API。
        market_context = analyze_market_history(pd.DataFrame(), as_of=trade_date)
        taiex = None
        taiex_history = []
        try:
            taiex_history = fetch_taiex_history(trade_date, months=4)
            market_context = analyze_market_history(pd.DataFrame(taiex_history), as_of=trade_date)
            taiex = taiex_history[-1] if taiex_history else None
            # 順手更新官方交易日行事曆（同一份 FMTQIK，不多打 API）
            try:
                from scrapers.trading_calendar import merge_trading_days
                merge_trading_days([r["date"] for r in taiex_history], as_of=trade_date)
            except Exception as exc:
                logger.warning("交易日行事曆更新失敗（不影響本次產出）：%s", exc)
            logger.info(
                "Oliver 大盤週線：%s / %s（截至 %s）",
                market_context["market_phase"], market_context["market_action"], market_context["as_of"],
            )
        except Exception as exc:
            logger.warning("TAIEX 週線歷史抓取失敗，自選股頁顯示 unknown: %s", exc)

        # 大盤分級儀表板：五級方向 + 資金集中度診斷（TAIEX 抓取失敗時整塊不顯示，不擋每日流程）
        market_regime = None
        try:
            from config import TAIEX_HEAVYWEIGHTS
            if taiex is None:
                taiex = fetch_taiex_index(trade_date)
            breadth = calc_market_breadth(prices_df) if prices_df is not None else {}
            conc = calc_capital_concentration(prices_df, TAIEX_HEAVYWEIGHTS) if prices_df is not None else {}
            regime = classify_market_regime(
                taiex.get("change_pct"), breadth.get("breadth_ratio", 0.0), conc.get("divergence")
            )
            market_regime = {
                **regime,
                "taiex_close": taiex.get("close"),
                "taiex_change_pct": taiex.get("change_pct"),
                "taiex_date": taiex.get("date").isoformat() if taiex.get("date") else None,
                **breadth,
                **conc,
                "heavyweight_count": len(TAIEX_HEAVYWEIGHTS),
            }
            logger.info("大盤分級：%s（加權指數 %s，漲跌 %s%%，廣度 %.0f%%）",
                        regime["tier"], taiex.get("close"), taiex.get("change_pct"),
                        breadth.get("breadth_ratio", 0) * 100)
        except TWSEBlockedError as exc:
            logger.warning("TAIEX 指數抓取被擋，大盤分級儀表板本次不顯示：%s", exc)
            _run_warnings.append("TAIEX 指數抓取被擋")
        except Exception as exc:
            logger.warning("大盤分級計算失敗，本次不顯示：%s", exc)
            _run_warnings.append("大盤分級計算失敗")

        cum_data = calc_cumulative_meta(universe_df, as_of=trade_date) if universe_df is not None else []
        meta_signals = calc_meta_signals(universe_df) if universe_df is not None else {}
        meta_chips = calc_meta_chips_signals(universe_df) if universe_df is not None else {}
        stock_chips = get_stock_chips_ranking(universe_df) if universe_df is not None else {}
        margin_div = get_margin_divergence(universe_df) if universe_df is not None else {}
        if not realtime and universe_df is not None:
            from processors.flow_watch import get_flow_watch, missing_markets
            flow_watch = get_flow_watch(universe_df, trade_date=trade_date.isoformat())
            flow_watch_missing = missing_markets(universe_df, trade_date=trade_date.isoformat())

        try:
            # universe_df 必須含 exchange 欄位，否則 calc_meta_observation_scores() 內部
            # _calc_chips_factor() 會 KeyError（見 debug-tasks.md 2026-07-18 條目提醒）。
            obs_universe_df = pd.read_csv(
                UNIVERSE_PATH, dtype=str,
                usecols=["stock_id", "stock_name", "meta_sector", "exchange"],
            )
            observation_scores = calc_meta_observation_scores(obs_universe_df)
        except Exception as exc:
            # 注意：observation_scores 現在只服務 momentum.html（index.html 改用熱區格版面
            # 自己的 classify_tier()，不再依賴 observation_scores 排序，見
            # docs/design/specs/2026-07-22-sector-overview-heatmap-implementation-design.md）。
            logger.warning("觀察分計算失敗，momentum頁本次不產生: %s", exc)
            observation_scores = {}

        try:
            heatgrid_windows = calc_meta_heatgrid_windows(universe_df) if universe_df is not None else {}
        except Exception as exc:
            logger.warning("熱區格動能窗口計算失敗，index.html 動能標籤本次不顯示: %s", exc)
            heatgrid_windows = {}

        try:
            rank_history = calc_meta_rank_history(universe_df) if universe_df is not None else {}
        except Exception as exc:
            logger.warning("族群排名歷史計算失敗，index.html排名進出榜/歷史出現紀錄本次不顯示: %s", exc)
            rank_history = {}

        try:
            stock_sparklines = calc_stock_sparklines(universe_df, lookback=60) if universe_df is not None else {}
        except Exception as exc:
            logger.warning("個股走勢計算失敗，index.html個股卡片本次不顯示sparkline: %s", exc)
            stock_sparklines = {}

        try:
            oliver_analysis = (
                calc_oliver_market_structure(
                    universe_df,
                    as_of=trade_date,
                    market_context=market_context,
                )
                if universe_df is not None else {}
            )
        except Exception as exc:
            logger.warning("Oliver 週線／日線結構計算失敗，自選股頁顯示 unknown: %s", exc)
            oliver_analysis = {}

        try:
            from screener.database import get_rolling_returns
            rolling_returns = get_rolling_returns((5, 7, 10, 14, 20))
        except Exception as exc:
            logger.warning("近5/7/10/14/20日累積漲跌計算失敗，index.html個股卡片本次不顯示: %s", exc)
            rolling_returns = {}

        try:
            from screener.database import get_chips_trend
            _ex = (dict(zip(universe_df["stock_id"].astype(str), universe_df["exchange"]))
                   if universe_df is not None and "exchange" in universe_df.columns else None)
            index_chips_trend_df = get_chips_trend(trade_date.isoformat(), exchange_map=_ex)
        except Exception as exc:
            logger.warning("個股籌碼趨勢計算失敗，族群抽屜本次不顯示外資／投信連買、5 日買超、融資 5 日: %s", exc)
            index_chips_trend_df = pd.DataFrame()

        try:
            index_chips_df = get_chips_today(trade_date.isoformat())
        except Exception as exc:
            logger.warning("個股籌碼資料計算失敗，index.html個股卡片本次不顯示外資/投信/融資: %s", exc)
            index_chips_df = pd.DataFrame()

        try:
            from screener.database import get_latest_total_shares
            total_shares_df = get_latest_total_shares(trade_date.isoformat())
        except Exception as exc:
            logger.warning("集保已發行股數計算失敗，index.html融資/融券佔比本次不顯示: %s", exc)
            total_shares_df = pd.DataFrame()

        try:
            avg20_map = calc_avg20_close(universe_df) if universe_df is not None else {}
        except Exception as exc:
            logger.warning("20日均價計算失敗，index.html融資/融券維持率(估)本次不顯示: %s", exc)
            avg20_map = {}

        try:
            from screener.database import get_shareholder_top
            index_shareholder_df = get_shareholder_top()
        except Exception as exc:
            logger.warning("大戶持倉資料計算失敗，index.html個股表格本次不顯示大戶佔比/週變化: %s", exc)
            index_shareholder_df = pd.DataFrame()

        try:
            from screener.database import get_fundamentals_snapshot
            # as_of 傳 trade_date（本次資料的交易日），跟 get_latest_total_shares() /
            # get_chips_today() 同一個基準——頁面上所有數字對齊同一條時間軸，不用
            # date.today()（週末/連假產頁會出現「行情停在週五、基本面用週日判斷」）。
            index_fundamentals_df = get_fundamentals_snapshot(trade_date.isoformat())
        except Exception as exc:
            logger.warning("季報基本面快照計算失敗，index.html個股卡片本次不顯示基本面: %s", exc)
            index_fundamentals_df = pd.DataFrame()

        if universe_df is not None:
            generate_index_html(trade_date, meta_perf, universe_df,
                                 stale_quotes=stale_quotes,
                                 meta_signals=meta_signals,
                                 meta_chips=meta_chips,
                                 prices_df=prices_df if prices_df is not None else pd.DataFrame(),
                                 heatgrid_windows=heatgrid_windows,
                                 stock_sparklines=stock_sparklines,
                                 rolling_returns=rolling_returns,
                                 chips_df=index_chips_df,
                                 cum_data=cum_data,
                                 market_regime=market_regime,
                                 rank_history=rank_history,
                                 total_shares_df=total_shares_df,
                                 avg20_map=avg20_map,
                                 shareholder_df=index_shareholder_df,
                                 fundamentals_df=index_fundamentals_df,
                                 chips_trend_df=index_chips_trend_df,
                                 data_mode="intraday" if realtime else "close",
                                 secondary_path=UNIVERSE_PATH.with_name("sector_secondary.csv"),
                                 volume_changes=calc_volume_changes(universe_df, trade_date, realtime),
                                 heat=_latest_heat())
            logger.info("HTML generated → docs/index.html")
            try:
                generate_watchlist_html(
                    trade_date,
                    universe_df,
                    prices_df if prices_df is not None else pd.DataFrame(),
                    rolling_returns=rolling_returns,
                    chips_df=index_chips_df,
                    oliver_analysis=oliver_analysis,
                    market_context=market_context,
                    data_mode="intraday" if realtime else "close",
                    emerging_rows=_emerging_watch_rows(),
                )
                logger.info("HTML generated → docs/watchlist.html")
            except Exception as exc:
                logger.warning("自選股頁產生失敗: %s", exc)
        else:
            logger.warning("universe_df 未載入（data/stock_universe.csv 不存在），本次不產生 docs/index.html")

        chips_html_written, inst_results = _generate_chips_page(
            trade_date, universe_df, meta_chips, stock_chips, margin_div, cum_data, meta_signals,
            data_mode="intraday" if realtime else "close",
        )

        if not realtime:
            if prices_are_new:
                _check_close_quality(trade_date, set(unique_ids), _run_warnings)
            _update_branch_ranges(realtime, fresh_after=fresh_after, warnings=_run_warnings)  # 先補強勢股分點，下一行的個股籌碼 JSON 才帶得到
            _update_emerging_db(trade_date, _run_warnings)   # 興櫃 16:30 出、收盤排程 17:00 跑
            _publish_stock_chips(push=False, scan_day=trade_date, index=taiex)     # 跟這次 push 一起帶上（盤中不產）

        try:
            from screener.patterns import scan_and_track
            from export.patterns_generator import generate as generate_patterns_html
            from export.stock_chips_data import read_scan
            wall = {}
            try:
                wall["kell"] = read_scan(trade_date, realtime)
            except (OSError, ValueError, KeyError) as exc:
                logger.warning("Kell 掃描快照讀取失敗：%s", exc)
            pattern_results = scan_and_track(trade_date.isoformat(), margin_divergence_data=margin_div, wall=wall,
                                             is_close=not realtime)
            # Backfill composite_score into inst_results for stocks that appear in patterns
            comp_map = {r["stock_id"]: r.get("composite_score") for r in pattern_results if r.get("composite_score") is not None}
            for row in inst_results:
                if row["stock_id"] in comp_map:
                    row["composite_score"] = comp_map[row["stock_id"]]
            from screener.platform_breakout import today_ids
            platform = today_ids({r["stock_id"] for r in pattern_results}, trade_date, taiex_history)
            for row in pattern_results:
                row["platform_breakout"] = row["stock_id"] in platform
            generate_patterns_html(trade_date, pattern_results, "docs/patterns.html", wall=wall,
                                   data_mode="intraday" if realtime else "close")
            logger.info("HTML generated → docs/patterns.html")
        except Exception as exc:
            logger.warning("patterns 掃描/產 HTML 失敗: %s", exc)

        momentum_html_written = False
        if observation_scores:
            try:
                momentum_results = scan_momentum_health(trade_date.isoformat())
                bullish_results = scan_bullish_alignment_new_high(trade_date.isoformat())
                limit_up_results = scan_consecutive_limit_up(trade_date.isoformat())

                permission_data = market_permission(
                    market_regime or {},
                    index_date=market_regime.get("taiex_date") if market_regime else None,
                    price_date=trade_date.isoformat(),
                )
                sector_states = {
                    meta_name: classify_sector_state(data)
                    for meta_name, data in observation_scores.items()
                }
                sector_priority = build_sector_priority(observation_scores, top_n=5)
                nigong_pos, nigong_score = _nigong_positions(trade_date.isoformat())
                decision_table = build_decision_table(
                    momentum_results, bullish_results, permission_data["permission"], sector_states,
                    positions=nigong_pos,
                )
                if not realtime:      # 收盤那輪才記訊號（盤中的進場候選還會變）
                    try:
                        n = _nigong_record(decision_table, trade_date.isoformat(), nigong_pos)
                        logger.info("逆轟進場候選記進成績單 %d 筆", n)
                    except Exception as exc:
                        logger.warning("逆轟進場候選記錄失敗：%s", exc)
                risk_zone = (
                    selloff_risk_zone(momentum_results)
                    if permission_data["permission"] == "defensive" else {}
                )
                streak_cards = build_streak_cards(limit_up_results)

                momentum_html_written = generate_momentum_html(
                    trade_date, permission_data, sector_priority, decision_table,
                    risk_zone, streak_cards,
                    index_date=market_regime.get("taiex_date") if market_regime else None,
                    price_date=trade_date.isoformat(),
                    chips_date=trade_date.isoformat(),
                    data_mode="intraday" if realtime else "close",
                    positions=nigong_pos, score=nigong_score,
                )
            except Exception as exc:
                logger.warning("逆轟策略頁產生失敗: %s", exc)

        if momentum_html_written:
            logger.info("HTML generated → docs/momentum.html")
        elif observation_scores:
            logger.warning("docs/momentum.html 沒有更新（decision_table 為空，可能是當天無掃描命中或資料源失敗）")

        if not realtime:
            if summary_path:
                exit_alerts = _close_exit_alerts(fresh_after, trade_date, universe_df)
            _publish_settlement_calendar()       # 頁首「結算」細列＋Telegram 提醒用（盤中不產）

        # git_pushed 要反映 _push_html() 實際有沒有推成功，不是「有沒有呼叫 push」這個
        # 意圖——_push_html() 內部任何一步失敗都內部 log 吞掉、不往外拋，呼叫端只能靠
        # 回傳值判斷（見 finding 6）。intraday 模式（push=False）本來就設計成不 push，
        # 不算失敗，不再往 _run_warnings 塞「--no-push」這種正常設計行為當成異常
        # （見 finding 3：那個 append 曾經讓「資料異常」欄位在每次盤中通知都被誤報，
        # git_pushed 欄位本身已經足夠表達「這次有沒有推」，不需要在 warnings 重複一份）。
        push_succeeded = _push_html(trade_date, push_failures) if push else False

    # 8. 慢步驟（只在收盤模式跑，盤中兩個函式都會直接 return）：
    #    集保回補有新週時單週 20-35 分鐘、董監持股逐股查詢 38 分鐘以上。以前排在 step 7
    #    前面，一跑就超過排程 900 秒上限被砍，頁面沒產生也沒 push（2026-09-22 起停更一個月）。
    #    現在先把頁面推出去再跑；新抓到的資料下一次收盤才會出現在頁面上。
    _update_shareholder_db(realtime, warnings=_run_warnings)
    _update_insider_holdings_db(realtime, warnings=_run_warnings)

    if summary_path:
        _finished_at = _datetime.now()
        summary = _build_run_summary(
            trade_date=trade_date, realtime=realtime,
            market_regime=market_regime, flow_watch=flow_watch, flow_watch_missing=flow_watch_missing,
            recommend=recommend_payload,
            html_updated=bool(chips_html_written),
            git_pushed=push_succeeded,
            started_at=_started_at, finished_at=_finished_at, warnings=_run_warnings,
        )
        summary["push_failed"] = "、".join(push_failures) or None
        if realtime_coverage:                         # (抓到檔數, 股票池檔數)：收盤那輪數盤中「抓不到幾檔」的輪數
            summary["realtime_got"], summary["realtime_total"] = realtime_coverage
        if exit_alerts:
            summary["exit_alerts"] = exit_alerts
        try:
            Path(summary_path).parent.mkdir(parents=True, exist_ok=True)
            with open(summary_path, "w", encoding="utf-8") as f:
                json.dump(summary, f, ensure_ascii=False, indent=2)
            logger.info("執行摘要已寫入 %s", summary_path)
        except Exception as exc:
            logger.error("寫入執行摘要失敗：%s", exc)

    logger.info("=== Done ===")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="TW Sector Tracker")
    parser.add_argument("--update-sectors", action="store_true",
                        help="Re-scrape MoneyDJ sectors (~15 min). Run weekly.")
    parser.add_argument("--no-push", action="store_true",
                        help="產生結果但不執行 Git commit/push（排程盤中模式用）")
    parser.add_argument("--require-today", action="store_true",
                        help="行情不是今天的就中止（收盤排程用；手動在休市日或半夜重跑不要加）")
    parser.add_argument("--summary-json", type=str, default=None, metavar="PATH",
                        help="將本次執行摘要輸出為 JSON（排程系統讀取用）")
    parser.add_argument("--limit", type=int, default=None,
                        help="Limit sectors for testing (use with --update-sectors)")
    parser.add_argument("--backfill-twse", type=int, default=0, metavar="MONTHS",
                        help="TWSE 逐股月別補齊過去 N 個月歷史行情（建議 18，會刪舊 CSV 重抓）")
    parser.add_argument("--backfill-yf", type=int, default=0, metavar="MONTHS",
                        help="Yahoo Finance 逐股補齊過去 N 個月歷史行情（TWSE+TPEx 都支援，不需要 token，"
                             "建議 19，會刪舊 CSV 重抓）")
    parser.add_argument("--workers", type=int, default=3, metavar="N",
                        help="backfill-twse / backfill-yf 並行 workers 數（預設 3，過高可能被限速）")
    parser.add_argument("--backtest-recommend", action="store_true",
                        help="個股推薦策略回測：報告、樣本內外、分型態、按月、飆股抓到率、踩雷率、必考題（唯讀 DB）")
    parser.add_argument("--update-events", type=str, default=None, metavar="YYYY-MM-DD",
                        help="從這天起重抓除權息／減資／變更面額事件表（只動 corporate_events.csv，不改行情）")
    parser.add_argument("--refetch-close", type=str, default=None, metavar="YYYY-MM-DD",
                        help="重抓某一天的官方收盤並重新匯入（收盤核對發現不一致時用；原檔會留底）")
    parser.add_argument("--backfill-official", type=str, default=None, metavar="YYYY-MM-DD",
                        help="從指定日期起逐日抓官方全市場行情（上市 TWSE MI_INDEX＋上櫃 TPEx 每日收盤），"
                             "實際成交價；會先備份 CSV、逐日覆寫，被擋就停，重跑會從沒做完的日子接著做")
    parser.add_argument("--publish-recommend", action="store_true",
                        help="發布個股推薦：補籌碼／集保，最新行情日的資料到齊才跑推薦、產推薦頁並 push（排程每天 20:00＋平日 08:00）")
    parser.add_argument("--repair-ex-rights", action="store_true",
                        help="一次性修復：上市除權息／減資／變更面額日的漲跌改用官方參考價算（先備份 CSV，修完重新匯入）")
    parser.add_argument("--update-calendar", type=str, default=None, metavar="YYYY-MM",
                        help="從指定月份起抓 TWSE FMTQIK 建立／補齊官方交易日行事曆 data/trading_calendar.csv"
                             "（已整月確認的月份會跳過；回補到 2020 前先跑 --update-calendar 2020-01）")
    parser.add_argument("--backfill-chips", type=int, default=0, metavar="DAYS",
                        help="上市(TWSE)＋上櫃(TPEx官網報表) 三大法人/融資融券/外資持股%% "
                             "補齊過去 N 個「日曆天」內的交易日（建議 14；補到 2025-01-01 約填 660；"
                             "同一天缺哪個來源、哪個市場就補哪個）")
    parser.add_argument("--backtest", action="store_true",
                        help="跑巨量換手回測，輸出勝率與期望值統計")
    parser.add_argument("--backtest-accumulation", action="store_true",
                        help="跑進貨分回測校準，輸出分數分桶超額報酬 + weakening 邊界案例比較")
    parser.add_argument(
        "--backtest-chips", nargs="?", const="all", default=None,
        choices=["all", *CHIPS_RULES],
        help="逐規則回測籌碼頁；可指定規則，省略值時回測全部（含 _streak_only/_price_only 消融對照變體）",
    )
    parser.add_argument("--realtime", action="store_true",
                        help="使用盤中即時行情（mis.twse.com.tw），適合 9:00~13:30 盤中使用")
    parser.add_argument("--backtest-patterns", type=int, default=0, metavar="DAYS",
                        help="跑過去 N 個交易日形態回測，輸出各形態勝率與平均報酬")
    parser.add_argument("--backtest-patterns-rr", type=int, default=0, metavar="DAYS",
                        help="帶停損+時間出場的形態回測，追蹤 MFE 實際後續漲幅。預設持倉 20 日。")
    parser.add_argument("--mfe-qual", type=float, default=30.0, metavar="PCT",
                        help="MFE 合格線（%%），預設 30.0，回測時顯示多少比例的訊號漲幅達標")
    parser.add_argument("--max-dd", type=float, default=None, metavar="PCT",
                        help="自訂最大回撤停損（%%），例如 20 表示回撤 20%% 才停損，不設則用偵測函數預設 stop")
    parser.add_argument("--start-date", type=str, default=None, metavar="YYYY-MM-DD",
                        help="回測起始日（搭配 --backtest-patterns-rr 使用），會額外輸出每筆逐日明細")
    parser.add_argument("--update-shareholder", action="store_true",
                        help="抓 TDCC 集保持股分散表（最新週），計算大戶持倉比例與週變化")
    parser.add_argument("--backfill-emerging", type=int, default=0, metavar="MONTHS",
                        help="興櫃歷史行情回補 N 個月（每檔每月一次，約 379 檔；建議 24）")
    parser.add_argument("--backfill-shareholder", type=int, default=0, metavar="WEEKS",
                        help="補齊集保持股分散表過去 N 週資料（每支股票一次請求，約 17 分鐘/週）")
    parser.add_argument("--update-insider-holdings", action="store_true",
                        help="抓公開資訊觀測站內部人持股（公司派/大股東），計算月變化")
    parser.add_argument("--update-fundamentals", action="store_true",
                        help="抓 TWSE/TPEx 官方最新月營收、損益表與資產負債表並存入 DuckDB")
    parser.add_argument(
        "--backfill-fundamentals", nargs="?", type=int, const=2013, default=None,
        metavar="START_YEAR",
        help="從 MOPS 官方來源回填 START_YEAR 起的 IFRS 季報與上市／上櫃月營收（省略時從 2013）",
    )
    parser.add_argument("--reimport", action="store_true",
                        help="清空 daily_prices 並從所有現有 CSV 重新匯入，用於修復資料庫錯誤")
    parser.add_argument("--full-rebuild", action="store_true",
                        help="一鍵重建歷史行情：刪舊 CSV → 逐股月別重抓（TWSE）+ FinMind（TPEx）→ reimport")
    parser.add_argument("--months", type=int, default=19, metavar="N",
                        help="--full-rebuild 往回抓幾個月（預設 19 = 2025-01-01 起）")
    args = parser.parse_args()

    if args.update_sectors:
        update_sectors(limit=args.limit)
    elif args.backfill_twse:
        backfill_twse(months=args.backfill_twse, workers=args.workers)
    elif args.backfill_yf:
        backfill_yf(months=args.backfill_yf, workers=args.workers)
    elif args.backfill_emerging:
        backfill_emerging(months=args.backfill_emerging)
    elif args.backtest_recommend:
        backtest_recommend_cli()
    elif args.backfill_official:
        backfill_official_cli(date.fromisoformat(args.backfill_official))
    elif args.update_events:
        if not _refresh_twse_events(date.fromisoformat(args.update_events)):
            sys.exit(1)
    elif args.refetch_close:
        day = date.fromisoformat(args.refetch_close)
        backfill_official_cli(day, day, refetch=True)
    elif args.repair_ex_rights:
        repair_ex_rights_cli()
    elif args.update_calendar:
        from scrapers.trading_calendar import update_calendar
        y, m = (int(x) for x in args.update_calendar.split("-"))
        n = update_calendar(date(y, m, 1))
        logger.info("交易日行事曆：本次抓了 %d 個月", n)
    elif args.backfill_chips:
        backfill_chips_cli(days=args.backfill_chips)
    elif args.backtest:
        df = run_backtest(lambda d, p: scan_volume_turnover(d, db_path=p))
        print_backtest_summary(df)
    elif args.backtest_accumulation:
        from screener.patterns import scan_accumulation_score, print_accumulation_calibration
        scanner, cache = scan_accumulation_score()
        df = run_backtest(scanner)
        print_accumulation_calibration(df, cache)
    elif args.backtest_chips:
        from screener.backtest import CHIPS_RULE_CONFIG, run_chips_rule_backtests
        for rule_name, df in run_chips_rule_backtests(args.backtest_chips).items():
            print(f"\n### 籌碼規則：{rule_name}")
            config = CHIPS_RULE_CONFIG[rule_name]
            print_backtest_summary(
                df,
                skip_no_fill=config["skip_no_fill"],
                success_direction=config["success_direction"],
            )
    elif args.backtest_patterns:
        from screener.patterns import backtest_patterns
        backtest_patterns(days=args.backtest_patterns)
    elif args.backtest_patterns_rr:
        from screener.patterns import backtest_patterns_rr
        backtest_patterns_rr(days=args.backtest_patterns_rr, mfe_qual=args.mfe_qual, max_dd=args.max_dd, start_date=args.start_date)
    elif args.update_shareholder:
        _update_shareholder()
    elif args.backfill_shareholder:
        _backfill_shareholder(weeks=args.backfill_shareholder)
    elif args.update_insider_holdings:
        _update_insider_holdings_db(realtime=False, force=True)    # 補「該到齊月份」還缺的股票
    elif args.update_fundamentals:
        _update_fundamentals()
    elif args.backfill_fundamentals is not None:
        _backfill_fundamentals(start_year=args.backfill_fundamentals)
    elif args.reimport:
        from screener.database import reimport_db
        init_db()
        n = reimport_db()
        logger.info("=== reimport 完成：%d 筆 ===", n)
    elif args.full_rebuild:
        _full_rebuild(months=args.months, workers=args.workers)
    elif args.publish_recommend:
        publish_recommend(push=not args.no_push, summary_path=args.summary_json)
    else:
        try:
            run(realtime=args.realtime, push=not args.no_push, summary_path=args.summary_json,
                require_today=args.require_today)
        except PricesNotReadyError as exc:
            logger.error("中止本次流程，不寫入、不 push：%s", exc)
            print(exc, file=sys.stderr)      # 最後一行 stderr＝失敗通知的原因
            sys.exit(EXIT_PRICES_NOT_READY)
