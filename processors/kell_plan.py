"""Kell 交易計畫 N1：條件核對與風險試算要用的數字（規格 docs/design/specs/2026-12-24-kell-trade-plan.md §11、§12）。

只整理條件，不是買賣訊號，還沒回測。階段、延伸、內縮 K 棒都沿用 kell_stages，這裡不重算。
價格用當天實際價；之後有除權息等事件，用同一套還原乘數換到最新價位再取跳動單位。
"""
from datetime import date, timedelta

import pandas as pd

from processors.kell_scan import range_average
from recommend.ticks import round_tick, tick_down

OK, NO, NA = "符合", "不符合", "—"
VALID_DAYS = 5            # 關鍵價：成形次一交易日起 5 個市場交易日
BASE_DAYS = 5             # 整理區看突破日之前幾天，同 kell_stages.PIVOT_DAYS（測試會對）
STAGE_DAYS = 30
CHASE = .05               # 現價離關鍵價
WIDE, TOO_WIDE = .05, .08
RED_CAP = 30              # 紅燈時總持股上限 %
MIN_WEEKS = 35
REVENUE_LIKE = 40
EPS = 1e-9
# 白話名稱同 export/stock_chart_js.py::kellMarks（測試會對）
PLAIN = {"反轉延伸": "跌太深", "楔形突破": "整理後站回均線", "站回均線": "站回均線，但沒整理好", "EMA 回抽站回": "拉回再站穩",
         "底部突破": "整理後突破", "衰竭延伸": "漲太遠", "楔形回落": "跌破均線"}
READY = ("楔形突破", "EMA 回抽站回", "底部突破 1")


def _md(day):
    return str(day)[5:10].replace("-", "/")


def _plain(label):
    base, _, number = label.partition(" ") if label.startswith("底部突破") else (label, "", "")
    return PLAIN[base] + (f"第 {number} 次" if number else "")


def pivot(rows, adj, inside, calendar, pop=None):
    """關鍵價與停損：最近一根內縮 K 棒；突破那天它已失效，才用楔形突破前的整理區（規格 2026-12-30-pattern-page-kell.md §1）。
    rows＝[(日, 開, 高, 低, 收, 量)] 原價，calendar＝到最後一天的市場交易日，pop＝最後階段是楔形突破時的位置。"""
    i = next((k for k in range(len(rows) - 1, 0, -1) if inside[k]), None)
    own = None if i is None else _track(rows, adj, calendar, i, i, "inside")
    if pop is None or pop < BASE_DAYS:
        return own
    # 突破那天內縮 K 棒還有效（或之後才出現），就一路以它為準：之後碰停損、過期都不換成停損較低的整理區
    if own and (own["stop_day"] is None or own["stop_day"] >= rows[pop][0].isoformat()) \
            and sum(rows[i][0] < day <= rows[pop][0] for day in calendar) <= VALID_DAYS:
        return own
    return _track(rows, adj, calendar, pop, pop - BASE_DAYS, "base") or own


def _track(rows, adj, calendar, i, start, kind):
    """從第 i 根起追蹤關鍵價。inside：高點當關鍵價，連前一根取低點；base：start 到 i 前一根的高低點，第 i 根已突破。"""
    last, base = len(rows) - 1, kind == "base"

    def at(value, anchor, j, up):
        ratio = adj[anchor] / adj[j]
        return value if abs(ratio - 1) < EPS else round_tick(value * ratio, up=up)

    key = max(at(rows[k][2], k, i, True) for k in range(start, i)) if base else rows[i][2]
    low = min(rows[k][3] * (adj[k] / adj[i]) for k in (range(start, i) if base else (i - 1, i)))
    stop, anchor = tick_down(low), i
    if stop is None:
        return None
    age = sum(rows[i][0] < day <= rows[-1][0] for day in calendar[-60:])
    state, break_day, stop_day = ("broken", rows[i][0].isoformat(), None) if base else ("wait", None, None)
    for j in range(i + 1, last + 1):
        if rows[j][3] <= at(stop, anchor, j, False) + EPS:      # 盤中碰到就算，不等收盤
            state, stop_day = "stopped", rows[j][0].isoformat()
            break
        if state == "wait" and rows[j][4] > at(key, i, j, True) + EPS:
            state, break_day = "broken", rows[j][0].isoformat()
            if rows[j][3] > at(stop, anchor, j, False) + EPS:    # 收盤後才上移，隔天起適用
                stop, anchor = rows[j][3], j
    if age > VALID_DAYS:
        state = "expired"
    now_key, now_stop = at(key, i, last, True), at(stop, anchor, last, False)
    price = rows[last][4] if state == "broken" else now_key       # 預計成交價的預設值：已突破就買不到關鍵價了
    return dict(kind=kind, since=rows[start][0].isoformat(), day=rows[i][0].isoformat(), age=age, state=state, key=now_key, stop=now_stop, price=price,
                raw_key=key, raw_stop=stop, converted=abs(adj[i] / adj[last] - 1) >= EPS,
                raised=anchor != i, break_day=break_day, stop_day=stop_day,
                distance=(price - now_stop) / price)


def checks(close, stage, daily, week, pivot, limit, under):
    """階段 → 延伸 → 型態與關鍵價 → 停損距離。回傳 (列, 不試算的原因)。
    stage＝(階段, 日, 幾個交易日前, 只是站回的原因)；limit＝離 10 日 EMA 多遠算漲太遠；under＝收在兩條 EMA 之下。
    任一列不是「符合」就不試算。"""
    if stage is None:
        rows = [["階段", NO, "還沒有可用的階段"] if limit is not None else ["階段", NA, "日線資料不足"]]
    else:
        label, day, age, why = stage
        text = f"{_plain(label)}（{_md(day)}）"
        ready = label in READY
        rows = [["階段", OK if ready and age <= STAGE_DAYS and not under else NO,
                 text + (f"，階段已久（{age} 個交易日前）" if ready and age > STAGE_DAYS else "")
                 + (f"，{why}" if why else "") + ("，目前收在兩條均線下" if ready and under else "")]]

    if daily is None or limit is None or not week:
        rows.append(["延伸", NA, "日線或週線資料不足"])
    else:
        far = [text for flag, text in ((daily >= limit - 1e-12, f"離 10 日 EMA {daily:+.1%}，漲太遠（這檔 {limit:.1%} 起算）"),
                                       (week["count"], f"離 10 週 EMA {week['distance']:+.1f}%，週線第 {week['count']} 次延伸")) if flag]
        under = f"；但還在 10 週 EMA 下 {abs(week['distance']):.1f}%" if week["below"] else ""
        rows.append(["延伸", NO if far else OK, "；".join(far) if far else "沒有漲太遠" + under])

    state = pivot["state"] if pivot else None
    if state in (None, "expired"):
        what = "突破整理區" if pivot and pivot["kind"] == "base" else "那根"
        note = f"（{_md(pivot['day'])} {what}已逾 {VALID_DAYS} 個交易日）" if pivot else ""
        rows += [["型態與關鍵價", NA, "內縮關鍵價 —，先看圖" + note], ["停損距離", NA, "沒有關鍵價，不算"]]
    elif state == "stopped":
        rows += [["型態與關鍵價", NO, f"已碰停損（{_md(pivot['stop_day'])} 盤中最低價）"],
                 ["停損距離", NA, "關鍵價已失效，不算"]]
    else:
        key, stop, gap, distance = pivot["key"], pivot["stop"], close / pivot["key"] - 1, pivot["distance"]
        top = "整理區最高價" if pivot["kind"] == "base" else ""
        text = (f"{_md(pivot['break_day'])} 收盤已突破{top} {key:g}" if state == "broken"
                else f"{_md(pivot['day'])} 縮量小 K 棒，收盤突破 {key:g} 才看")
        if state == "broken" and close < key - EPS:
            text += "，目前又跌回它下面"
        if pivot["converted"]:
            text += f"（原價 {pivot['raw_key']:g}，除權息後換算）"
        chase = gap >= CHASE - EPS
        rows.append(["型態與關鍵價", NO if chase else OK,
                     f"已離開關鍵價，不追（現價高 {gap:.1%}）" if chase else text])
        if distance <= 0:
            rows.append(["停損距離", NO, f"停損 {stop:g} 已不低於預計成交價，不試算"])
        else:
            text = f"{distance:.1%}（停損 {stop:g}{'，已上移到突破當天低點' if pivot['raised'] else ''}）"
            if state == "broken":
                text += f"，以最新收盤 {pivot['price']:g} 計算"
            if distance > WIDE + EPS:
                text += "，超過 Kell 常用上限"
            wide = distance > TOO_WIDE + EPS
            rows.append(["停損距離", NO if wide else OK, text + ("；太寬，先等" if wide else "")])
    # 沒有關鍵價時停損距離必然是「—」，原因只寫一次
    block = ["沒有有效的關鍵價" if name == "型態與關鍵價" and status == NA else f"{name}{'不符合' if status == NO else '資料不足'}"
             for name, status, _ in rows if status != OK and (name, status) != ("停損距離", NA)]
    return rows, block


def single_cap(average):
    """單檔上限 %。"""
    return None if average is None else 7.5 if average >= .05 - 1e-12 else 15


def ma30(closes):
    """[站上 30 週均線, 均線比 5 週前高]；不足 35 週回 None。"""
    if len(closes) < MIN_WEEKS:
        return None
    now, before = sum(closes[-30:]) / 30, sum(closes[-35:-5]) / 30
    return [closes[-1] > now, now > before]


def return20(rows, adj, calendar):
    """同一個 20 市場交易日的還原報酬；頭尾任一天沒有行情就不算。"""
    if len(calendar) < 21 or not rows or rows[-1][0] != calendar[-1]:
        return None
    base = next((k for k in range(len(rows) - 1, -1, -1) if rows[k][0] <= calendar[-21]), None)
    if base is None or rows[base][0] != calendar[-21] or not rows[base][4]:
        return None
    return rows[-1][4] * adj[-1] / (rows[base][4] * adj[base]) - 1


def plan(rows, df, fast, limit, under, inside, marks, week, week_closes, calendar):
    """個股自己算得出來的部分；大盤與領導股要跨檔，由 export/stock_chips_data.py 補上。"""
    adj = (df.close / df.raw_close).tolist()
    stage = None
    if marks:
        i, label, why = marks[-1]
        stage = label, rows[i][0], sum(rows[i][0] < day <= rows[-1][0] for day in calendar), why
    ema = fast.iloc[-1]
    daily = float(df.close.iloc[-1] / ema - 1) if pd.notna(ema) else None
    p = pivot(rows, adj, list(inside), calendar, marks[-1][0] if marks and marks[-1][1] == "楔形突破" else None)
    items, block = checks(rows[-1][4], stage, daily, week, p, float(limit) if pd.notna(limit) else None,
                          under)
    ranges = range_average(df)
    average = ranges[1] if ranges else None
    return dict(items=items, block=block, pivot=p, range20=average, cap=single_cap(average),
                ma30=ma30(week_closes), ret20=return20(rows, adj, calendar))


def market(history, day):
    """加權紅燈（規格 §3）。history＝由舊到新的 {"date", "close"}；沒有 day 當天、中間缺月或不足 35 個完整週回 None。
    週線含進行中的那週，跟個股週線一致；當週只看得到 day 為止的收盤。"""
    rows = [(r["date"] if isinstance(r["date"], date) else date.fromisoformat(str(r["date"])[:10]), float(r["close"]))
            for r in history or []]
    rows = [r for r in rows if r[0] <= day]
    if not rows or rows[-1][0] != day:
        return None
    first, months = rows[0][0], {(d.year, d.month) for d, _ in rows}
    if len(months) != (day.year - first.year) * 12 + day.month - first.month + 1:      # 中間缺整個月：週線會接錯，當缺資料
        return None
    from processors.kell_stages import week_in_progress          # kell_stages 會載入本檔，避免循環
    weeks = {}
    for d, close in rows:
        weeks[d - timedelta(days=d.weekday())] = close
    partial = week_in_progress(day)
    if len(weeks) - partial - (rows[0][0].weekday() > 0) < MIN_WEEKS or len(rows) < 50:
        return None
    closes = pd.Series(list(weeks.values()))
    ema10, ema20 = (closes.ewm(span=n, adjust=False, min_periods=n).mean().iloc[-1] for n in (10, 20))
    close, ma50 = rows[-1][1], sum(r[1] for r in rows[-50:]) / 50
    below10, below20, below50 = close < ema10, close < ema20, close < ma50
    red = bool(below10 and (below20 or below50))
    return dict(date=day.isoformat(), partial=partial, red=red, cap=RED_CAP if red else 100, below10=bool(below10),
                below20=bool(below20), below50=bool(below50), ma30=ma30(list(weeks.values())),
                closes={d.isoformat(): c for d, c in rows[-40:]})


def market_return(info, calendar):
    if not info or len(calendar) < 21:
        return None
    now, base = (info["closes"].get(calendar[k].isoformat()) for k in (-1, -21))
    return now / base - 1 if now and base else None


def market_item(info):
    if not info:
        return ["大盤", NA, "加權資料不足"]
    tail = "（本週進行中）" if info["partial"] else ""
    if info["red"]:
        lines = "、".join(name for name, flag in (("20 週 EMA", info["below20"]), ("50 日線", info["below50"])) if flag)
        return ["大盤", NO, f"加權在 10 週 EMA 下，也跌破 {lines}{tail}。紅燈：總持股最多 {RED_CAP}%"]
    return ["大盤", OK, ("加權在 10 週 EMA 下，但守住 20 週 EMA 和 50 日線" if info["below10"] else "加權在 10 週 EMA 上") + tail + "，不是紅燈"]


def leader_item(returns, sid, market_ret, revenue):
    """returns＝同主族群每檔的 20 日還原報酬。名次在前 1/3 照字面算：名次 × 3 ≤ 檔數。"""
    own = returns.get(sid)
    ranked = [v for v in returns.values() if v is not None]
    if revenue:
        month, yoy = revenue
        sales = f"{int(month[5:7])} 月營收年增 {yoy:.1f}%" + ("，符合 Kell 偏好" if yoy >= REVENUE_LIKE else "")
    else:
        sales = "月營收年增 —"
    if own is None or market_ret is None or len(ranked) < 3:
        why = ("近 20 日報酬資料不足" if own is None else "缺加權資料" if market_ret is None
               else "族群不到 3 檔，排不出前 1/3")
        return ["領導股", NA, f"{why}；{sales}"]
    rank = 1 + sum(v > own for v in ranked)
    ok = own > market_ret and rank * 3 <= len(ranked)
    return ["領導股", OK if ok else NO,
            f"近 20 日 {own:+.1%}，加權 {market_ret:+.1%}；族群內第 {rank}／{len(ranked)}（看前 {len(ranked) // 3} 名）；{sales}"]
