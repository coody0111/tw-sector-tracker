"""富邦證券（MoneyDJ 系統）券商分點前 15 買超／賣超（規格 docs/design/specs/2026-12-07-branch-exit.md §7）。

唯一准連富邦的檔（tests/test_data_source_boundary.py 擋）；只抓分點，不抓股價。非官方來源，
頁面改版就會讀不到——解析不到表頭直接丟 FubonLayoutError，不要猜。
"""
import logging
import re
import time
from datetime import date

import requests

logger = logging.getLogger(__name__)

# 舊主機 fubon-ebrokerdj 2026-12-30 起回 410；新主機 12-31 比對 7717 存檔 30 筆差 0
BASE_URL = "https://ebroker-dj.fbs.com.tw/z/zc/zco/zco.djhtm"
REQUEST_GAP_SECONDS = 1.0        # 每次請求至少間隔（規格 §7）
TIMEOUT_SECONDS = 20
# 富邦會擋 python-requests 的預設 User-Agent（403）。用誠實標明身分的 UA，不冒充瀏覽器
# （2026-12-07 Cody 選擇；這個 UA 實測回 200）。被擋了就停，不改成假瀏覽器繞過。
HEADERS = {"User-Agent": "tw-sector-tracker/1.0 (personal research script; 1 req/s)"}
_HEADER = "買超券商"
_EMPTY = "查無"                  # 當天沒成交／停牌：頁面寫「查無(代號)券商分點-進出明細」
_NUM = re.compile(r"^-?[\d,]+$")
_last_request = 0.0


class FubonFetchError(Exception):
    """連線失敗、非 200。"""


class FubonLayoutError(Exception):
    """頁面版面跟預期不同（富邦改版）。"""


def range_url(stock_id: str, start: date, end: date) -> str:
    d = lambda x: f"{x.year}-{x.month}-{x.day}"  # noqa: E731  富邦網址日期不補 0
    return f"{BASE_URL}?a={stock_id}&e={d(start)}&f={d(end)}"


def _cells(tr: str) -> list[str]:
    return [re.sub(r"<[^>]+>|&nbsp;", "", c).strip() for c in re.findall(r"<td[^>]*>(.*?)</td>", tr, re.S | re.I)]


def parse_page(html: str) -> list[dict]:
    """一頁 → [{side, rank, broker, buy, sell, net}]；張數，賣超那邊 net 為負。一列 10 格：左 5 買超、右 5 賣超。"""
    if _HEADER not in html:
        raise FubonLayoutError("找不到「買超券商」表頭")
    rows, rank = [], {"buy": 0, "sell": 0}
    for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", html, re.S | re.I):
        cells = _cells(tr)
        for side, k in (("buy", 0), ("sell", 5)):
            seg = cells[k:k + 5]
            if len(seg) == 5 and seg[0] and all(_NUM.match(x) for x in seg[1:4]):
                buy, sell, amount = (int(x.replace(",", "")) for x in seg[1:4])
                rank[side] += 1
                rows.append({"side": side, "rank": rank[side], "broker": seg[0], "buy": buy, "sell": sell,
                             "net": amount if side == "buy" else -amount})
    if not rows and _EMPTY not in html:
        raise FubonLayoutError("有表頭但讀不到分點列")
    return rows


def _throttle() -> None:
    global _last_request
    wait = REQUEST_GAP_SECONDS - (time.monotonic() - _last_request)
    if wait > 0:
        time.sleep(wait)
    _last_request = time.monotonic()


def fetch_range(stock_id: str, start: date, end: date, session=None) -> list[dict]:
    """抓一個區間（含頭尾）的前 15 買超＋前 15 賣超。失敗丟 FubonFetchError／FubonLayoutError，呼叫端決定要不要略過。"""
    _throttle()
    sess = session or requests
    try:
        r = sess.get(range_url(stock_id, start, end), timeout=TIMEOUT_SECONDS, headers=HEADERS)
    except requests.RequestException as exc:
        raise FubonFetchError(f"{stock_id} {start}～{end} 連線失敗：{exc}") from exc
    if r.status_code != 200:
        raise FubonFetchError(f"{stock_id} {start}～{end} HTTP {r.status_code}")
    return parse_page(r.content.decode("big5", errors="replace"))
