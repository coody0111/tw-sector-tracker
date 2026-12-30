"""個股推薦頁 docs/recommend.html（規格 §10、設計稿 docs/design/mockups/recommend-page.html）。

輸入是 recommend.daily.run_daily 的 payload；股數／停損用頁面上的總資金在瀏覽器算（只存 localStorage），
伺服器端先用預設 100 萬算好一份，沒有 JS 也看得到。"""
from html import escape
from export.formatting import format_price as _price
from pathlib import Path

from export.report_dates import dated_copy
from export.platform_badge import platform_badge
from export.ui_theme import PINNED_HEAD_CSS, PINNED_HEAD_JS, SHARED_CSS, render_topbar
from recommend.exits import MAX_HOLD, STOP, TRAIL
from recommend.market import ma60_note, margin_note
from recommend.scorecard import drift_note
from recommend.strategy_pause import pause_note

RISK = 0.01                      # 每筆風險＝總資金 1%（規格 §11）
DEFAULT_CAPITAL = 1_000_000
CAPITAL_KEY = "tw-recommend-capital-v1"
STRATEGY = "突破策略"
DETAIL_ROWS = 20                 # 成績單明細先列幾筆，其餘按鈕展開（2026-12-30 Cody）
LAG_R = 0.1                      # 每筆平均跟回測差這麼多以內，不標「低於回測」（同上）
# 回測對照：成交值 ≥ 1 億＋還原價＋加權季線上才推薦（規格 13.18，2025-01～2026-12 已出場 2,019 筆；2026-12-08）
BACKTEST_REF = {"win_rate": 0.27, "payoff": 5.80, "mean_r": 1.17, "pf": 2.13}
# 股數用的每股虧損：停損看收盤、突破股常一天跌超過 6%，回測停損平均虧 8.8%（13.18）→ 照 9% 算，每次停損平均虧總資金 1%
SIZE_LOSS = 0.09
ROUTE_LABELS = (("法人", "法人大買"), ("外資", "外資大增"), ("投信", "投信持續"), ("大戶", "大戶大增"))
TYPE_LABELS = {"整理": ("整理型", "box"), "續攻": ("續攻型", "run")}


def _e(v) -> str:
    return escape("" if v is None else str(v))


def _signed(v, suffix: str = "%", nd: int = 1) -> str:
    """帶正負號與紅漲綠跌的數字；None 顯示 —。"""
    if v is None:
        return '<span class="muted">—</span>'
    v = float(v)
    cls = "up" if v > 0 else "down" if v < 0 else "muted"
    return f'<span class="{cls}">{"+" if v > 0 else "−" if v < 0 else ""}{abs(v):.{nd}f}{suffix}</span>'


def _ratio(v, nd: int = 0) -> str:
    return "—" if v is None else f"{float(v) * 100:.{nd}f}%"


def _shares(price: float, capital: float = DEFAULT_CAPITAL) -> int:
    return int(capital * RISK // (price * SIZE_LOSS)) if price else 0


def _type_chip(t: str) -> str:
    label, cls = TYPE_LABELS.get(t, (t, ""))
    return f'<span class="type {cls}">{_e(label)}</span>'


def _alerts(c: dict) -> str:
    return "".join(f'<span class="alert">{_e(a)}</span>' for a in c.get("alerts") or [])


# ── 頁首大盤條 ─────────────────────────────────────────────

def _market(header: dict, taiex_above, taiex_gap, note: str | None = None, margin: str | None = None,
            drift: str | None = None, ma60_above=None, ma60_gap=None) -> str:
    h = header or {}
    fail = h.get("fail_rate")
    fail_html = (f'<strong class="num">{_ratio(fail)}</strong><small>近 10 日 <span class="num">{h.get("fail_n", 0)}</span> 筆訊號</small>'
                 if fail is not None else f'<strong class="muted">樣本不足</strong><small><span class="num">{h.get("fail_n", 0)}</span> 筆</small>')
    ma20 = "" if taiex_gap is None else f'距 MA20 {_signed(taiex_gap * 100)}'
    if ma60_above is not None and ma60_gap is not None:      # 擋推薦的是季線，放大的要是它（2026-12-30 Cody）
        pause = "" if ma60_above else "暫停新倉・"
        taiex_html = (f'<strong>季線{"上" if ma60_above else "下"} <span class="num">{abs(ma60_gap) * 100:.1f}%</span></strong>'
                      f'<small>{pause}{ma20}</small>')
    elif taiex_above is None:
        taiex_html = '<strong class="muted">—</strong><small>資料不足</small>'
    else:
        taiex_html = f'<strong>在 MA20 之{"上" if taiex_above else "下"}</strong><small>{ma20}</small>'
    return (
        '<div class="market" aria-label="大盤資訊">'
        # 12/21 Cody：「股票池站上 MA20」拿掉（只顯示；報告、Telegram 的大盤語氣仍用這個數）
        f'<div class="mcell"><label>近 10 日突破失敗率</label>{fail_html}</div>'
        f'<div class="mcell"><label>加權指數</label>{taiex_html}</div>'
        f'<div class="mcell"><label>今日漲停／跌停</label><strong class="num"><span class="up">{h.get("limit_up", "—")}</span>'
        f' ／ <span class="down">{h.get("limit_down", "—")}</span></strong><small>全部股票</small></div>'
        '</div>' + (f'<p class="ma60-note">{escape(drift)}</p>' if drift else '')
        + (f'<p class="ma60-note">{escape(note)}</p>' if note else '')
        + (f'<p class="margin-note">{escape(margin)}</p>' if margin else '')
        + '<p class="market-note">加權收在季線下的日子不推薦、不記成績單；其他大盤資訊只給你參考。</p>'
    )


def _capital() -> str:
    return (
        '<div class="capital"><div class="capital-inner">'
        f'<div class="capital-field"><label for="capital">總資金</label><input id="capital" type="text" inputmode="numeric" '
        f'value="{DEFAULT_CAPITAL:,}" aria-describedby="capital-hint"></div>'
        f'<div class="rule"><span>每筆風險 <b class="num">{RISK:.0%}</b> ＝ <b class="num" id="risk">'
        f'{DEFAULT_CAPITAL * RISK:,.0f}</b> 元</span><span>停損 <b class="num">{STOP:.0%}</b></span>'
        f'<span>出場：最高收盤回落 <b class="num">{TRAIL:.0%}</b>，最多 {MAX_HOLD} 天</span></div>'
        '<span class="capital-hint" id="capital-hint">只存在你的瀏覽器，不會上傳。股數以收盤價估算，'
        f'停損請用實際買進價 × {1 - STOP:.2f}。停損看收盤，常一天跌過 {STOP:.0%}，回測（2025-01～2026-12，未分級）停損平均虧約 {SIZE_LOSS:.0%}，'
        '股數照這個算。</span></div></div>'
    )


# ── 今日新訊號 ─────────────────────────────────────────────

def _card(c: dict) -> str:
    price = float(c["close"])
    hits = set((c.get("routes") or "").split(","))
    routes = "".join(f'<span class="route{" hit" if k in hits else ""}">{label}</span>' for k, label in ROUTE_LABELS)
    shares = _shares(price)
    extra = []
    if "乖離大" in (c.get("alerts") or []) and c.get("bias10") is not None:
        extra.append(f"MA10 乖離 {c['bias10']:.0f}%")
    if c.get("type") == "續攻" and c.get("ret20_prev") is not None:
        extra.append(f"前 20 日漲 {c['ret20_prev']:.0f}%")
    elif c.get("rng20") is not None:
        extra.append(f"前 20 日區間 {c['rng20']:.0f}%")
    top = '<span class="chip-cons">近 21 天前 20 名</span>' if c.get("top21") else ""
    vr = "" if c.get("vr") is None else f'<span class="muted small">量比 {c["vr"]:.2f}</span>'
    return (
        f'<article class="card" data-price="{price}">'
        f'<div class="c-head"><span class="c-id">{_e(c["stock_id"])}</span><span class="c-name">{_e(c["stock_name"])}</span>'
        f'{_type_chip(c.get("type"))}</div>'
        f'<div class="price"><span class="close num">{_price(price)}</span><span class="chg num">{_signed(c.get("change_pct"))}</span>{vr}</div>'
        f'<div class="routes">{routes}</div>{platform_badge(c)}'
        '<div class="order">'
        f'<div><label>買幾股</label><strong class="shares num">{shares:,}</strong><small class="amount">約 {shares * price / 1e4:.1f} 萬</small></div>'
        f'<div><label>停損價</label><strong class="stop num">{price * (1 - STOP):.2f}</strong><small>−{STOP:.0%}</small></div>'
        f'<div><label>停損平均虧</label><strong class="loss num">{DEFAULT_CAPITAL * RISK / 1e4:.1f} 萬</strong><small>總資金 {RISK:.0%}</small></div>'
        '</div>'
        f'<div class="foot">{_alerts(c)}{top}{"".join(f"<span>{_e(x)}</span>" for x in extra)}'
        f'<span>+24% 參考價 <b class="num t24">{price * 1.24:.1f}</b></span></div>'
        '</article>'
    )


def _withdrawn_block(withdrawn: list, shareholder_date) -> str:
    """資料更新後撤回（同一訊號日重跑後不再符合）：附理由，提醒開盤先不要買。"""
    if not withdrawn:
        return ""
    rows = "".join(f'<li><b class="num">{_e(w["stock_id"])}</b> {_e(w.get("stock_name"))}：{_e(w["reason"])}</li>'
                   for w in withdrawn)
    when = "（籌碼／集保補齊後不再符合，開盤先不要買）"
    return f'<div class="withdrawn"><strong>資料更新後撤回 {len(withdrawn)} 檔</strong>{when}<ul>{rows}</ul></div>'


def _new_section(groups: list, withdrawn: list | None = None, shareholder_date=None, paused_n: int = 0,
                 strategy_paused: bool = False, strategy_paused_n: int = 0) -> str:
    n = sum(g["count"] for g in groups)
    head = ('<div class="sec-head"><h2 id="new-h">今日新訊號</h2>'
            f'<span class="count">{n} 檔</span><span class="hint">突破策略：漲停＋創 90 日高＋籌碼任一路線，明天開盤買</span></div>'
            + _withdrawn_block(withdrawn or [], shareholder_date))
    if not groups:
        why = (f'加權在季線下，暫停新倉：{paused_n} 檔符合條件，不推薦。' if paused_n else '收盤後沒有股票符合條件。')
        if strategy_paused:
            why = (f'突破策略暫停推薦中（回測最近 3 個月沒有都轉正）：{strategy_paused_n} 檔符合條件，不推薦。'
                   if strategy_paused_n else '突破策略暫停推薦中（回測最近 3 個月沒有都轉正）。') + (
                   f'另外加權在季線下，{paused_n} 檔被擋。' if paused_n else '')
        return f'<section aria-labelledby="new-h">{head}<div class="ui-empty"><strong>今天沒有新訊號</strong>{why}</div></section>'
    body = "".join(
        f'<div class="sector"><div class="sector-head">{_e(g["sector"])} <span class="n">{g["count"]} 檔</span></div>'
        f'<div class="cards">{"".join(_card(c) for c in g["cards"])}</div></div>'
        for g in groups)
    return f'<section aria-labelledby="new-h">{head}{body}</section>'


# ── 族群連漲觀察 ───────────────────────────────────────────

def _streak_row(r: dict) -> str:
    return (
        f'<tr><td>{_e(r["stock_id"])} {_e(r["stock_name"])}</td><td>{_e(r["meta_sector"])}</td>'
        f'<td class="r num" data-v="{r["sector_streak"]}">{r["sector_streak"]} 天</td>'
        f'<td class="r num" data-v="{r["sector_chg"]}">{_signed(r["sector_chg"], nd=2)}</td>'
        f'<td class="r num" data-v="{r["change_pct"]}">{_signed(r["change_pct"], nd=2)}</td>'
        f'<td class="r num" data-v="{r["vr"]}">{r["vr"]:.2f}</td>'
        f'<td class="r num" data-v="{r["close"]}">{_price(r["close"])}</td></tr>'
    )


def _streak_section(rows: list) -> str:
    head = ('<div class="sec-head"><h2 id="streak-h">族群連漲觀察</h2>'
            f'<span class="count">{len(rows)} 檔</span><span class="hint">族群（等權）連續收漲 ≥ 3 天，成員今天收漲、量 ≥ 前 20 日均量 1.5 倍。'
            '只是觀察，不是推薦、不記成績單。回測（2025 起，加權在季線上的日子，未分級）：之後 20 日平均 +5.8%，'
            '股票池平均 +3.2%、只看帶量上漲 +4.6%；季線下沒有穩定優勢</span></div>')
    if not rows:
        return f'<section aria-labelledby="streak-h">{head}<div class="ui-empty">今天沒有族群連漲 3 天以上又帶量上漲的股票。</div></section>'
    return (
        f'<section aria-labelledby="streak-h">{head}<div class="hx-scroller"><div class="hx-wrap table-wrap"><table class="sortable s1"><thead><tr>'
        '<th>股票</th><th>族群</th><th class="r" data-sort>族群連漲</th><th class="r" data-sort>族群今天</th>'
        '<th class="r" data-sort>今天漲幅</th><th class="r" data-sort title="今天量 ÷ 前 20 日均量">量比</th>'
        '<th class="r" data-sort>收盤</th></tr></thead>'
        f'<tbody>{"".join(_streak_row(r) for r in rows)}</tbody></table></div></div></section>'
    )


# ── 一字鎖 ─────────────────────────────────────────────────

def _one_word_row(r: dict) -> str:
    when = '<span class="chip-cons">今天</span>' if r.get("today") else f'<span class="num">{_e(r["last_date"][5:].replace("-", "/"))}</span>'
    return (
        f'<tr><td>{_e(r["stock_id"])} {_e(r["stock_name"])}</td><td>{_e(r["meta_sector"])}</td>'
        f'<td data-v="{_e(r["last_date"])}">{when}</td><td class="r num" data-v="{r["count"]}">{r["count"]}</td>'
        f'<td class="r num" data-v="{r["streak"]}">{r["streak"]}</td><td class="r num" data-v="{r["close"]}">{_price(r["close"])}</td>'
        f'<td class="r num" data-v="{r["volume"]}">{r["volume"]:,}</td>'
        f'<td class="r num" data-v="{r["turnover20"]}">{r["turnover20"]:.2f}</td></tr>'
    )


def _one_word_section(rows: list) -> str:
    head = ('<div class="sec-head"><h2 id="lock-h">一字鎖</h2>'
            f'<span class="count">{len(rows)} 檔</span><span class="hint">近 10 個交易日開盤就鎖漲停到收盤（開高低收同價）。'
            '只列出來，不是策略訊號，也沒有過濾流動性；量小通常買不到</span></div>')
    if not rows:
        return f'<section aria-labelledby="lock-h">{head}<div class="ui-empty">近 10 個交易日沒有一字鎖。</div></section>'
    return (
        f'<section aria-labelledby="lock-h">{head}<div class="hx-scroller"><div class="hx-wrap table-wrap"><table class="sortable s1"><thead><tr>'
        '<th>股票</th><th>族群</th><th data-sort>最後一次</th><th class="r" data-sort>次數</th>'
        '<th class="r" data-sort title="最後一次往回數，連續幾個交易日都是一字鎖">連續</th><th class="r" data-sort>收盤</th>'
        '<th class="r" data-sort>當天量（張）</th><th class="r" data-sort>20 日均成交值（億）</th></tr></thead>'
        f'<tbody>{"".join(_one_word_row(r) for r in rows)}</tbody></table></div></div></section>'
    )


# ── 仍有效／已失效 ─────────────────────────────────────────

def _sig_close(c: dict) -> str:
    """推薦日收盤（原始價）；之後有除權息時下面加一行換算後的價位，推薦後漲跌與失效線用它。"""
    adj = c.get("signal_close_adj")
    if adj is None:
        return _price(c["signal_close"])
    return f'{_price(c["signal_close"])}<br><small class="muted" title="推薦後遇到除權息，換算成今天的價位；停損線跟著它">除權息後 {_price(adj)}</small>'


def _active_section(active: list, invalid: list) -> str:
    head = ('<div class="sec-head"><h2 id="active-h">前幾天的推薦，仍有效</h2>'
            f'<span class="count">{len(active)} 檔</span><span class="hint">保留 3 個交易日；股數和停損用現價重算</span></div>')
    if active:
        rows = "".join(
            f'<tr class="row-price" data-price="{c["close"]}"><td><span class="num">{_e(c["signal_date"][5:])}</span> '
            f'<span class="dayn">第 {c["day_n"]} 天</span></td><td>{_e(c["stock_id"])} {_e(c["stock_name"])}</td>'
            f'<td>{_e(_type_label(c.get("type")))}</td>'
            f'<td class="r num">{_sig_close(c)}</td><td class="r num">{_price(c["close"])}</td>'
            f'<td class="r num">{_signed(c.get("since_signal_pct"))}</td>'
            f'<td class="r num shares">{_shares(float(c["close"])):,}</td>'
            f'<td class="r num stop">{float(c["close"]) * (1 - STOP):.2f}</td><td>{_alerts(c)}</td></tr>'
            for c in active)
        table = ('<div class="hx-scroller"><div class="hx-wrap table-wrap"><table class="s2"><thead><tr><th>推薦日</th><th>股票</th><th>型態</th>'
                 '<th class="r">推薦日收盤</th><th class="r">現價</th><th class="r">推薦後</th><th class="r">買幾股</th>'
                 f'<th class="r">停損價</th><th>提醒</th></tr></thead><tbody>{rows}</tbody></table></div></div>')
    else:
        table = '<div class="ui-empty">前兩天的推薦都已失效或沒有推薦。</div>'
    inv = ""
    if invalid:
        rows = "".join(
            f'<tr><td class="num">{_e(c["signal_date"][5:])}</td><td>{_e(c["stock_id"])} {_e(c["stock_name"])}</td>'
            f'<td class="r num">{_sig_close(c)}</td><td class="r num">{_price(c["close"])}</td>'
            f'<td class="r num">{_signed(c.get("since_signal_pct"))}</td></tr>' for c in invalid)
        inv = (f'<details class="invalid"><summary>已失效 {len(invalid)} 檔（跌破推薦日收盤 −{STOP:.0%}）</summary>'
               '<div class="hx-scroller"><div class="hx-wrap table-wrap"><table class="s2"><thead><tr><th>推薦日</th><th>股票</th><th class="r">推薦日收盤</th>'
               f'<th class="r">現價</th><th class="r">推薦後</th></tr></thead><tbody>{rows}</tbody></table></div></div></details>')
    return f'<section aria-labelledby="active-h">{head}{table}{inv}</section>'


# ── 近 21 天最強 ───────────────────────────────────────────

def _status(s: str) -> str:
    if s == "拉回中":
        return '<span class="chip-cons">拉回中</span>'
    return f'<span class="muted">{_e(s)}</span>'


def _leader_stock_row(r: dict) -> str:
    vr = r.get("vr5_20")
    return (
        f'<tr><td class="num" data-v="{r["rank"]}">{r["rank"]}</td><td>{_e(r["stock_id"])} {_e(r["stock_name"])}</td>'
        f'<td>{_e(r["meta_sector"])}</td><td class="r num" data-v="{r["ret21"]}">{_signed(r["ret21"])}</td>'
        f'<td class="r num" data-v="{r["from_high"]}">{_signed(r["from_high"])}</td>'
        f'<td class="r num" data-v="{r["rng5"]}">{r["rng5"]:.1f}%</td>'
        f'<td class="r num" data-v="{"" if vr is None else vr}">{"—" if vr is None else f"{vr:.2f}"}</td>'
        f'<td>{_status(r["status"])}</td></tr>'
    )


def _sector_row(i: int, r: dict) -> str:
    """族群列＋可展開的成員個股排行（點族群名稱開合）。"""
    members = r.get("members") or []
    mid = f"sec-m-{i}"
    name = (f'<button type="button" class="sec-toggle" aria-expanded="false" aria-controls="{mid}">{_e(r["sector"])}'
            f' <span class="muted small">{r["n"]} 檔</span></button>' if members
            else f'{_e(r["sector"])} <span class="muted small">{r["n"]} 檔</span>')
    row = (f'<tr><td class="num">{r["rank"]}</td><td>{name}</td>'
           f'<td class="r num">{_signed(r["ret21"])}</td><td class="r num">{_signed(r["from_high"])}</td>'
           f'<td class="r num">{r["rng5"]:.1f}%</td><td>{_status(r["status"])}</td></tr>')
    if not members:
        return row
    inner = "".join(
        f'<tr><td class="num">{m["rank"]}</td><td>{_e(m["stock_id"])} {_e(m["stock_name"])}</td>'
        f'<td class="r num">{_signed(m["ret21"])}</td><td class="r num">{_signed(m["from_high"])}</td>'
        f'<td>{_status(m["status"])}</td></tr>' for m in members)
    return (row + f'<tr id="{mid}" class="sec-members" hidden><td colspan="6"><table class="mini"><thead><tr><th>#</th>'
            '<th>股票</th><th class="r">21 日</th><th class="r" title="今天收盤 ÷ 近 21 個交易日最高收盤 − 1（用收盤價）；0.0% ＝ 收在 21 日新高">離 21 日高</th><th>狀態</th></tr></thead>'
            f'<tbody>{inner}</tbody></table></td></tr>')


def _leaders_section(lead: dict) -> str:
    lead = lead or {}
    sectors, stocks = lead.get("sectors") or [], lead.get("stocks") or []
    head = ('<div class="sec-head"><h2 id="lead-h">近 21 天最強</h2><span class="hint">漲幅排行採還原價。標「拉回中」的是離 21 日高點'
            '已跌 10% 以上（族群 8%）。回測（2025-01～2026-10，未分級）前 20 名裡拉回中之後 20 日平均 +7.9%，上攻中 +5.4%，整理中 +1.8%</span></div>')
    if not stocks and not sectors:
        return f'<section aria-labelledby="lead-h">{head}<div class="ui-empty">資料不足 22 個交易日。</div></section>'
    sec_rows = "".join(_sector_row(i, r) for i, r in enumerate(sectors))
    stk_rows = "".join(_leader_stock_row(r) for r in stocks)
    return (
        f'<section aria-labelledby="lead-h">{head}<div class="split lead-tables">'
        f'<div><h3>族群 前 {len(sectors)}</h3><div class="hx-scroller"><div class="hx-wrap table-wrap"><table class="sectors s2"><thead><tr><th>#</th><th>族群</th>'
        '<th class="r">21 日</th><th class="r" title="今天收盤 ÷ 近 21 個交易日最高收盤 − 1（用收盤價）；0.0% ＝ 收在 21 日新高">離 21 日高</th><th class="r">5 日區間</th><th>狀態</th></tr></thead>'
        f'<tbody>{sec_rows}</tbody></table></div></div><p class="score-note">點族群名稱展開成員個股排行。</p></div>'
        f'<div><h3>個股 前 {len(stocks)}</h3><div class="hx-scroller"><div class="hx-wrap table-wrap"><table class="sortable s2"><thead><tr>'
        '<th data-sort>#</th><th>股票</th><th>族群</th><th class="r" data-sort>21 日</th><th class="r" data-sort title="今天收盤 ÷ 近 21 個交易日最高收盤 − 1（用收盤價）；0.0% ＝ 收在 21 日新高">離 21 日高</th>'
        '<th class="r" data-sort>5 日區間</th><th class="r" data-sort>量比 5/20</th><th>狀態</th></tr></thead>'
        f'<tbody>{stk_rows}</tbody></table></div></div><p class="score-note">點欄位標題可排序。</p></div>'
        '</div></section>'
    )


# ── 成績單 ────────────────────────────────────────────────

def _tile(label: str, value: str, note: str, lag: bool = False) -> str:
    return (f'<div class="tile"><label>{label}</label><strong class="num">{value}</strong>'
            f'<small class="{"lag" if lag else ""}">{note}</small></div>')


def _r(v) -> str:
    return _signed(v, "R", 2)


def _score_tiles(s: dict) -> str:
    n = s.get("n") or 0
    enough = n >= 20      # 已出場 20 筆以上才跟回測比高低
    same = s.get("backtest_same_period") or {}
    # 2026-12-22：比較基準改成「回測同期」（實盤開始日起的同一批訊號），全期平均會把近月衰退蓋掉；沒有同期才用全期
    use_same = bool(same.get("n"))
    ref = same if use_same else BACKTEST_REF
    tag = "回測同期" if use_same else "回測"

    def cmp(key, fmt):
        v, rv = s.get(key), ref.get(key)
        full = f"（全期 {fmt(BACKTEST_REF[key])}）" if use_same else ""
        if rv is None:
            return ("—" if v is None else fmt(v)), f"{tag} —{full}", False
        if v is None:
            return "—", f"{tag} {fmt(rv)}{full}", False
        # 畫面上數字相同（1.9% 對 2.0% 都寫 2%）或每筆平均只差 0.1R 以內，不算低
        lag = enough and v < rv and fmt(v) != fmt(rv) and not (key == "mean_r" and round(rv - v, 2) <= LAG_R)
        return fmt(v), f"{tag} {fmt(rv)}{full}{'（低於回測）' if lag else ''}", lag

    tiles = [_tile("推薦筆數", f'{n + (s.get("open_n") or 0) + (s.get("unfilled_n") or 0)}',
                   f'已出場 {n}・持有中 {s.get("open_n") or 0}')]
    for label, key, fmt in (("勝率", "win_rate", lambda v: f"{v:.0%}"), ("賺賠比", "payoff", lambda v: f"{v:.1f}"),
                            ("每筆平均", "mean_r", lambda v: f"{v:+.2f}R"), ("獲利因子 PF", "pf", lambda v: f"{v:.2f}")):
        value, note, lag = cmp(key, fmt)
        tiles.append(_tile(label, value, note, lag))
    tiles.append(_tile("買不到", str(s.get("unfilled_n") or 0), "隔天一字漲停"))
    return f'<div class="score">{"".join(tiles)}</div>'


def _pf(v) -> str:
    return "—" if v is None else f"{float(v):.2f}"


def _type_label(t) -> str:
    return TYPE_LABELS.get(t, (t or "",))[0]


def _month_row(r: dict, peak: float) -> str:
    mr = r.get("mean_r")
    bar = "" if mr is None else f'<span class="bar" style="width:{abs(mr) / peak * 80:.0f}px"></span>'
    return (f'<tr><td class="num">{_e(r["month"])}</td><td class="r num">{r["n"]}</td>'
            f'<td class="r num">{_ratio(r.get("win_rate"))}</td><td class="r num">{_r(mr)}{bar}</td>'
            f'<td class="r num">{_pf(r.get("pf"))}</td></tr>')


def _score_tables(s: dict) -> str:
    by_type = "".join(
        f'<tr><td>{_e(_type_label(r["type"]))}</td><td class="r num">{r["n"]}</td>'
        f'<td class="r num">{_r(r.get("mean_r"))}</td><td class="r num">{_pf(r.get("pf"))}</td></tr>'
        for r in s.get("by_type") or [])
    months = sorted(s.get("by_month") or [], key=lambda r: r["month"], reverse=True)
    peak = max([abs(r["mean_r"]) for r in months if r.get("mean_r") is not None] or [1]) or 1
    by_month = "".join(_month_row(r, peak) for r in months)
    return (
        '<div class="split"><div><h3>分型態</h3><div class="hx-scroller"><div class="hx-wrap table-wrap"><table><thead><tr><th>型態</th><th class="r">筆數</th>'
        f'<th class="r">每筆</th><th class="r">PF</th></tr></thead><tbody>{by_type}</tbody></table></div></div></div>'
        '<div><h3>按月（推薦月份）</h3><div class="hx-scroller"><div class="hx-wrap table-wrap"><table><thead><tr><th>月份</th><th class="r">筆數</th>'
        f'<th class="r">勝率</th><th class="r">每筆</th><th class="r">PF</th></tr></thead><tbody>{by_month}</tbody></table></div></div></div></div>'
    )


def _pct100(v) -> str:
    return _signed(None if v is None else float(v) * 100)


def _dv(v) -> str:
    return "" if v is None else _e(v)


def _detail_row(r: dict) -> str:
    reason = r.get("exit_reason") or "等待進場"
    closed = reason not in ("持有中", "買不到", "撤回", "等待進場")
    return (
        f'<tr><td class="num" data-v="{_e(r["signal_date"])}">{_e(r["signal_date"][2:])}</td>'
        f'<td>{_e(r["stock_id"])} {_e(r.get("stock_name"))}</td><td>{_e(_type_label(r.get("type")))}</td>'
        f'<td class="r num">{_price(r.get("entry_price"))}</td>'
        f'<td class="r num">{_price(r.get("exit_price")) if closed else ""}</td>'
        f'<td class="{"" if closed else "muted"}">{_e(reason)}</td>'
        f'<td class="r num" data-v="{_dv(r.get("ret"))}">{_pct100(r.get("ret"))}</td>'
        f'<td class="r num" data-v="{_dv(r.get("r_multiple"))}">{_r(r.get("r_multiple")) if closed else "—"}</td>'
        f'<td class="r num" data-v="{_dv(r.get("mfe"))}">{_pct100(r.get("mfe"))}</td></tr>'
    )


def _detail_table(rows: list) -> str:
    if not rows:
        return ""
    return (
        f'<h3 class="detail-h">明細（{len(rows)} 筆，點欄位標題可排序）</h3><div class="hx-scroller"><div class="hx-wrap table-wrap"><table class="sortable s2" id="score-detail"><thead><tr>'
        '<th data-sort>推薦日</th><th>股票</th><th>型態</th><th class="r">進場</th><th class="r">出場</th><th>原因</th>'
        '<th class="r" data-sort>報酬</th><th class="r" data-sort>R</th><th class="r" data-sort>最高曾漲</th></tr></thead>'
        f'<tbody>{"".join(_detail_row(r) for r in rows)}</tbody></table></div></div>'
        + (f'<button type="button" class="more-rows" id="score-more" aria-controls="score-detail" hidden>顯示全部 {len(rows)} 筆</button>'
           if len(rows) > DETAIL_ROWS else "")
    )


def _score_section(summary: dict, rows: list) -> str:
    head = ('<div class="sec-head"><h2 id="score-h">推薦成績單</h2><span class="hint">每筆推薦依規則追蹤到出場'
            f'（停損 {STOP:.0%}、回落 {TRAIL:.0%}、{MAX_HOLD} 天），跟回測（2025-01～2026-12，未分級）並列</span></div>')
    s = summary or {}
    if not s.get("n") and not s.get("open_n") and not rows:
        return f'<section aria-labelledby="score-h">{head}<div class="ui-empty">還沒有推薦紀錄。</div></section>'
    note = (f'<p class="score-note">已出場滿 20 筆才比較高低；顯示的數字相同，或每筆平均差 {LAG_R}R 以內，不標「低於回測」。實際明顯比回測差時，要回頭檢查規則是否過度擬合，'
            '或市場是否改變。回測採官方行情（2025-01～2026-12，未分級）。</p>')
    return f'<section aria-labelledby="score-h">{head}{_score_tiles(s)}{note}{_score_tables(s)}{_detail_table(rows)}</section>'


# ── 組頁 ──────────────────────────────────────────────────

PAGE_CSS = r"""
*{box-sizing:border-box}
.num{font-family:var(--ui-mono);font-variant-numeric:tabular-nums}
.up{color:var(--ui-up)}.down{color:var(--ui-down)}.muted{color:var(--ui-ink-2)}.small{font-size:.75rem}
.market{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:1px;background:var(--ui-border);border:1px solid var(--ui-border);border-radius:var(--ui-radius);overflow:hidden}
.mcell{padding:10px 14px;background:var(--ui-panel);min-width:0}
.mcell label{display:block;color:var(--ui-ink-3);font-size:.75rem;letter-spacing:.06em}
.mcell strong{display:block;margin-top:2px;font-size:1rem}
.mcell small{color:var(--ui-ink-3);font-size:.75rem}
.market-note{margin:6px 0 0;color:var(--ui-ink-3);font-size:.75rem}
.ma60-note{margin:8px 0 0;color:var(--ui-ink);font-size:.8125rem;font-weight:700}
.margin-note{margin:6px 0 0;color:var(--ui-ink-2);font-size:.75rem}
.capital{margin-top:16px;border-bottom:1px solid var(--ui-border)}
.capital-inner{display:flex;flex-wrap:wrap;align-items:center;gap:10px 22px;padding-block:10px}
.capital-field{display:flex;align-items:center;gap:10px}
.capital label{color:var(--ui-ink-2);font-size:.75rem;font-weight:500}
.capital input{width:150px;min-height:40px;padding:6px 10px;border:1px solid var(--ui-border-strong);border-radius:6px;background:var(--ui-panel-2);color:var(--ui-ink);font:500 1rem var(--ui-mono)}
.capital input:focus-visible{outline:2px solid var(--ui-muted);outline-offset:1px}
.rule{display:flex;gap:16px;flex-wrap:wrap;color:var(--ui-ink-2);font-size:.75rem}.rule b{color:var(--ui-ink)}
.capital-hint{flex-basis:100%;margin-top:-4px;color:var(--ui-ink-3);font-size:.75rem}
section{margin-top:24px}
.sec-head{display:flex;align-items:baseline;gap:10px;flex-wrap:wrap;margin-bottom:10px}
.sec-head h2{margin:0;font-size:1.125rem;font-weight:700}
.sec-head .count{color:var(--ui-muted);font:700 .75rem var(--ui-mono)}
.sec-head .hint{color:var(--ui-ink-3);font-size:.75rem}
.sector{margin-top:14px}
.sector-head{display:flex;align-items:center;gap:8px;margin-bottom:8px;color:var(--ui-ink-2);font-size:.8125rem;font-weight:700}
.sector-head .n{color:var(--ui-ink);font-family:var(--ui-mono)}
.sector-head::after{content:"";flex:1;height:1px;background:var(--ui-border)}
.cards{display:grid;grid-template-columns:repeat(auto-fill,minmax(330px,1fr));gap:10px}
.card{display:grid;gap:10px;padding:14px;background:var(--ui-panel);border:1px solid var(--ui-border);border-radius:var(--ui-radius);min-width:0;transition:border-color .15s}
.card:hover{border-color:var(--ui-border-strong)}
.c-head{display:flex;align-items:baseline;gap:8px;min-width:0}
.c-id{color:var(--ui-ink-3);font:700 .75rem var(--ui-mono)}
.c-name{font-size:1.125rem;font-weight:700;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.type{margin-left:auto;padding:1px 8px;border:1px solid var(--ui-border-strong);border-radius:999px;font-size:.75rem;font-weight:700;white-space:nowrap}
.type.box{color:var(--ui-ink)}.type.run{color:var(--ui-muted)}
.price{display:flex;align-items:baseline;gap:10px}
.price .close{font-size:1.125rem;font-weight:700}.price .chg{font-size:.875rem;font-weight:700}
.routes{display:flex;flex-wrap:wrap;gap:5px}
.route{padding:1px 7px;border-radius:999px;font-size:.75rem;border:1px solid var(--ui-border);color:var(--ui-ink-3)}
.route.hit{color:var(--ui-ink);border-color:var(--ui-border-strong);background:var(--ui-panel-2)}
.order{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:1px;background:var(--ui-border);border:1px solid var(--ui-border);border-radius:6px;overflow:hidden}
.order div{padding:7px 9px;background:var(--ui-panel-2);min-width:0}
.order label{display:block;color:var(--ui-ink-3);font-size:.75rem;letter-spacing:.04em}
.order strong{display:block;font-size:.875rem;font-weight:700}
.order small{color:var(--ui-ink-3);font:.75rem var(--ui-mono)}
.foot{display:flex;flex-wrap:wrap;align-items:center;gap:6px 10px;color:var(--ui-ink-3);font-size:.75rem}
.alert{padding:1px 7px;border-radius:999px;font-size:.75rem;font-weight:700;color:var(--ui-ink);border:1px solid var(--ui-border-strong);background:var(--ui-surface-2)}
.chip-cons{padding:1px 7px;border-radius:999px;font-size:.75rem;font-weight:700;color:var(--ui-muted);border:1px solid var(--ui-border-strong);background:var(--ui-surface-2);white-space:nowrap}
.table-wrap{overflow-x:auto;border:1px solid var(--ui-border);border-radius:var(--ui-radius)}
table{width:100%;border-collapse:separate;border-spacing:0;font-size:.875rem}   /* 合併框線會被固定欄的底色蓋掉 */
th,td{padding:8px 10px;text-align:left;white-space:nowrap;border-bottom:1px solid var(--ui-border)}
th{color:var(--ui-ink-3);font-size:.75rem;font-weight:500;letter-spacing:.04em;background:var(--ui-panel)}
th[data-sort]{cursor:pointer;user-select:none}th[data-sort]:hover{color:var(--ui-ink)}
th[aria-sort=ascending]::after{content:" ▲"}th[aria-sort=descending]::after{content:" ▼"}
td.r,th.r{text-align:right}
tbody tr:last-child td{border-bottom:0}
tbody tr:hover td{background:var(--ui-panel)}
/* 左右捲動時股票（族群）名稱留在左邊：s1＝第 1 欄、s2＝第 2 欄 */
.s1>thead>tr>th:first-child,.s1>tbody>tr>td:first-child,.s2>thead>tr>th:nth-child(2),.s2>tbody>tr>td:nth-child(2){position:sticky;left:0;z-index:1}
.s1>tbody>tr>td:first-child,.s2>tbody>tr>td:nth-child(2){background:var(--ui-bg)}
.s1>tbody>tr:hover>td:first-child,.s2>tbody>tr:hover>td:nth-child(2){background:var(--ui-panel)}
.hx-pin-row{font-size:.75rem}.hx-pin-cell{padding:8px 10px}
.more-rows{margin-top:12px;min-height:44px;padding:0 16px;border:1px solid var(--ui-border-strong);border-radius:6px;background:var(--ui-panel-2);color:var(--ui-ink);font-size:13px;cursor:pointer}
.more-rows:hover{background:var(--ui-panel)}.more-rows:focus-visible{outline:2px solid var(--ui-muted);outline-offset:2px}
.dayn{display:inline-block;padding:0 6px;border-radius:999px;background:var(--ui-panel-2);color:var(--ui-ink-2);font-size:.75rem}
details.invalid{margin-top:10px}
details.invalid summary{cursor:pointer;color:var(--ui-ink-2);font-size:.8125rem;min-height:36px;display:flex;align-items:center}
details.invalid summary:focus-visible{outline:2px solid var(--ui-muted);outline-offset:2px}
details.invalid table{color:var(--ui-ink-3)}
.score{display:grid;grid-template-columns:repeat(auto-fit,minmax(130px,1fr));gap:10px}
.tile{padding:10px 12px;background:var(--ui-panel);border:1px solid var(--ui-border);border-radius:var(--ui-radius)}
.tile label{display:block;color:var(--ui-ink-3);font-size:.75rem;letter-spacing:.05em}
.tile strong{display:block;font-size:1.125rem;font-weight:700}
.tile small{display:block;color:var(--ui-ink-3);font:.75rem var(--ui-mono)}.tile small.lag{color:var(--ui-ink)}
.score-note{margin:8px 0 0;color:var(--ui-ink-3);font-size:.75rem}
.split{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,2fr);gap:14px;margin-top:14px}
.lead-tables{grid-template-columns:minmax(504px,1fr) minmax(0,1.8fr)}
@media(max-width:1200px){.lead-tables{grid-template-columns:minmax(0,1fr)}}
.split h3,.detail-h{margin:0 0 6px;color:var(--ui-ink-2);font-size:.75rem;font-weight:700}.detail-h{margin-top:18px}
.sec-toggle{display:inline-flex;align-items:center;gap:6px;min-height:28px;margin-block:-6px;padding:0;border:0;background:none;color:var(--ui-ink);font:inherit;cursor:pointer;text-align:left}
.sec-toggle::before{content:"▸";display:inline-block;color:var(--ui-ink-2);font-size:.875rem;line-height:1;transition:transform .15s}
.sec-toggle[aria-expanded=true]::before{transform:rotate(90deg)}
.sec-toggle:hover{text-decoration:underline}.sec-toggle:focus-visible{outline:2px solid var(--ui-muted);outline-offset:2px}
tr.sec-members>td{padding:0 0 10px 18px;background:var(--ui-panel);white-space:normal}
table.mini{font-size:.75rem}table.mini th,table.mini td{padding:5px 8px}table.mini th{background:transparent}
.bar{display:inline-block;height:6px;border-radius:999px;vertical-align:middle;margin-left:6px;background:var(--ui-muted)}
.withdrawn{margin-bottom:12px;padding:10px 14px;border:1px solid var(--ui-border-strong);border-radius:var(--ui-radius);background:var(--ui-surface-2);color:var(--ui-ink-2);font-size:.8125rem}
.withdrawn strong{color:var(--ui-ink)}.withdrawn ul{margin:6px 0 0;padding-left:18px}.withdrawn li{margin:2px 0}
.page-foot{margin-top:40px;color:var(--ui-ink-3);font-size:.75rem}
@media(max-width:760px){.market{grid-template-columns:repeat(2,minmax(0,1fr))}.market .mcell:last-child{grid-column:1/-1}.cards{grid-template-columns:minmax(0,1fr)}.split{grid-template-columns:minmax(0,1fr)}}
@media(prefers-reduced-motion:reduce){.card{transition:none}}
"""

PAGE_JS = r"""
(function(){
  var KEY=%KEY%, RISK=%RISK%, SIZE_LOSS=%LOSS%, input=document.getElementById("capital");
  function fmt(n){return Math.round(n).toLocaleString("en-US")}
  function read(){try{return localStorage.getItem(KEY)}catch(e){return null}}
  function save(v){try{localStorage.setItem(KEY,v)}catch(e){}}
  function capital(){var v=Number(String(input.value).replace(/[^\d.]/g,""));return v>0?v:0}
  function render(){
    var risk=capital()*RISK;
    document.getElementById("risk").textContent=fmt(risk);
    document.querySelectorAll(".card[data-price]").forEach(function(card){
      var p=Number(card.dataset.price), shares=Math.floor(risk/(p*SIZE_LOSS));
      card.querySelector(".shares").textContent=fmt(shares);
      card.querySelector(".amount").textContent="約 "+(shares*p/10000).toFixed(1)+" 萬";
      card.querySelector(".loss").textContent=(risk/10000).toFixed(1)+" 萬";
    });
    document.querySelectorAll(".row-price[data-price]").forEach(function(tr){
      var p=Number(tr.dataset.price);
      tr.querySelector(".shares").textContent=fmt(Math.floor(risk/(p*SIZE_LOSS)));
    });
  }
  var saved=read(); if(saved){input.value=saved}
  input.addEventListener("input",function(){save(input.value);render()});
  input.addEventListener("blur",function(){if(capital()){input.value=fmt(capital());save(input.value)}});
  render();
  document.querySelectorAll(".sec-toggle").forEach(function(b){
    b.addEventListener("click",function(){
      var open=b.getAttribute("aria-expanded")==="true", row=document.getElementById(b.getAttribute("aria-controls"));
      b.setAttribute("aria-expanded",open?"false":"true"); if(row){row.hidden=open}
    });
  });
  document.querySelectorAll("table.sortable th[data-sort]").forEach(function(th){
    th.tabIndex=0;
    function sort(){
      var table=th.closest("table"), col=Array.prototype.indexOf.call(th.parentNode.children,th);
      var dir=th.getAttribute("aria-sort")==="descending"?"ascending":"descending";
      table.querySelectorAll("th[aria-sort]").forEach(function(x){x.removeAttribute("aria-sort")});
      th.setAttribute("aria-sort",dir);
      var body=table.tBodies[0], rows=Array.prototype.slice.call(body.rows);
      function key(tr){var td=tr.cells[col], v=td.dataset.v!==undefined?td.dataset.v:td.textContent; var n=Number(v); return v!==""&&!isNaN(n)?n:v}
      rows.sort(function(a,b){var x=key(a),y=key(b); if(x===y)return 0; if(x===""||x===undefined)return 1; if(y===""||y===undefined)return -1; return (x<y?-1:1)*(dir==="ascending"?1:-1)});
      rows.forEach(function(tr){body.appendChild(tr)});
    }
    th.addEventListener("click",sort);
    th.addEventListener("keydown",function(e){if(e.key==="Enter"||e.key===" "){e.preventDefault();sort()}});
  });
  var more=document.getElementById("score-more");
  if(more){                                    // 明細先列前幾筆；排序後照新順序取前幾筆
    var tb=document.getElementById("score-detail").tBodies[0], all=false;
    var limit=function(){Array.prototype.forEach.call(tb.rows,function(tr,i){tr.hidden=!all&&i>=%ROWS%})};
    more.dataset.label=more.textContent; more.hidden=false; more.setAttribute("aria-expanded","false");
    more.addEventListener("click",function(){all=!all;limit();more.textContent=all?"只看前 %ROWS% 筆":more.dataset.label;more.setAttribute("aria-expanded",String(all))});
    new MutationObserver(limit).observe(tb,{childList:true}); limit();
  }
})();
"""


def render(payload: dict) -> str:
    p = payload
    js = (PAGE_JS.replace("%KEY%", f'"{CAPITAL_KEY}"').replace("%RISK%", str(RISK)).replace("%LOSS%", str(SIZE_LOSS))
          .replace("%ROWS%", str(DETAIL_ROWS)) + PINNED_HEAD_JS)
    body = (
        _market(p.get("header"), p.get("taiex_above_ma20"), p.get("taiex_ma20_gap"),
                " ".join(x for x in (pause_note(p), ma60_note(p)) if x) or None, margin_note(p),
                drift_note((p.get("scorecard") or {}).get(STRATEGY), BACKTEST_REF["mean_r"]),
                p.get("taiex_above_ma60"), p.get("taiex_ma60_gap"))
        + _capital()
        + _new_section(p.get("new") or [], p.get("withdrawn"), p.get("shareholder_date"), p.get("paused_n") or 0,
                       bool((p.get("strategy_pause") or {}).get("paused")), p.get("strategy_paused_n") or 0)
        + _active_section(p.get("active") or [], p.get("invalid") or [])      # 推薦的兩塊排一起，觀察名單放後面（2026-12-30 Cody）
        + _streak_section(p.get("streak_watch") or [])
        + _one_word_section(p.get("one_word") or [])
        + _leaders_section(p.get("leaders"))
        + _score_section((p.get("scorecard") or {}).get(STRATEGY), (p.get("scorecard_rows") or {}).get(STRATEGY) or [])
        + f'<p class="page-foot">R＝報酬 ÷ 停損 {STOP:.0%}。成績已扣手續費與證交稅。這是研究工具的訊號整理，買賣請自行判斷。</p>'
    )
    return (
        '<!doctype html><html lang="zh-Hant"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        f'<title>個股推薦 {_e(p.get("trade_date"))}</title><style>{SHARED_CSS}{PINNED_HEAD_CSS}{PAGE_CSS}</style></head><body>'
        f'{render_topbar("個股推薦", "recommend.html", p.get("trade_date"))}'
        f'<main class="ui-main">{dated_copy(body, p.get("trade_date"))}</main><script>{js}</script></body></html>'
    )


def generate(payload: dict, output_path: str = "docs/recommend.html") -> None:
    Path(output_path).parent.mkdir(parents=True, exist_ok=True)
    Path(output_path).write_text(render(payload), encoding="utf-8")
