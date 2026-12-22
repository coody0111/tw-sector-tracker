"""
盤中即時行情（mis.twse.com.tw）

支援 TWSE 上市（tse_）與 TPEx 上市（otc_）股票，
每次呼叫約 3-5 秒可取得全部 1040 支的即時報價。

欄位說明（TWSE mis API）：
  z  — 最近成交價（活躍時段有值；無近期成交時回 "-"）
  y  — 昨收
  o  — 今開
  h  — 今高
  l  — 今低
  v  — 成交張數（千股）
  b  — 五檔買價（"_" 分隔）
  a  — 五檔賣價（"_" 分隔）
  t  — 最新時間
  d  — 報價所屬交易日（YYYYMMDD）
  ex — 掛牌市場 tse / otc
"""
import logging
import math
import time
from datetime import datetime
from typing import List

import pandas as pd
import requests

logger = logging.getLogger(__name__)

_REALTIME_URL = "https://mis.twse.com.tw/stock/api/getStockInfo.jsp"
_INIT_URL = "https://mis.twse.com.tw/stock/index.jsp"
_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36"
    ),
    "Referer": "https://mis.twse.com.tw/stock/index.jsp",
}
_BATCH = 40  # 每次請求的股票數
# 2026-12-22：12/15 起盤中幾乎每輪 80 檔（＝160 個 ex_ch，每檔 tse_／otc_ 各帶一次）的批次全部逾時或回 HTML，
# 只有 1 檔的最後一批輪輪成功，13:40 收盤後又全部抓得到 → mis 盤中擋大請求。改成知道市場的只帶一個前綴、每批 40 檔
# （40 個 ex_ch，原本的 1/4）。不知道市場的照舊兩個前綴都帶。
_PREFIX = {"TWSE": "tse", "TPEx": "otc"}


def _best_price(item: dict) -> float | None:
    """
    取即時最佳價格。
    當 z="-"（漲停/跌停鎖死，無最近成交）時，掃描五檔買賣價找第一個有效值。
    price = 0 表示尚未開盤或停牌，回 None 略過。
    """
    def _parse(s: str) -> float | None:
        try:
            v = float(s.replace(",", ""))
            return v if v > 0 else None
        except (ValueError, AttributeError):
            return None

    def _first_valid_in_levels(price_str: str) -> float | None:
        if not price_str or price_str in ("-", "---"):
            return None
        for p in price_str.split("_"):
            v = _parse(p)
            if v:
                return v
        return None

    # 最近成交價（正常盤中）
    z = item.get("z", "-")
    if z and z != "-":
        v = _parse(z)
        if v:
            return v

    # z="-" 表示鎖漲/跌停：掃描買方五檔（漲停時買方有掛單）
    v = _first_valid_in_levels(item.get("b", ""))
    if v:
        return v

    # 再掃描賣方五檔（跌停時賣方有掛單）
    v = _first_valid_in_levels(item.get("a", ""))
    if v:
        return v

    # fallback: 今日最高（漲停時 h = 漲停價）
    v = _parse(item.get("h", "-") or "-")
    if v:
        return v

    # 最後 fallback: 今開
    return _parse(item.get("o", "-") or "-")


def _field(item: dict, key: str) -> float | None:
    """取 msgArray 裡的數值欄位，"-"／空／無法解析一律 None。"""
    v = item.get(key, "-")
    try:
        return float(v.replace(",", "")) if v and v != "-" else None
    except (ValueError, AttributeError):
        return None


def _clamp_to_day_range(price: float, high: float | None, low: float | None) -> float:
    """把收盤價夾回當日成交區間 [low, high]。

    `_best_price()` 在 z="-"（無最近成交）時會退而取買賣五檔的**掛單價**。對「漲停
    鎖死」那是正確的（買方掛單價就是漲停價），但對「當天幾乎沒成交」的冷門股就會
    拿掛單價當收盤價，跟同一列的 OHLC 不同源、對不起來：

        8101  2026-08-31  open=high=low=12.4  close=11.55  volume=1

    那唯一 1 張成交在 12.4，close 卻取了買方掛單 11.55，change_pct 因此失真。
    只要當天有成交（h/l 才會有值），依定義收盤價必落在 [low, high] 內，所以夾回去
    是安全的修正；完全沒成交時（h/l 是 None、量 0）呼叫端整列不寫（2026-11-03 起）。
    （2026-08-31 稽核：全庫 76 筆 close 落在區間外，皆為 volume ≤ 14 的冷門股。）
    """
    if high is None or low is None or high < low:
        return price
    return min(max(price, low), high)


BATCH_RETRY_WAITS = (2, 5)   # 失敗批次重試前等待秒數（2026-10-30：mis 逾時變多，10-27～10-29 每天 41～49 批失敗且不重試）
RETRY_BUDGET_SEC = 90        # 整輪花超過這麼久就不再重試（Debugger：每次逾時 10 秒，13 批全逾時會從 ~130 秒拖到 481 秒）


def _get_batch(session, ex_ch: str, bi: int, total: int, retry: bool = True):
    """抓一批；網路錯誤、逾時、回應不是 JSON 時重試 len(BATCH_RETRY_WAITS) 次（retry=False 不重試），全失敗回 None。"""
    for attempt, wait in enumerate((*(BATCH_RETRY_WAITS if retry else ()), None), 1):
        try:
            resp = session.get(_REALTIME_URL, params={"ex_ch": ex_ch, "json": "1", "delay": "0"},
                               headers=_HEADERS, timeout=10)
            return resp.json()
        except Exception as exc:
            if wait is None:
                logger.warning("即時行情第 %d/%d 批失敗（已重試 %d 次）: %s", bi, total, attempt - 1, exc)
                return None
            time.sleep(wait)


def _ex_ch(batch: List[str], exchanges: dict | None) -> str:
    """知道市場的只帶該市場前綴；不知道的 tse_／otc_ 都帶，讓 API 自己對。"""
    parts = []
    for sid in batch:
        prefix = _PREFIX.get((exchanges or {}).get(sid))
        parts += [f"{prefix}_{sid}.tw"] if prefix else [f"tse_{sid}.tw", f"otc_{sid}.tw"]
    return "|".join(parts)


def _parse_batch(data: dict, rows: list, fetched_at: str = "") -> set:
    """一批回應裡的每檔股票解析成 rows 的一列（同一批同一檔只取第一筆）。
    fetched_at＝這批實際抓到的時間（HH:MM:SS）。time 欄是 mis 的 t＝最後成交時間，冷門股會比抓的時間早很多，
    沿用前一輪報價時要標「哪一輪抓的」得用 fetched_at（2026-12-03 Debugger 🟡1）。
    回傳這批回應裡出現過的股號（含沒成交、沒寫列的），用來找「前綴帶錯、API 根本沒回」的股票。"""
    seen = set()
    for item in data.get("msgArray", []):
        sid = item.get("c", "").strip()
        if not sid or sid in seen:
            continue
        seen.add(sid)

        price = _best_price(item)
        if price is None or price <= 0:
            continue

        # 先夾回當日成交區間，change/change_pct 才會跟 OHLC 一致
        day_open, day_high, day_low = (_field(item, k) for k in ("o", "h", "l"))
        # 整天沒有成交（沒有最高最低、量 0）：不寫列，跟官方回補一致（官方收盤是 ---）。
        # 原本會拿買方掛單價當收盤，例如 3064 泰偉 11/02 寫成 13.20、−9.59%，其實一張都沒成交
        # （2026-11-03 bug-reports；10/27 起 47 筆）。鎖漲跌停一定有成交（h/l 有值），不受影響。
        vol_str = item.get("v", "0")
        vol = int(float(vol_str.replace(",", ""))) if vol_str and vol_str != "-" else 0
        if vol == 0 and day_high is None and day_low is None:
            continue
        price = _clamp_to_day_range(price, day_high, day_low)

        y_str = item.get("y", "-")
        prev = float(y_str.replace(",", "")) if y_str and y_str != "-" else None
        if prev is None or prev == 0:
            continue

        change = round(price - prev, 2)
        change_pct = round(change / prev * 100, 2)

        rows.append({
            "stock_id":   sid,
            "stock_name": item.get("n", ""),
            "close":      price,
            "change":     change,
            "change_pct": change_pct,
            "volume":     vol,
            "open":       day_open,
            "high":       day_high,
            "low":        day_low,
            "time":       item.get("t", ""),
            # 報價所屬交易日（YYYYMMDD）。休市日 API 仍回最近交易日的報價，
            # main.py 用它擋掉「把前一交易日複本寫成休市日」（2026-10-22 bug-reports）
            "quote_date": item.get("d", ""),
            "fetched_at": fetched_at,
        })
    return seen


SECOND_PASS_WAIT_SEC = 3        # 第一輪失敗的批次，全部抓完後重新暖身、等一下再補抓一次
SECOND_PASS_BUDGET_SEC = 120    # 第一輪已經花超過這麼久就不補抓
FETCH_DEADLINE_SEC = 220        # 補抓途中整體超過這麼久就停（Debugger 12/02：原本最壞 402～411 秒＋其他步驟 ≈ 538，貼著盤中 540 秒上限）


def _warm_up(session) -> None:
    """先打首頁拿 session cookie。第 1 批最常失敗（2026-12-02 Debugger：run.log 第 1 批 462 次，
    回應不是 JSON），多半是 cookie 還沒拿到；失敗就再試一次。"""
    for attempt in range(2):
        try:
            session.get(_INIT_URL, headers=_HEADERS, timeout=8)
            return
        except Exception:
            if attempt == 0:
                time.sleep(1)


ROUND_SEC = 600   # 盤中排程每 10 分鐘一輪；每輪換一個起點（_batch_order）


def _batch_order(total: int, slot: int) -> List[int]:
    """這一輪送批次的順序（1-based 批號）。2026-12-03 run.log：失敗的是「送出順序」固定的位置——
    最前面 2～3 批（回應不是 JSON）跟最後 2～3 批（逾時），中間幾批多半成功；12/02 整個早上第 1、2 批幾乎輪輪失敗，
    那 160 檔一直沒報價，連「沿用前一輪」都沒得沿用。每輪把起點往後挪約半圈（步長跟批數互質，輪流走過每個起點），
    固定會失敗的位置每輪落在不同股票上，兩三輪內幾乎每檔都抓到過一次。"""
    if total <= 1:
        return list(range(1, total + 1))
    step = next((s for s in range(total // 2 + 1, total) if math.gcd(s, total) == 1), 1)
    start = (slot * step) % total
    return [(start + k) % total + 1 for k in range(total)]


def fetch_realtime_prices(stock_ids: List[str], slot: int | None = None,
                          exchanges: dict | None = None) -> pd.DataFrame:
    """
    批次查詢即時行情，回傳 DataFrame 欄位：
      stock_id, close, change, change_pct, volume, open, high, low, time, quote_date, fetched_at
    第一輪失敗的批次在最後重新暖身再補抓一次：股票池前 80 檔是 AI伺服器／IC封裝／AI晶片，
    第 1 批一失敗這幾個族群就整個從族群頁消失（2026-12-02）。
    slot：第幾輪（預設用現在時間 ÷ 10 分鐘），決定送批次的起點，見 _batch_order。批號（log 裡的「第 N 批」）
    一律指股票池裡的第 N 段，不是送出順序。
    exchanges：{股號: "TWSE"/"TPEx"}，有就只帶該市場前綴（見 _BATCH）；成功的批次裡 API 沒回的股票
    （股票池市場欄過期，例如轉上市）最後兩個前綴都帶再問一次。
    """
    session = requests.Session()
    _warm_up(session)

    rows = []
    total_batches = (len(stock_ids) + _BATCH - 1) // _BATCH
    started = time.monotonic()
    failed = []
    if slot is None:
        slot = int(time.time() // ROUND_SEC)

    order = _batch_order(total_batches, slot)
    # 每輪記送出順序：看失敗是跟著「送出位置」還是跟著「那段股票」走（Debugger 2026-12-03 🟡1）
    logger.info("即時行情：slot %d，送出順序 %s", slot, "、".join(map(str, order)))
    unanswered = []
    for n, bi in enumerate(order, 1):
        batch = stock_ids[(bi - 1) * _BATCH:bi * _BATCH]
        ex_ch = _ex_ch(batch, exchanges)
        if time.monotonic() - started > FETCH_DEADLINE_SEC:     # 小批次變多，全逾時時第一輪本身也要有上限
            failed.append((bi, ex_ch))
            continue

        data = _get_batch(session, ex_ch, bi, total_batches,
                          retry=time.monotonic() - started < RETRY_BUDGET_SEC)
        if data is None:
            failed.append((bi, ex_ch))
        else:
            seen = _parse_batch(data, rows, datetime.now().strftime("%H:%M:%S"))
            unanswered += [sid for sid in batch if sid not in seen]

        if n < total_batches:
            time.sleep(0.3)

    if failed and time.monotonic() - started < SECOND_PASS_BUDGET_SEC:
        time.sleep(SECOND_PASS_WAIT_SEC)
        _warm_up(session)
        recovered = 0
        for bi, ex_ch in failed:
            if time.monotonic() - started > FETCH_DEADLINE_SEC:
                logger.warning("即時行情：補抓超過 %d 秒，剩下的批次不補", FETCH_DEADLINE_SEC)
                break
            data = _get_batch(session, ex_ch, bi, total_batches, retry=False)
            if data is not None:
                _parse_batch(data, rows, datetime.now().strftime("%H:%M:%S"))
                recovered += 1
        logger.info("即時行情：第一輪失敗 %d 批，補抓成功 %d 批（%s）", len(failed), recovered,
                    "、".join(str(bi) for bi, _ in failed))
    elif failed:
        logger.warning("即時行情：%d 批失敗，已超過 %d 秒不補抓（%s）", len(failed), SECOND_PASS_BUDGET_SEC,
                       "、".join(str(bi) for bi, _ in failed))

    if unanswered and exchanges and time.monotonic() - started < FETCH_DEADLINE_SEC:
        got = 0
        for k in range(0, len(unanswered), _BATCH // 2):
            data = _get_batch(session, _ex_ch(unanswered[k:k + _BATCH // 2], None), 0, total_batches, retry=False)
            if data is not None:
                got += len(_parse_batch(data, rows, datetime.now().strftime("%H:%M:%S")))
        logger.info("即時行情：%d 檔 API 沒回（市場欄可能過期），兩個前綴重問回了 %d 檔（%s）",
                    len(unanswered), got, "、".join(unanswered[:10]))

    df = pd.DataFrame(rows)
    logger.info("即時行情：取得 %d 支（%d 批、%.0f 秒）", len(df), total_batches, time.monotonic() - started)
    return df
