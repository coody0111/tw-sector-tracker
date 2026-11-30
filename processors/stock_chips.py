"""個股籌碼（2026-11-27 Cody 定案，規格 docs/superpowers/specs/2026-11-27-stock-chips.md）。

單一個股的籌碼資料與籌碼燈號，全部是純函式：輸入已從 DB 讀好的 DataFrame，輸出可直接 json.dumps 的 dict。
讀 DB、還原價、寫檔在 export/stock_chips_data.py。用語見 docs/CONTEXT.md「個股籌碼」。

單位：institutional 的買賣超是「股」，daily_prices.volume 與 margin 的餘額是「張」——輸出一律換成張。
股價一律用還原價（aclose），而且只看到籌碼資料日為止，不拿盤中價跟前一天的籌碼比。
"""
import math
from datetime import date

import pandas as pd

from recommend.weekly_chips import FINANCING

# 籌碼燈號門檻：都沒回測過，只是觀察用提示（大戶 0.5 百分點是 2026-11-30 Cody 定，> 0 太鬆）
PRICE_DAYS = 10            # 價漲法人賣、融資追高看的交易日數
HOLDER_WEEKS = 4           # 大戶 4 週累計
HOLDER_PP = 0.5            # 大戶吃貨／價漲大戶減（百分點）
MARGIN_VS_PRICE = 2.0      # 融資餘額增幅 > 股價漲幅 × 2
MARGIN_RANK_DAYS = 60      # 融資佔比在近 60 日的位置
MARGIN_RANK_PCT = 0.8      # 前 20%
MARGIN_RANK_MIN_DAYS = 20  # 少於這麼多天不比位置
AVG_VOLUME_DAYS = 20       # 法人買超量比的均量
LOW_VOLUME_LOTS = 300      # 20 日均量低於這個張數＝量少：量比容易被一點買超放大，同族群排名排到最後（2026-12-01 Cody）

# 輸出長度
INST_DAYS = 60
MARGIN_DAYS = 60
HOLDER_HISTORY = 26
INSIDER_MONTHS = 12

SIGNAL_NAMES = {
    "price_up_inst_sell": "價漲法人賣",
    "price_up_holder_down": "價漲大戶減",
    "margin_chase": "融資追高",
    "holder_accumulate": "大戶吃貨",
}


def _num(v, nd: int = 2):
    """NaN／None → None，其餘四捨五入；JSON 不能有 NaN。"""
    if v is None:
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return None if math.isnan(f) or math.isinf(f) else round(f, nd)


def _lots(shares) -> int:
    return int(round(float(shares) / 1000))


def _upto(df: pd.DataFrame, end, col: str = "date") -> pd.DataFrame:
    if df is None or df.empty:
        return pd.DataFrame()
    return df[df[col] <= end].sort_values(col)


def streak(values) -> int:
    """最後連續幾天同號：正＝連買幾天、負＝連賣幾天；最後一天是 0 或沒資料回 0。"""
    vals = list(values)
    if not vals or not vals[-1]:
        return 0
    sign = 1 if vals[-1] > 0 else -1
    n = 0
    for v in reversed(vals):
        if v * sign > 0:
            n += 1
        else:
            break
    return n * sign


def price_change(px: pd.DataFrame, end, n: int):
    """end（含）往前 n 個交易日的還原價漲跌 %；不足 n+1 筆回 None。"""
    x = _upto(px, end)
    if len(x) <= n:
        return None
    a = x["aclose"].to_numpy()
    return _num((a[-1] / a[-1 - n] - 1) * 100) if a[-1 - n] else None


def price_change_between(px: pd.DataFrame, start, end):
    """start、end 當天（或之前最後一個交易日）的還原價漲跌 %。"""
    a, b = _upto(px, start), _upto(px, end)
    if a.empty or b.empty:
        return None
    base = a["aclose"].iloc[-1]
    return _num((b["aclose"].iloc[-1] / base - 1) * 100) if base else None


def _inst_sum_lots(inst: pd.DataFrame, end, n: int):
    x = _upto(inst, end).tail(n)
    if x.empty:
        return None
    return _lots((x["foreign_net"].fillna(0) + x["trust_net"].fillna(0)).sum())


def avg_volume(px: pd.DataFrame, end):
    """end（含）往前 20 個交易日的平均成交量（張）；沒有資料回 None。"""
    vol = _upto(px, end).tail(AVG_VOLUME_DAYS)
    avg = vol["volume"].mean() if not vol.empty else None
    return None if avg is None or math.isnan(avg) else float(avg)


def inst_ratio(inst: pd.DataFrame, px: pd.DataFrame, end, n: int = PRICE_DAYS):
    """法人買超量比：外資＋投信近 n 日合計（張）÷ 近 20 日平均成交量（張）× 100。"""
    total = _inst_sum_lots(inst, end, n)
    avg = avg_volume(px, end)
    if total is None or not avg:
        return None
    return _num(total / avg * 100, 1)


def holder_weeks(sh: pd.DataFrame) -> list:
    """集保逐週：大戶（400 張以上）與千張大戶比例、週增減（百分點）、大戶人數。前一週沒資料的增減給 None，不當 0。"""
    if sh is None or sh.empty:
        return []
    x = sh.sort_values("date")
    out, prev = [], None
    for r in x.itertuples(index=False):
        pct, pct1000, cnt = _num(r.lv12_15_pct, 4), _num(r.lv15_pct, 4), r.lv12_15_cnt
        cnt = None if cnt is None or pd.isna(cnt) else int(cnt)

        def diff(cur, key):
            old = prev.get(key) if prev else None
            return None if cur is None or old is None else _num(cur - old)

        # 比例留 4 位小數（集保原始精度），增減與 4 週累計才不會被先四捨五入吃掉（70.8347−69.7086＝1.13 不是 1.12）
        row = {"date": str(r.date)[:10], "pct": pct, "pct1000": pct1000,
               "chg": diff(pct, "_pct"), "chg1000": diff(pct1000, "_pct1000"),
               "cnt": cnt, "cnt_chg": None if cnt is None or not prev or prev["cnt"] is None else cnt - prev["cnt"]}
        prev = {**row, "_pct": pct, "_pct1000": pct1000}
        out.append(row)
    return out


def holder_change(weeks: list, n: int):
    """最新一週減 n 週前的大戶比例（百分點）。"""
    if len(weeks) <= n:
        return None
    a, b = weeks[-1]["pct"], weeks[-1 - n]["pct"]
    return None if a is None or b is None else _num(a - b)


def _fmt(v, unit: str = "", nd: int = 1) -> str:
    return "—" if v is None else f"{v:+.{nd}f}{unit}"


def signals(p10, i10, p4w, w4, m10, margin_rank) -> list:
    """四個籌碼燈號。p10：近 10 日股價 %；i10：外資＋投信 10 日合計（張）；p4w：近 4 週股價 %；
    w4：大戶 4 週累計（百分點）；m10：融資餘額 10 日增幅 %；margin_rank：融資佔比在近 60 日的位置（0～1）。"""
    up10 = p10 is not None and p10 > 0
    rank_txt = "—" if margin_rank is None else f"第 {round(margin_rank * 100)} 百分位"
    return [
        {"key": "price_up_inst_sell", "name": SIGNAL_NAMES["price_up_inst_sell"],
         "on": bool(up10 and i10 is not None and i10 < 0),
         "detail": f"近 {PRICE_DAYS} 日股價 {_fmt(p10, '%')}，外資＋投信合計 {'—' if i10 is None else f'{i10:+,d} 張'}"},
        {"key": "price_up_holder_down", "name": SIGNAL_NAMES["price_up_holder_down"],
         "on": bool(p4w is not None and p4w > 0 and w4 is not None and w4 <= -HOLDER_PP),
         "detail": f"近 {HOLDER_WEEKS} 週股價 {_fmt(p4w, '%')}，大戶 {HOLDER_WEEKS} 週累計 {_fmt(w4, ' 百分點', 2)}"},
        {"key": "margin_chase", "name": SIGNAL_NAMES["margin_chase"],
         "on": bool((up10 and m10 is not None and m10 > p10 * MARGIN_VS_PRICE)
                    or (margin_rank is not None and margin_rank >= MARGIN_RANK_PCT)),
         "detail": f"融資 {PRICE_DAYS} 日 {_fmt(m10, '%')}（股價 {_fmt(p10, '%')}），融資佔比在近 {MARGIN_RANK_DAYS} 日{rank_txt}"},
        {"key": "holder_accumulate", "name": SIGNAL_NAMES["holder_accumulate"],
         "on": bool(w4 is not None and w4 >= HOLDER_PP),
         "detail": f"大戶 {HOLDER_WEEKS} 週累計 {_fmt(w4, ' 百分點', 2)}（門檻 ±{HOLDER_PP}）"},
    ]


def _total_shares(sh: pd.DataFrame):
    if sh is None or sh.empty or "total_shares" not in sh:
        return None
    s = sh.sort_values("date")["total_shares"].dropna()
    s = s[s > 0]
    return float(s.iloc[-1]) if not s.empty else None


def _margin_block(margin: pd.DataFrame, px: pd.DataFrame, exchange: str, total_shares) -> tuple:
    """回傳 (輸出區塊, 10 日增幅, 融資佔比位置)。"""
    empty = {"date": None, "days": [], "balance": None, "financed_pct": None,
             "maintenance_est": None, "short_ratio": None}
    if margin is None or margin.empty:
        return empty, None, None
    m = margin.sort_values("date")
    last = m.iloc[-1]
    end = last["date"]
    bal = m["margin_balance"].astype(float).to_numpy()
    m10 = _num((bal[-1] / bal[-1 - PRICE_DAYS] - 1) * 100, 1) if len(bal) > PRICE_DAYS and bal[-1 - PRICE_DAYS] else None
    rank = None
    if total_shares:
        window = bal[-MARGIN_RANK_DAYS:]
        if len(window) >= MARGIN_RANK_MIN_DAYS:
            rank = _num(sum(v < window[-1] for v in window) / len(window))
    closes = _upto(px, end).tail(AVG_VOLUME_DAYS)
    maint = None
    if float(last["margin_balance"] or 0) > 0 and not closes.empty and exchange in FINANCING:
        avg20 = closes["close"].mean()
        maint = _num(closes["close"].iloc[-1] / avg20 / FINANCING[exchange] * 100, 1) if avg20 else None
    short = float(last["short_balance"] or 0)
    tail = m.tail(MARGIN_DAYS)
    block = {
        "date": str(end)[:10],
        "days": [{"date": str(r.date)[:10], "margin": int(r.margin_balance), "short": int(r.short_balance or 0)}
                 for r in tail.itertuples(index=False)],
        "balance": int(last["margin_balance"]),
        "financed_pct": _num(bal[-1] * 1000 / total_shares * 100) if total_shares else None,
        "maintenance_est": maint,
        "short_ratio": _num(short / bal[-1] * 100, 1) if bal[-1] else None,
    }
    return block, m10, rank


def _inst_block(inst: pd.DataFrame, end) -> dict:
    x = _upto(inst, end) if end is not None else pd.DataFrame()
    if x.empty:
        return {"date": None, "days": [], "foreign_streak": 0, "trust_streak": 0, "foreign_20": None, "trust_20": None}
    f = [_lots(v) for v in x["foreign_net"].fillna(0)]
    t = [_lots(v) for v in x["trust_net"].fillna(0)]
    d = [_lots(v) for v in x["dealer_net"].fillna(0)]
    dates = [str(v)[:10] for v in x["date"]]
    return {
        "date": dates[-1],
        "days": [{"date": a, "foreign": b, "trust": c, "dealer": e}
                 for a, b, c, e in list(zip(dates, f, t, d))[-INST_DAYS:]],
        "foreign_streak": streak(f), "trust_streak": streak(t),
        "foreign_20": sum(f[-20:]), "trust_20": sum(t[-20:]),
    }


def _insider_block(insider: pd.DataFrame) -> list:
    if insider is None or insider.empty:
        return []
    x = insider.sort_values("report_date").tail(INSIDER_MONTHS)
    return [{"date": str(r.report_date)[:10], "company_shares": _num(r.company_shares, 0),
             "company_pledge_pct": _num(r.company_pledge_pct), "major_holder_shares": _num(r.major_holder_shares, 0),
             "major_holder_pledge_pct": _num(r.major_holder_pledge_pct)} for r in x.itertuples(index=False)]


def build_stock(sid: str, name: str, exchange: str, sector: str, px: pd.DataFrame, inst: pd.DataFrame,
                margin: pd.DataFrame, fh: pd.DataFrame, sh: pd.DataFrame, insider: pd.DataFrame) -> dict:
    """一檔股票的完整籌碼 payload（docs/stocks/<代號>.json）。任何一張表沒資料，該區塊就是空的，不丟例外。
    px 欄位：date, close, aclose, volume, change_pct（date 是 datetime.date）。"""
    px = px.sort_values("date") if px is not None and not px.empty else pd.DataFrame(
        columns=["date", "close", "aclose", "volume", "change_pct"])
    chips_end = inst["date"].max() if inst is not None and not inst.empty else (
        px["date"].iloc[-1] if not px.empty else None)
    weeks = holder_weeks(sh)
    w4 = holder_change(weeks, HOLDER_WEEKS)
    p10 = price_change(px, chips_end, PRICE_DAYS) if chips_end is not None else None
    i10 = _inst_sum_lots(inst, chips_end, PRICE_DAYS) if chips_end is not None and inst is not None and not inst.empty else None
    p4w = (price_change_between(px, date.fromisoformat(weeks[-1 - HOLDER_WEEKS]["date"]),
                                date.fromisoformat(weeks[-1]["date"]))
           if len(weeks) > HOLDER_WEEKS else None)
    margin_block, m10, rank = _margin_block(margin, px, exchange, _total_shares(sh))
    vol20 = avg_volume(px, chips_end) if chips_end is not None else None
    sigs = signals(p10, i10, p4w, w4, m10, rank)
    last = px.iloc[-1] if not px.empty else None
    fpct = []
    if fh is not None and not fh.empty:
        fpct = [{"date": str(r.date)[:10], "pct": _num(r.foreign_pct)}
                for r in fh.sort_values("date").tail(INST_DAYS).itertuples(index=False)]
    return {
        "v": 1, "stock_id": sid, "name": name, "exchange": exchange, "sector": sector,
        "close": _num(last["close"]) if last is not None else None,
        "change_pct": _num(last["change_pct"]) if last is not None else None,
        "asof": {"price": str(last["date"])[:10] if last is not None else None,
                 "inst": str(chips_end)[:10] if chips_end is not None else None,
                 "margin": margin_block["date"], "holder": weeks[-1]["date"] if weeks else None},
        "signals": sigs,
        "summary": {"r10": p10, "inst10": i10, "inst_ratio": inst_ratio(inst, px, chips_end)
                    if chips_end is not None and inst is not None and not inst.empty else None,
                    "wk": weeks[-1]["chg"] if weeks else None, "w4": w4, "p4w": p4w, "margin10": m10,
                    "margin_rank": rank,
                    "avg_vol20": _num(vol20, 0),
                    # 用取整前的均量判斷（Debugger 12/01：299.95 取整成 300 就不算量少了）
                    "low_volume": is_low_volume(vol20)},
        "holder": {"weeks": weeks[-HOLDER_HISTORY:]},
        "inst": _inst_block(inst, chips_end),
        "foreign_pct": fpct,
        "margin": margin_block,
        "insider": _insider_block(insider),
    }


def is_low_volume(avg_vol20) -> bool:
    return avg_vol20 is not None and avg_vol20 < LOW_VOLUME_LOTS


def sector_rows(payloads: list) -> list:
    """同族群比較表：每檔一列，依法人買超量比由高到低；量少的排在後面，沒有值的排最後。"""
    rows = [{"stock_id": p["stock_id"], "name": p["name"], "exchange": p.get("exchange"),
             **{k: p["summary"].get(k) for k in ("r10", "inst_ratio", "wk", "w4", "margin10", "avg_vol20")},
             "low_volume": p["summary"].get("low_volume", is_low_volume(p["summary"].get("avg_vol20"))),
             "signals": [s["key"] for s in p["signals"] if s["on"]]} for p in payloads]
    return sorted(rows, key=lambda r: (r["inst_ratio"] is None, r["low_volume"], -(r["inst_ratio"] or 0)))
