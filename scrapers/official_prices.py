"""
官方逐日全市場行情回補（實際成交價）：一天抓兩次——上市 TWSE MI_INDEX、上櫃 TPEx 每日收盤行情。

為什麼（2026-10-24）：Yahoo 就算 auto_adjust=False，配股／減資／面額變更事件之前的價格仍被分割調整
（bug-reports：6415 2020-01-02 Yahoo 256.25 vs 官方 1025），Cody 決定行情改走官方來源重建。
逐股逐月的 STOCK_DAY 要 4 萬多次請求，逐日全市場 82 個月約 3,300 次。

設計：
- 由舊到新逐日處理，每天抓完立刻寫 data/daily_prices/<日期>.csv（整檔覆寫、只留股票池），
  CSV 多一欄 source=official（匯入 SQL 是指定欄位，不受影響）。
- 可中斷續跑：當天 CSV 已是 source=official 就跳過；被擋（TWSEBlockedError／TPExBlockedError）就停，
  已寫的保留，下次重跑接著做。
- 兩個市場都回「不是這天的資料」→ 休市：刪掉那天既有的 CSV（之前寫進去的複本或 Yahoo 佔位列）。
- 無成交（收盤 '--'）的股票不寫列（停牌期間不再出現假列）。
- 漲跌：官方有正負號就用官方（以參考價為基準）。除權息日官方不給數字（上市 'X'、上櫃 '除息'）：
  上櫃用前一天的「次日參考價」算（參考價口徑，CSV 多存一欄 next_ref）；上市 MI_INDEX 沒有參考價，
  用 scrapers/twse_events.py 的官方事件參考價（除權息／減資／變更面額，2026-10-26 起）；
  事件表沒有的才退回前一交易日收盤反推。
- 休市判斷以交易日行事曆為準：官方兩邊都回空、但行事曆說是交易日（還沒公布或 API 偶發空回應）就不刪。
"""
import logging
import re
import shutil
import time
from datetime import date, timedelta
from pathlib import Path

import pandas as pd
import requests
import urllib3

from scrapers.chips import (
    TPExBlockedError,
    TWSEBlockedError,
    _HEADERS_TPEX,
    _HEADERS_TWSE,
    _check_twse_response,
)

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)
logger = logging.getLogger(__name__)

TWSE_MI_INDEX_URL = "https://www.twse.com.tw/rwd/zh/afterTrading/MI_INDEX"
TPEX_DAILY_QUOTES_URL = "https://www.tpex.org.tw/www/zh-tw/afterTrading/dailyQuotes"
SOURCE_TAG = "official"
MAX_MISSING = 0.03     # 平常每天沒成交的約 1%；2020 年以來最多 1.52%（2020-04-06）


def _num(val) -> float | None:
    """'1,234.5' → 1234.5；'--'、空字串、HTML 殘骸等回 None。"""
    s = re.sub(r"<[^>]*>", "", str(val)).replace(",", "").strip()
    try:
        return float(s)
    except ValueError:
        return None


def _row(sid, name, open_, high, low, close, change, volume_shares, next_ref=None) -> dict:
    return {
        "stock_id": sid, "stock_name": name,
        "open": open_, "high": high, "low": low, "close": close,
        "change": change, "volume": int(volume_shares or 0) // 1000, "next_ref": next_ref,
    }


def parse_twse_mi_index(data: dict, trade_date: date) -> list | None:
    """MI_INDEX（type=ALLBUT0999）→ 個股列；回應不是這天（休市）回 None。
    依欄位名稱找「每日收盤行情」那張表，欄位變動時拋 ValueError。"""
    if data.get("stat") != "OK" or str(data.get("date", "")) != trade_date.strftime("%Y%m%d"):
        return None
    tables = data.get("tables") or []
    table = next((t for t in tables if "證券代號" in (t.get("fields") or []) and "收盤價" in t["fields"]), None)
    if table is None:
        raise ValueError(f"MI_INDEX {trade_date}：找不到個股收盤行情表")
    f = {name: i for i, name in enumerate(table["fields"])}
    need = ["證券代號", "證券名稱", "成交股數", "開盤價", "最高價", "最低價", "收盤價", "漲跌(+/-)", "漲跌價差"]
    missing = [n for n in need if n not in f]
    if missing:
        raise ValueError(f"MI_INDEX {trade_date}：缺欄位 {missing}")
    rows = []
    for r in table.get("data") or []:
        close = _num(r[f["收盤價"]])
        if close is None or close <= 0:
            continue  # 無成交
        sign_raw = re.sub(r"<[^>]*>", "", str(r[f["漲跌(+/-)"]])).strip()
        diff = _num(r[f["漲跌價差"]])
        if "X" in sign_raw.upper() or diff is None:
            change = None  # 除權息：交給前一日收盤反推
        else:
            change = -diff if "-" in sign_raw else diff
        rows.append(_row(
            str(r[f["證券代號"]]).strip(), str(r[f["證券名稱"]]).strip(),
            _num(r[f["開盤價"]]), _num(r[f["最高價"]]), _num(r[f["最低價"]]), close,
            change, _num(r[f["成交股數"]]),
        ))
    return rows


def parse_tpex_daily_quotes(data: dict, trade_date: date) -> list | None:
    """TPEx 每日收盤行情 → 個股列；回應不是這天（休市）回 None。依欄位名稱取值，欄位變動時拋 ValueError。"""
    if str(data.get("stat", "")).lower() != "ok" or str(data.get("date", "")) != trade_date.strftime("%Y%m%d"):
        return None
    tables = data.get("tables") or []
    if not tables or not tables[0].get("data"):
        return None
    fields = [re.sub(r"\s", "", str(x)) for x in (tables[0].get("fields") or [])]
    f = {name: i for i, name in enumerate(fields)}
    need = ["代號", "名稱", "收盤", "漲跌", "開盤", "最高", "最低", "成交股數"]
    missing = [n for n in need if n not in f]
    if missing:
        raise ValueError(f"TPEx 每日收盤行情 {trade_date}：缺欄位 {missing}（實際 {fields}）")
    i_ref = f.get("次日參考價")
    rows = []
    for r in tables[0]["data"]:
        close = _num(r[f["收盤"]])
        if close is None or close <= 0:
            continue
        rows.append(_row(
            str(r[f["代號"]]).strip(), str(r[f["名稱"]]).strip(),
            _num(r[f["開盤"]]), _num(r[f["最高"]]), _num(r[f["最低"]]), close,
            _num(r[f["漲跌"]]), _num(r[f["成交股數"]]),
            _num(r[i_ref]) if i_ref is not None else None,
        ))
    return rows


RETRY_WAITS = (5, 15, 30, 60)  # 網路錯誤（連線中斷、IncompleteRead、逾時）重試前等待秒數
# 2026-10-24 TPEx 一天內連斷好幾次，(5, 15) 撐不住、停在 2022-02-09，拉長成 4 次共約 2 分鐘


def _get_with_retry(url: str, params: dict, headers: dict):
    """requests.get，網路層錯誤重試 len(RETRY_WAITS) 次；仍失敗就把最後的例外拋出去。
    （2026-10-24 Cody 跑到第 100 天時 TPEx 回 ChunkedEncodingError，整支程式中斷、沒有 reimport。）"""
    for wait in (*RETRY_WAITS, None):
        try:
            return requests.get(url, params=params, headers=headers, timeout=30, verify=False)
        except requests.RequestException as exc:
            if wait is None:
                raise
            logger.warning("%s 網路錯誤，%d 秒後重試：%s", url.rsplit("/", 1)[-1], wait, exc)
            time.sleep(wait)


def fetch_twse_day(trade_date: date) -> list | None:
    resp = _get_with_retry(
        TWSE_MI_INDEX_URL,
        {"date": trade_date.strftime("%Y%m%d"), "type": "ALLBUT0999", "response": "json"},
        _HEADERS_TWSE,
    )
    _check_twse_response(resp)
    return parse_twse_mi_index(resp.json(), trade_date)


def fetch_tpex_day(trade_date: date) -> list | None:
    resp = _get_with_retry(
        TPEX_DAILY_QUOTES_URL,
        {"date": trade_date.strftime("%Y/%m/%d"), "response": "json"},
        _HEADERS_TPEX,
    )
    ctype = resp.headers.get("Content-Type", "")
    if resp.status_code != 200 or "json" not in ctype.lower():
        raise TPExBlockedError(f"TPEx 疑似封鎖（status={resp.status_code}, content-type={ctype!r}）")
    return parse_tpex_daily_quotes(resp.json(), trade_date)


def is_official_csv(path: Path) -> bool:
    if not path.exists():
        return False
    try:
        df = pd.read_csv(path, usecols=lambda c: c == "source", dtype=str)
    except (ValueError, pd.errors.EmptyDataError):
        return False
    return "source" in df.columns and not df.empty and (df["source"] == SOURCE_TAG).all()


def _base_from_csv(path: Path) -> dict:
    """某天 CSV → {stock_id: 隔天漲跌基準}：有次日參考價用參考價，沒有用收盤。"""
    df = pd.read_csv(path, dtype={"stock_id": str})
    base = dict(zip(df["stock_id"], df["close"]))
    if "next_ref" in df.columns:
        base.update({k: v for k, v in zip(df["stock_id"], df["next_ref"]) if pd.notna(v) and v > 0})
    return base


def _previous_csv(output_dir: Path, before: date) -> Path | None:
    return max((p for p in output_dir.glob("*.csv") if p.stem < before.isoformat()), default=None)


def _prev_bases(output_dir: Path, before: date) -> dict:
    """續跑時：取 before 之前最近一個 CSV，當除權息日算漲跌的基準。"""
    earlier = _previous_csv(output_dir, before)
    return _base_from_csv(earlier) if earlier else {}


def _bases_from_rows(rows: list) -> dict:
    return {r["stock_id"]: (r.get("next_ref") or r["close"]) for r in rows}


def finalize_rows(rows: list, prev_base: dict, universe: set, day_refs: dict | None = None) -> list:
    """只留股票池；有官方事件參考價（day_refs：{股號: 參考價}）的漲跌一律以它為基準，其餘補上缺的漲跌
    （前一天的次日參考價，沒有就前一日收盤）並算漲跌幅。回傳新 list，不改 rows。"""
    day_refs = day_refs or {}
    out = []
    for r in rows:
        if r["stock_id"] not in universe:
            continue
        change = r["change"]
        prev = prev_base.get(r["stock_id"])
        # 上櫃（有次日參考價欄）官方自己給了漲跌就用官方的：減資、變更面額當天官方以開始交易基準價計算
        if r["stock_id"] in day_refs and (change is None or r.get("next_ref") is None):
            change = round(r["close"] - day_refs[r["stock_id"]], 2)
        elif change is None and prev:
            change = round(r["close"] - prev, 2)
        elif change is None:      # 沒有任何基準：不寫，不能寫成 0%（6230 2026-12-29）
            logger.warning("%s 算不出漲跌（官方沒給、也沒有參考價），這檔不寫", r["stock_id"])
            continue
        base = r["close"] - change
        out.append({
            **r,
            "change": change,
            "change_pct": round(change / base * 100, 2) if base else 0.0,
            "source": SOURCE_TAG,
        })
    return out


def _auction_bases(day: date, rows: list, known) -> dict:
    """官方沒給漲跌、手上也沒有參考價的上市股：查證交所當天的開盤競價基準（TWT84U）。查不到就沒有。"""
    from scrapers.twse_events import fetch_outlier_bases

    targets = [(day.isoformat(), r["stock_id"]) for r in rows if r["change"] is None and r["stock_id"] not in known]
    if not targets:
        return {}
    try:
        return {r["stock_id"]: r["base"] for r in fetch_outlier_bases(targets, sleep_sec=0)}
    except (KeyError, IndexError, TypeError, AttributeError) as exc:      # 官方改格式：當成查不到，由呼叫端決定停或略過
        raise ValueError(f"開盤競價基準格式不對：{type(exc).__name__}: {exc}") from exc


def _is_partial(ids: set, reference: Path | None, universe: set) -> bool:
    """官方只回一部分：對照的收盤檔（原檔，沒有就前一個收盤檔）裡的股票少了 MAX_MISSING 以上。"""
    if reference is None:
        return False
    want = set(pd.read_csv(reference, dtype={"stock_id": str})["stock_id"]) & universe
    return bool(want) and len(want - ids) > len(want) * MAX_MISSING


def live_refs(quotes: pd.DataFrame) -> dict:
    """報價自帶的參考價 {股號: close − change}。只認即時來源（有 time 欄）與已存的官方收盤檔（有 source 欄），
    其他來源的漲跌不可靠，回空的。"""
    if not {"time", "source"} & set(quotes.columns):
        return {}
    known = quotes.dropna(subset=["close", "change"])
    return dict(zip(known["stock_id"], (known["close"] - known["change"]).round(4)))


def fetch_official_close(trade_date: date, quotes: pd.DataFrame, universe: set,
                         day_refs: dict | None = None) -> pd.DataFrame | None:
    """收盤那輪寫進收盤檔的行情：上市＋上櫃官方每日收盤。任何一邊還沒公布這天的資料就回 None（呼叫端等下一輪）。
    quotes＝這天的即時報價，只拿它的參考價（close − change）當除權息日的漲跌基準；官方平常日自己有漲跌。
    不是即時來源的報價不能當基準（備援 API 除權息日把漲跌補成 0），見 live_refs。
    缺基準而沒寫的股票放在回傳表的 attrs["no_ref"]，呼叫端要發警告。
    即時報價不能當收盤：最後一盤沒成交時沒有成交價，只剩買賣掛單（2026-12-29：78 檔收盤跟官方不同）。"""
    markets = [fetch_twse_day(trade_date), fetch_tpex_day(trade_date)]
    if not all(markets):
        return None
    refs = live_refs(quotes)
    known = refs.keys() | (day_refs or {}).keys()
    rows = [r for market in markets for r in market if r["stock_id"] in universe]
    try:
        refs = {**refs, **_auction_bases(trade_date, [r for r in markets[0] if r["stock_id"] in universe], known)}
    except (TWSEBlockedError, requests.RequestException, ValueError) as exc:
        logger.warning("開盤競價基準查不到：%s: %s", type(exc).__name__, exc)
    known = refs.keys() | (day_refs or {}).keys()
    unknown = [r["stock_id"] for r in rows if r["change"] is None and r["stock_id"] not in known]
    if unknown:
        logger.warning("除權息日沒有參考價，算不出漲跌，這輪不寫：%s", "、".join(unknown))
    out = pd.DataFrame(finalize_rows([r for r in rows if r["stock_id"] not in unknown], refs, universe, day_refs))
    if out.empty:
        return None
    live = out["stock_id"].map(dict(zip(quotes["stock_id"], quotes["close"])))
    logger.info("官方收盤：%d 檔；即時報價跟官方收盤不同的 %d 檔，已用官方",
                len(out), int(((live - out["close"]).abs() > 1e-6).sum()))
    out = out.assign(quote_date=trade_date.strftime("%Y%m%d"))
    out.attrs["no_ref"] = unknown
    return out


def _refs_by_day(event_refs: dict) -> dict:
    """{(日期, 股號): 參考價} → {日期: {股號: 參考價}}。"""
    out: dict = {}
    for (day, sid), ref in event_refs.items():
        out.setdefault(day, {})[sid] = ref
    return out


def repair_event_changes(event_refs: dict, output_dir: str = "data/daily_prices") -> dict:
    """一次性修復（bug-reports 2026-10-26 🟡1）：事件日 CSV 的 change／change_pct 改成以官方參考價為基準，
    其他欄位不動。改之前整份備份。回傳 {"files": 改了幾個 CSV, "rows": 改了幾列}。"""
    from scrapers.backfill import backup_price_csvs

    out_dir = Path(output_dir)
    targets = [(out_dir / f"{d}.csv", refs) for d, refs in sorted(_refs_by_day(event_refs).items())
               if (out_dir / f"{d}.csv").exists()]
    stats = {"files": 0, "rows": 0}
    if not targets:
        return stats
    backup_price_csvs(out_dir)
    for path, refs in targets:
        df = pd.read_csv(path, dtype={"stock_id": str})
        hit = df["stock_id"].isin(refs.keys())
        if not hit.any():
            continue
        ref = df.loc[hit, "stock_id"].map(refs)
        diff = df.loc[hit, "close"] - ref
        df.loc[hit, "change"] = diff.round(2)
        df.loc[hit, "change_pct"] = (diff / ref * 100).round(2)
        df.to_csv(path, index=False, encoding="utf-8-sig")
        stats["files"] += 1
        stats["rows"] += int(hit.sum())
    logger.info("事件日漲跌修復：改了 %d 個 CSV、%d 列", stats["files"], stats["rows"])
    return stats


def _keep_replaced(path: Path) -> None:
    """覆寫前把原檔留底。已有官方檔時 backup_price_csvs 不會再整份備份（2026-12-30 補正前才發現）。"""
    if path.exists():
        kept = path.parent.with_name(path.parent.name + "_replaced")
        kept.mkdir(exist_ok=True)
        shutil.copy2(path, kept / f"{path.stem}.{time.strftime('%Y%m%d%H%M%S')}.csv")


def backfill_official_prices(
    stock_ids: list,
    start: date,
    end: date = None,
    output_dir: str = "data/daily_prices",
    sleep_sec: float = 4.0,
    event_refs: dict | None = None,
    refetch: bool = False,
) -> dict:
    """refetch：已是官方的收盤檔也重抓（隔天核對發現官方更正、或缺股票時用）。
    覆寫前會把原檔留一份在 <output_dir>_replaced/。比原檔（沒有就前一個收盤檔）少 3% 以上的股票＝官方只回一部分，這天不寫。
    由 start 到 end 逐日抓官方全市場行情寫 CSV。event_refs＝上市事件參考價（scrapers.twse_events.load_event_refs）。
    回傳 {"written", "skipped", "holidays", "partial", "stopped"}。"""
    from config import is_trading_day
    from scrapers.backfill import backup_price_csvs

    end = end or date.today() - timedelta(days=1)  # 今天收盤資料可能還沒公布
    out_dir = Path(output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    universe = set(stock_ids)
    refs_by_day = _refs_by_day(event_refs or {})
    # 會逐日覆寫既有 CSV，先整份複製一份；已經有官方 CSV 代表是續跑，不再備份
    # （每次都備份會把「開跑前的原始狀態」輪替掉，備份只留最近幾份）
    if not any(is_official_csv(p) for p in out_dir.glob("*.csv")):
        backup_price_csvs(out_dir)
    prev_close = _prev_bases(out_dir, start)
    stats = {"written": 0, "skipped": 0, "holidays": 0, "partial": 0, "stopped": None}

    d = start
    while d <= end:
        path = out_dir / f"{d.isoformat()}.csv"
        if d.weekday() >= 5:
            d += timedelta(days=1)
            continue
        if is_official_csv(path) and not refetch:
            prev_close.update(_base_from_csv(path))
            stats["skipped"] += 1
            d += timedelta(days=1)
            continue
        if stats["written"] == stats["holidays"] == stats["partial"] == 0:
            logger.info("已是官方跳過 %d 天，從 %s 開始抓（每 5 天回報一次進度）", stats["skipped"], d.isoformat())
        try:
            twse = fetch_twse_day(d)
            time.sleep(sleep_sec)
            tpex = fetch_tpex_day(d)
        except (TWSEBlockedError, TPExBlockedError, requests.RequestException, ValueError) as exc:
            # 被擋、重試後仍網路錯誤、欄位格式對不上：都停下來（不崩潰），讓呼叫端照常 reimport
            logger.error("官方行情停在 %s（已寫的保留，重跑會接著做）：%s: %s", d.isoformat(), type(exc).__name__, exc)
            stats["stopped"] = d.isoformat()
            break
        if twse is None and tpex is None and is_trading_day(d.isoformat()):
            logger.warning("%s 官方兩邊都沒資料，但行事曆是交易日（尚未公布或偶發空回應），不動既有 CSV", d.isoformat())
            stats["partial"] += 1
        elif twse is None and tpex is None:
            if path.exists():
                path.unlink()
                logger.info("%s 休市，刪除既有 CSV（複本或 Yahoo 佔位列）", d.isoformat())
            stats["holidays"] += 1
        elif twse is None or tpex is None:
            # 兩市場休市日相同，只有一邊有資料代表另一邊這次沒抓到：不寫（寫了會被標成官方而永遠不重抓）
            logger.warning("%s 只有%s有資料，這天先不寫，重跑時再抓", d.isoformat(), "上櫃" if twse is None else "上市")
            prev_close.update(_bases_from_rows(twse or tpex))
            stats["partial"] += 1
        elif _is_partial({r["stock_id"] for r in twse + tpex}, path if path.exists() else _previous_csv(out_dir, d), universe):
            logger.warning("%s 官方只回一部分（上市 %d、上櫃 %d 檔），這天先不寫", d.isoformat(), len(twse), len(tpex))
            stats["partial"] += 1
        else:
            # 原檔是即時報價時，用它當天的參考價當基準，比前一筆收盤準（6230 2026-12-29：+1.18%，用前收會變 +2.38%）
            day_refs = live_refs(pd.read_csv(path, dtype={"stock_id": str})) if path.exists() else {}
            events = refs_by_day.get(d.isoformat(), {})
            try:
                day_refs.update(_auction_bases(d, [r for r in twse if r["stock_id"] in universe],
                                               day_refs.keys() | events.keys()))
            except (TWSEBlockedError, requests.RequestException, ValueError) as exc:
                logger.error("官方行情停在 %s（開盤競價基準查不到，重跑會接著做）：%s: %s", d.isoformat(), type(exc).__name__, exc)
                stats["stopped"] = d.isoformat()
                break
            rows = finalize_rows(twse + tpex, {**prev_close, **day_refs}, universe, events)
            _keep_replaced(path)
            pd.DataFrame(rows).to_csv(path, index=False, encoding="utf-8-sig")
            prev_close.update(_bases_from_rows(rows))
            stats["written"] += 1
            if stats["written"] % 5 == 0:  # 一天約 10 秒，每 5 天回報一次，免得看起來像卡住
                logger.info("官方行情：已寫到 %s（%d 天）", d.isoformat(), stats["written"])
        time.sleep(sleep_sec)
        d += timedelta(days=1)
    logger.info("官方行情回補結束：寫入 %d 天、已是官方跳過 %d 天、休市 %d 天、只抓到一邊 %d 天%s",
                stats["written"], stats["skipped"], stats["holidays"], stats["partial"],
                f"、被擋停在 {stats['stopped']}" if stats["stopped"] else "")
    return stats
