"""收盤圖牆專用。交易日按市場日曆計，停牌不把舊 K 棒往後移。"""
from datetime import timedelta
from math import isclose, isfinite

from recommend.ticks import limit_down_price
from scrapers.twse_events import OUTLIER_PCT

RULES = ("爆量", "跳空", "強勢", "翻倍", "52 週新高")


def market_change(index, day):
    value = (index or {}).get("change_pct")
    if value is not None and isfinite(value) and str(index.get("date")) == str(day):
        return value
    return None


def range_average(df):
    """(今天, 前 20 日平均) 還原真實波幅，各除以自己的前收，平均不含今天。資料不足或缺值回 None。"""
    bars = df.iloc[-22:]
    if len(bars) < 22:
        return None
    ranges = []
    for high, low, prev in zip(bars.high.iloc[1:], bars.low.iloc[1:], bars.close.iloc[:-1]):
        if not all(isfinite(v) for v in (high, low, prev)) or prev <= 0 or high < low:
            return None
        ranges.append((max(high, prev) - min(low, prev)) / prev)
    return ranges[-1], sum(ranges[:-1]) / 20


def range_contracting(df):
    ranges = range_average(df)
    return bool(ranges) and (ranges[0] <= ranges[1] or isclose(*ranges, rel_tol=1e-12))


def scan(rows, df, fast, slow, inside, week, calendar, refs, market):
    """rows 原價，df 已還原。calendar 是截至收盤的交易日序列。"""
    today = calendar[-1]
    if rows[-1][0] != today:
        return None
    ages = {day: age for age, day in enumerate(reversed(calendar[-40:]))}
    positions = {row[0]: i for i, row in enumerate(rows) if row[0] in ages}
    trigger = None
    hits, notes = [], []
    for day in calendar[-40:]:
        i = positions.get(day)
        if i is None or i < 20:
            continue
        _, opening, _, _, close, volume = rows[i]
        prior = [r[5] for r in rows[i-20:i]]
        if close <= 20 or any(v is None or not isfinite(v) for v in prior):
            continue
        mean = sum(prior) / 20
        if mean <= 500:
            continue
        prev = rows[i-1][4]
        ref, basis = refs.get(day, (prev, prev))
        if day not in refs and prev and abs(opening / prev - 1) * 100 > OUTLIER_PCT:
            ref = basis = None
        has_ref = ref is not None and isfinite(ref) and ref > 0
        known = basis is not None and isfinite(basis) and basis > 0
        up = known and close > basis
        ratio = volume / mean if volume is not None and isfinite(volume) else None
        burst = up and ratio is not None and ratio > 3
        gap = has_ref and opening + 1e-10 >= ref * 1.03
        if burst or gap:
            trigger = [day.isoformat(), ages[day],
                       "、".join(label for label, flag in zip(RULES, (burst, gap)) if flag)]
        if day != today:
            continue
        if not has_ref:
            notes.append("跳空 —")
        if burst:
            hits.append("爆量")
        if gap:
            hits.append("跳空")
        if market is not None and market < 0 and up:
            hits.append("強勢")
        year_end = next((d for d in reversed(calendar) if d.year == today.year-1), None)
        base = next((j for j in range(i-1, -1, -1) if rows[j][0] == year_end), None)
        if (base is not None and df.close.iloc[base] > 0
                and df.close.iloc[i] > 2 * df.close.iloc[base] + 1e-10):
            hits.append("翻倍")
        cutoff = today - timedelta(weeks=52)
        if rows[0][0] > cutoff:
            notes.append("資料未滿 52 週")
        elif df.high.iloc[i] >= df.high[df.date > cutoff.isoformat()].max():
            hits.append("52 週新高")
        if not hits and not trigger:
            return None
        distance = week.get("distance") if week else None
        weekly_ok = bool(distance is not None and isfinite(distance)
                         and not week["below"] and not week["count"])
        c, ema10, ema20 = df.close.iloc[i], fast.iloc[i], slow.iloc[i]
        ready = bool(trigger and trigger[1] > 0 and known and close > limit_down_price(basis)
                     and ratio is not None and ratio < 1
                     and isfinite(ema20) and isfinite(ema10) and ema10 > 0
                     and (c >= ema20 or isclose(c, ema20, rel_tol=1e-12)))
        quiet = bool(ready and inside.iloc[i])
        settling = bool(ready and weekly_ok and abs(c / ema10 - 1) <= .05 + 1e-12
                        and range_contracting(df))
        return dict(patterns=hits, notes=notes, trigger=trigger, quiet=quiet,
                    settling=settling, weekly_ok=weekly_ok, week_distance=distance,
                    close_price=close, change_pct=round((close/basis-1)*100, 2) if known else None,
                    vol_ratio=ratio)


def add_stock(snapshot, payload, result):
    who = dict(stock_id=payload["stock_id"], stock_name=payload["name"],
               exchange=payload["exchange"], meta_sector=payload["sector"])
    if result:
        inst = (payload.get("inst") or {}) if payload["asof"].get("inst") == snapshot["date"] else {}
        snapshot["rows"].append(dict(result, **who, inst_streak_foreign=inst.get("foreign_streak"),
                                     inst_streak_trust=inst.get("trust_streak")))
    # 進場階段名單只看條件核對的「階段」列，不另外判斷
    kell = payload["kell"]
    plan = kell.get("plan") or {}
    items = {name: status for name, status, _ in plan.get("items", [])}
    if items.get("階段") == "符合":
        day, label = kell["stages"][-1][:2]
        snapshot["ready"].append(dict(who, stage=label, stage_day=day, pivot=plan["pivot"], items=items,
                                      close_price=payload.get("close"), change_pct=payload.get("change_pct"),
                                      below=bool((kell.get("week") or {}).get("below")), liquid=kell.get("liquid")))
