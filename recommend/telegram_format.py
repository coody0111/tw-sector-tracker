"""Telegram 推薦訊息（規格 E21）：精簡、不用 emoji、等寬表格、中文放每列最後（手機上中文佔兩格會對不齊）。"""
import unicodedata
from html import escape

from recommend.market import ma60_note
from recommend.weekly_chips import highlights

MAX_ROWS = 15
SHORT_ALERTS = {"族群獨漲": "獨漲"}   # 提醒欄寬 6（「乖離大」）；「族群獨漲」寬 8 會把名稱欄推歪，Telegram 用簡寫


def _pct(v) -> str:
    return "—" if v is None else f"{v * 100:.0f}%"


def _width(s: str) -> int:
    """等寬字體裡的顯示寬度：全形／中文算 2 格。"""
    return sum(2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1 for ch in s)


def _pad(s: str, width: int, right: bool = False) -> str:
    gap = " " * max(0, width - _width(s))
    return gap + s if right else s + gap


def _row(cols: list) -> str:
    """cols：(文字, 寬度, 是否靠右)。依顯示寬度補空白，中文欄也能對齊。"""
    return " ".join(_pad(text, w, right) for text, w, right in cols).rstrip()


def _card_row(c: dict) -> str:
    chg = "—" if c.get("change_pct") is None else f"{c['change_pct']:+.1f}%"
    return _row([(str(c["stock_id"]), 6, False), (c["type"], 4, False), (str(c["n_routes"]), 2, True),
                 (f"{c['close']:.1f}", 8, True), (chg, 7, True), ("、".join(SHORT_ALERTS.get(a, a) for a in c["alerts"]), 6, False),
                 (str(c["stock_name"]), 0, False)])


def _title(d: str, label: str = "") -> str:
    """「10/28 推薦」／「10/28 推薦 資料更新」（2026-10-27 Cody：推薦改晚上資料到齊才發，標題不再寫「收盤」）。"""
    return f"{d[5:7]}/{d[8:10]} 推薦" + (f" {label}" if label else "")


SECTOR_ROWS = 5
ONE_WORD_NAMES = 8


def one_word_line(payload: dict) -> str | None:
    """一字鎖一行（2026-11-02 Cody）：列今天一字鎖的股票，連續 2 天以上標「連N」；今天沒有就只寫近 10 日檔數。"""
    rows = payload.get("one_word") or []
    if not rows:
        return None
    today = [r for r in rows if r.get("today")]
    if not today:
        return f"一字鎖：今天沒有（近 10 日 {len(rows)} 檔見頁面）"
    names = [r["stock_name"] + (f"(連{r['streak']})" if r["streak"] > 1 else "") for r in today[:ONE_WORD_NAMES]]
    more = f" 等 {len(today)} 檔" if len(today) > ONE_WORD_NAMES else ""
    return f"一字鎖：{'、'.join(names)}{more}"


def _sector_lines(payload: dict) -> list:
    """族群摘要前 5（2026-10-27 Cody）：有族群熱度就用熱度（「1. 軟體/雲端 熱度98 21日+15.1% 法人+0.36% 上攻中」），
    沒有才退回近 21 天最強族群（「1. 銅箔基板 +6.6% 拉回中」）。"""
    heat = ((payload.get("heat") or {}).get("top") or [])[:SECTOR_ROWS]
    if heat:
        return ["族群熱度前 5："] + [
            f"{s['rank']}. {s['sector']} 熱度{s['score']:.0f} 21日中位{_fmt(s.get('ret21'), '%', 1)} "
            f"法人{_fmt(s.get('inst_ratio'), '%', 2)} {s['status']}" for s in heat]
    sectors = ((payload.get("leaders") or {}).get("sectors") or [])[:SECTOR_ROWS]
    if not sectors:
        return []
    return ["近 21 天最強族群："] + [f"{s['rank']}. {s['sector']} {s['ret21']:+.1f}% {s['status']}" for s in sectors]


def _fmt(v, unit: str, nd: int) -> str:
    return "—" if v is None else f"{v:+.{nd}f}{unit}"


def _drift(payload: dict) -> str | None:
    """實盤明顯差於回測的警告（recommend.scorecard.drift_note），放在訊息最上面。"""
    from export.recommend_generator import BACKTEST_REF, STRATEGY
    from recommend.scorecard import drift_note
    return drift_note((payload.get("scorecard") or {}).get(STRATEGY), BACKTEST_REF["mean_r"])


def compose_recommend_message(payload: dict, taiex_above_ma20: bool | None, site_url: str, label: str = "",
                              include_sectors: bool = True) -> str:
    """parse_mode=HTML：表格放 <pre>，所有內容都做 HTML 跳脫。label：空白（第一次發布）或「資料更新」。
    沒有新訊號時不放表格、寫「今天沒有新訊號」；include_sectors 附近 21 天最強族群前 5（資料更新訊息不附）。"""
    d = payload["trade_date"]
    h = payload["header"]
    market = [f"失敗率 {_pct(h.get('fail_rate'))}"]   # 「MA20上（股票池站上 20 日線比例）」12/22 Cody 拿掉
    if taiex_above_ma20 is not None:
        market.append("加權>MA20" if taiex_above_ma20 else "加權<MA20")
    market.append(f"漲停 {h.get('limit_up', 0)} 跌停 {h.get('limit_down', 0)}")
    header = _row([("股號", 6, False), ("型態", 4, False), ("條", 2, True), ("收盤", 8, True),
                   ("漲幅", 7, True), ("提醒", 6, False), ("名稱", 0, False)])
    rule = "-" * 46
    lines = [header, rule]
    shown = total = 0
    for g in payload["new"]:
        total += g["count"]
        if shown >= MAX_ROWS:
            continue
        lines.append(f"[{g['sector']} {g['count']}檔]")
        for c in g["cards"]:
            if shown >= MAX_ROWS:
                break
            lines.append(_card_row(c))
            shown += 1
    lines.append(rule)
    if total > shown:
        lines.append(f"另 {total - shown} 檔見頁面")
    body = f"<pre>{escape(chr(10).join(lines))}</pre>" if total else escape("今天沒有新訊號")
    from recommend.strategy_pause import pause_note
    note = "\n".join(x for x in (_drift(payload), pause_note(payload), ma60_note(payload)) if x)
    head = escape(f"{_title(d, label)}\n{'｜'.join(market)}" + (f"\n{note}" if note else ""))
    lock = one_word_line(payload)
    if lock:
        body += "\n" + escape(lock)
    sectors = _sector_lines(payload) if include_sectors else []
    if sectors and (payload.get("heat") or {}).get("top"):
        sectors.append("熱度：" + site_url.replace("recommend.html", "index.html#heat"))
    extra = escape("\n".join(sectors)) + "\n" if sectors else ""
    tail = escape(f"新 {total} 檔｜有效中 {len(payload['active'])} 檔｜失效 {len(payload['invalid'])} 檔\n{site_url}")
    return f"{head}\n\n{body}\n\n{extra}{tail}"


def compose_report_message(report: dict, site_url: str, payload: dict | None = None) -> str:
    """每日報告通知（2026-11-01）：今日重點＋報告連結，表格都在報告裡。
    payload：推薦 payload，有一字鎖就在重點後加一行（2026-11-02 Cody）。
    集保資料日那份帶本週籌碼重點（2026-12-06 Cody：週六晚上兩則合併成一則）。"""
    d = report["date"]
    title = f"{d[5:7]}/{d[8:10]} 每日報告"
    if report.get("tone"):
        tone = report["tone"].replace("（", "・").replace("）", "")   # 偏空（季線下）→ 不要雙層括號
        title += f"（大盤{tone}）"
    lines = [title]
    if report.get("missing"):
        lines.append(f"暫定：缺{'、'.join(report['missing'])}，資料到齊後更新")
    lock = one_word_line(payload or {})
    weekly = highlights(report["weekly"]) if report.get("weekly") else []
    return escape("\n".join(lines + report["points"] + ([lock] if lock else []) + (["", *weekly] if weekly else [])
                            + ["", f"報告：{site_url}"]))


def compose_weekly_message(weekly: dict, site_url: str) -> str:
    """本週籌碼補發（週五報告那則已經發過、集保或融資後來才到齊時）：重點＋連到那份報告的本週籌碼段落。"""
    d = weekly["date"]
    first, *rest = highlights(weekly)
    title = f"{d[5:7]}/{d[8:10]} {first}"          # 「12/04 本週籌碼：融資維持率…」，標題不再重複一次本週籌碼
    return escape("\n".join([title, *rest, "", f"報告：{site_url}"]))


def compose_preopen_message(payload: dict, added: list, withdrawn: list, site_url: str) -> str | None:
    """資料更新（同一訊號日重跑：舊版推薦補齊籌碼、或集保更新）：只列比前一版多出來的新訊號（表格）＋撤回的股票與理由；兩者都沒有回 None（不發）。"""
    added = set(added or [])
    if not added and not withdrawn:
        return None
    label = "資料更新"
    if added:
        groups = [{**g, "count": len(cs), "cards": cs} for g in payload.get("new") or []
                  if (cs := [c for c in g["cards"] if c["stock_id"] in added])]
        msg = compose_recommend_message({**payload, "new": groups}, payload.get("taiex_above_ma20"), site_url, label,
                                        include_sectors=False)
    else:
        d = payload["trade_date"]
        msg = escape(f"{_title(d, label)}\n{site_url}")
    if withdrawn:
        lines = [f"撤回 {len(withdrawn)} 檔（資料更新後不再符合，開盤先不要買）："]
        lines += [f"{w['stock_id']} {w.get('stock_name') or ''}：{w['reason']}" for w in withdrawn]
        msg += "\n\n" + escape("\n".join(lines))
    return msg
