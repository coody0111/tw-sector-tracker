"""強勢股分點離場（規格 docs/superpowers/specs/2026-12-07-branch-exit.md）。純函式，不連網、不碰 DB。

波段用官方行情（daily_prices）的 high／low／close；分點只用富邦前 15 買超／賣超（scrapers/fubon_branch.py）。
回測比較與等級見 BACKTEST 引用的報表，不參與個股分類。
"""
from datetime import date

import pandas as pd

LOOKBACK_DAYS = 120          # 找波段低點的範圍（交易日）
BASE_DAYS = 20               # 底部＝低點前 20 個交易日（含低點）
MIN_GAIN = 0.30              # 低點 → 高點漲幅
MIN_TURNOVER = 3e7           # 近 20 日平均成交值（同熱度門檻）
MAX_FROM_HIGH = -0.10        # 最新收盤離高點至少跌 10%
HIGH_WITHIN = 20             # 高點在近 20 個交易日內
MIN_UP_DAYS = 10             # 上漲段至少 10 個交易日
EXIT_RATIO = 0.5             # 賣超 ≥ 先前累計買超的一半 → 離場
STATUSES = ("離場", "減碼", "續抱", "進出不大")
PERIODS = ("base", "rally", "after")

# 取報表全部年份的差（百分點）與按月群集 t，依 ①③④② 排列。
BACKTEST = {
    "date": "2026-12-13", "days": 20, "report": "research/2026-12-13-branch-exit-backtest.md",
    "rows": [
        {"label": "底部收籌碼分點有 ≥1 家離場", "comparison": "之後 {days} 日比沒離場的",
         "diff": -1.70, "t": -3.32, "grade": "可信"},
        {"label": "底部收籌碼分點", "comparison": "離場比續抱", "diff": -1.90, "t": -2.78, "grade": "可信"},
        {"label": "上漲段推升分點", "comparison": "離場比續抱", "diff": -3.71, "t": -2.94, "grade": "可信"},
        {"label": "推升分點離場過半 vs 未過半", "diff": -1.07, "t": -1.19, "grade": "方向一致、沒證實"},
    ],
}


def find_swing(px: pd.DataFrame) -> dict | None:
    """單檔行情（date, high, low, close, volume[張]，可未排序）→ 波段；不符合強勢股篩選回 None。"""
    p = px.dropna(subset=["high", "low", "close"]).sort_values("date").reset_index(drop=True)
    if len(p) < LOOKBACK_DAYS or (p["low"].tail(LOOKBACK_DAYS) <= 0).any():
        return None
    start = len(p) - LOOKBACK_DAYS
    i = start + int(p["low"].iloc[start:].to_numpy().argmin())
    j = i + int(p["high"].iloc[i:].to_numpy().argmax())
    last = len(p) - 1
    gain = p.at[j, "high"] / p.at[i, "low"] - 1
    from_high = p.at[last, "close"] / p.at[j, "high"] - 1
    turnover = (p["close"] * p["volume"] * 1000).tail(20).mean()
    if (gain < MIN_GAIN or turnover < MIN_TURNOVER or from_high > MAX_FROM_HIGH
            or last - j > HIGH_WITHIN - 1 or j - i < MIN_UP_DAYS or j == last):
        return None
    after = p.iloc[j + 1:]
    d = lambda k: p.at[k, "date"]  # noqa: E731
    return {
        "low_date": d(i), "low": float(p.at[i, "low"]), "high_date": d(j), "high": float(p.at[j, "high"]),
        "gain": float(gain), "from_high": float(from_high), "up_days": j - i, "close": float(p.at[last, "close"]),
        "pullback_low_date": after.loc[after["close"].idxmin(), "date"],
        "periods": {"base": (d(max(0, i - BASE_DAYS + 1)), d(i)), "rally": (d(i + 1), d(j)),
                    "after": (d(j + 1), d(last))},
    }


def _side(rows, side) -> dict:
    """{分點: 張數}；買超那邊是買超張數、賣超那邊是賣超張數（正數）。依名次排。"""
    return {r["broker"]: abs(r["net"]) for r in sorted(rows, key=lambda r: r["rank"]) if r["side"] == side}


def _status(prior: int, broker: str, after_buy: dict, after_sell: dict) -> tuple[str, int | None]:
    if broker in after_sell:
        sold = after_sell[broker]
        return ("離場" if sold >= EXIT_RATIO * prior else "減碼"), -sold
    if broker in after_buy:
        return "續抱", after_buy[broker]
    return "進出不大", None


def _count(rows) -> dict:
    return {s: sum(r["status"] == s for r in rows) for s in STATUSES}


def classify(base: list[dict], rally: list[dict], after: list[dict]) -> dict:
    """三段的前 15 買超／賣超 → 兩組分點與狀態（規格 §5、§6）。"""
    bb, rb = _side(base, "buy"), _side(rally, "buy")
    ab, asell = _side(after, "buy"), _side(after, "sell")
    bottom, pushers = [], []
    for broker, rally_net in rb.items():
        if broker in bb:
            status, after_net = _status(bb[broker] + rally_net, broker, ab, asell)
            bottom.append({"broker": broker, "base": bb[broker], "rally": rally_net, "after": after_net, "status": status})
        status, after_net = _status(rally_net, broker, ab, asell)
        pushers.append({"broker": broker, "rally": rally_net, "after": after_net, "status": status,
                        "also_bottom": broker in bb})
    return {"bottom": bottom, "pushers": pushers, "summary": {"bottom": _count(bottom), "pushers": _count(pushers)}}


def _iso(d) -> str:
    return str(d)[:10]


def build_payload(swing: dict, ranges: dict, asof: date | None = None) -> dict:
    """ranges：{"base"|"rally"|"after": [列] 或 None（沒抓到）}。任何一段沒抓到 → error 版。"""
    head = {
        "v": 1, "source": "富邦證券（非官方）", "backtest": BACKTEST,
        "low": {"date": _iso(swing["low_date"]), "price": round(swing["low"], 2)},
        "high": {"date": _iso(swing["high_date"]), "price": round(swing["high"], 2)},
        "gain": round(swing["gain"] * 100, 1), "from_high": round(swing["from_high"] * 100, 1),
        "up_days": swing["up_days"], "pullback_low_date": _iso(swing["pullback_low_date"]),
        "periods": {k: [_iso(a), _iso(b)] for k, (a, b) in swing["periods"].items()},
        "asof": _iso(asof or swing["periods"]["after"][1]),
    }
    if any(ranges.get(k) is None for k in PERIODS):
        return {**head, "error": "分點資料暫時抓不到"}
    return {**head, **classify(ranges["base"], ranges["rally"], ranges["after"])}


def exit_triggers(payload_branch) -> list:
    """①③ 合併為底部一次，④ 推升一次。只看逐家分類，不使用過半比例。"""
    if not payload_branch or payload_branch.get("error"):
        return []
    result = []
    for kind in ("bottom", "pushers"):
        brokers = [row["broker"] for row in payload_branch.get(kind) or []
                   if row.get("status") == "離場" and row.get("broker")]
        if brokers:
            result.append({"kind": kind, "brokers": brokers})
    return result
