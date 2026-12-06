"""每個交易日 08:00「開盤前」Telegram（2026-12-06 Cody）：台指期夜盤＋美股收盤＋台積電 ADR 折溢價。

不跑 main.py、不寫 DB：夜盤抓期交所網站（scrapers.taifex），美股抓 Yahoo（scrapers.us_market，只准美股／ADR／匯率），
台積電台股收盤從 DB 唯讀讀。哪一段抓不到就寫哪一段沒取得，其他照發。
"""
import logging
import time
from datetime import date

import duckdb

logger = logging.getLogger(__name__)

ADR_SHARES = 5  # 1 股 TSM ADR = 5 股 2330
_US_ROWS = ("^SOX", "^IXIC", "^GSPC")
_WEEKDAYS = "一二三四五六日"


def tw_close(stock_id: str = "2330", db_path: str = "data/screener.db", retries: int = 3,
             wait_sec: float = 20, sleep=time.sleep) -> dict | None:
    """最新一天的台股收盤 {date, close}。08:00 推薦發布可能正在寫 DB（唯讀開不起來），等一下再試。"""
    for attempt in range(retries):
        try:
            con = duckdb.connect(db_path, read_only=True)
            try:
                row = con.execute("SELECT date, close FROM daily_prices WHERE stock_id = ? AND close IS NOT NULL "
                                  "ORDER BY date DESC LIMIT 1", [stock_id]).fetchone()
            finally:
                con.close()
            return {"date": row[0].isoformat(), "close": row[1]} if row else None
        except duckdb.IOException as exc:
            logger.warning("讀 %s 台股收盤失敗（第 %d 次）：%s", stock_id, attempt + 1, exc)
            if attempt + 1 < retries:
                sleep(wait_sec)
    return None


def build_morning_brief(today: date, fetch_night, fetch_us, read_tw_close) -> dict:
    """各段資料；抓取失敗記 error，不讓一段失敗拖垮整則訊息。"""
    brief = {"today": today.isoformat()}
    try:
        brief["night"] = fetch_night(today)
    except Exception as exc:  # 網站改版、逾時都算：訊息寫「沒取得」
        logger.warning("夜盤抓取失敗：%s", exc)
        brief["night_error"] = str(exc)
    try:
        brief["us"] = fetch_us()
    except Exception as exc:
        logger.warning("美股抓取失敗：%s", exc)
        brief["us"] = {}
    brief["tw_2330"] = read_tw_close()
    return brief


def _md(iso: str) -> str:
    return f"{int(iso[5:7])}/{int(iso[8:10])}"


def _night_lines(brief: dict) -> list[str]:
    if "night_error" in brief:
        return ["台指期夜盤：期交所資料未取得"]
    n = brief.get("night")
    if not n:
        return []  # 前一天沒有夜盤（連假後），只發美股
    pct = f"，{n['change_pct']:+.2f}%" if n.get("change_pct") is not None else ""
    return [
        f"台指期夜盤（{_md(n['session_date'])} 15:00～隔天 05:00，近月 {n['contract']}）",
        f"收盤 {n['close']:,}，比日盤結算 {n['change']:+,} 點{pct}",
        f"最高 {n['high']:,}／最低 {n['low']:,}，成交量 {n['volume']:,} 口",
    ]


def _adr_line(brief: dict) -> str | None:
    us = brief.get("us") or {}
    tsm, fx, tw = us.get("TSM"), us.get("TWD=X"), brief.get("tw_2330")
    if not tsm:
        return None
    if not fx or not tw:
        return "ADR 折溢價：" + ("匯率" if not fx else "台股 2330 收盤") + "未取得"
    rate = fx.get("price") or fx["close"]
    per_share = tsm["close"] * rate / ADR_SHARES
    premium = (per_share / tw["close"] - 1) * 100
    word = "溢價" if premium >= 0 else "折價"
    return (f"ADR 換算每股 {per_share:,.0f} 元，比台股 2330 收盤 {tw['close']:,.0f} 元（{_md(tw['date'])}）"
            f"{word} {abs(premium):.1f}%（匯率 {rate:.2f}）")


def _us_lines(brief: dict) -> list[str]:
    from scrapers.us_market import ALLOWED_SYMBOLS
    us = brief.get("us") or {}
    got = [us[s] for s in (*_US_ROWS, "TSM") if us.get(s)]
    if not got:
        return ["美股資料未取得"]
    latest = max(q["date"] for q in got)
    lines = [f"美股（美東 {_md(latest)} 收盤）"]
    for sym in (*_US_ROWS, "TSM"):
        q, name = us.get(sym), ALLOWED_SYMBOLS[sym]
        if not q:
            lines.append(f"{name}：未取得")
            continue
        stale = f"（{_md(q['date'])}）" if q["date"] != latest else ""
        unit = " 美元" if sym == "TSM" else ""
        lines.append(f"{name} {q['close']:,.2f}{unit}（{q['change_pct']:+.2f}%）{stale}")
    adr = _adr_line(brief)
    if adr:
        lines.append(adr)
    return lines


def compose_morning_message(brief: dict) -> str:
    d = date.fromisoformat(brief["today"])
    lines = [f"台股開盤前｜{_md(brief['today'])}（{_WEEKDAYS[d.weekday()]}）"]
    night = _night_lines(brief)
    if night:
        lines += ["", *night]
    lines += ["", *_us_lines(brief)]
    return "\n".join(lines)
