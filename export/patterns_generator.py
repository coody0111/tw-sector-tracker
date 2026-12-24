"""
產生 docs/patterns.html — 量價形態掃描頁
"""
from collections import defaultdict
from datetime import date
from pathlib import Path
from urllib.parse import quote as _q

from export.formatting import format_price
from export.platform_badge import platform_badge
from export.ui_theme import SHARED_CSS, render_topbar

_BULLISH = {"雙底", "頭肩底", "收斂三角", "上升三角", "下降楔型", "多頭拐點", "VCP突破"}
_BEARISH = {"雙頂", "三角跌破"}
_NEUTRAL = {"箱型整理"}

# 回測勝率（from backtest_patterns 結果）
_WIN_RATE = {
    "雙底": ("D+10", "43%", "-1.1%"),
    "雙頂": ("D+10", "60%", "+4.3%"),  # 做空方向
}


def _gap_badge(r: dict) -> str:
    """Render future gap-scanner data without changing the legacy score."""
    direction = r.get("gap_direction")
    gap_pct = r.get("gap_pct")
    if not direction or gap_pct is None:
        return ""
    label = "向上跳空" if direction == "up" else "向下跳空"
    volume = r.get("gap_volume_confirmed")
    volume_text = "量能確認" if volume is True else ("量能不足" if volume is False else "")
    fill = r.get("gap_close_fill") or r.get("gap_intraday_fill")
    detail = " · " + fill if fill else ""
    return (f"<span class='ui-event-badge' data-direction='{direction}' title='跳空幅度 {gap_pct:.2f}%'>"
            f"{label} {gap_pct:.2f}%{(' · ' + volume_text) if volume_text else ''}{detail}</span>")


def _sparkline_svg(closes: list, width: int = 64, height: int = 22) -> str:
    """產生迷你折線圖 SVG。"""
    if not closes or len(closes) < 2:
        return ""
    lo, hi = min(closes), max(closes)
    if hi == lo:
        return ""
    xs = [round(i / (len(closes) - 1) * width, 1) for i in range(len(closes))]
    ys = [round(height - (c - lo) / (hi - lo) * height, 1) for c in closes]
    pts = " ".join(f"{x},{y}" for x, y in zip(xs, ys))
    return (f"<svg width='{width}' height='{height}' viewBox='0 0 {width} {height}' "
            f"style='display:inline-block;vertical-align:middle'>"
            f"<polyline points='{pts}' fill='none' stroke='var(--ui-muted)' stroke-width='1.5' "
            f"stroke-linejoin='round' stroke-linecap='round'/>"
            f"</svg>")


def _pct(v: float) -> str:
    sign = "+" if v > 0 else ""
    color = "var(--ui-up)" if v > 0 else ("var(--ui-down)" if v < 0 else "var(--ui-muted)")  # 台股：紅漲綠跌
    return f"<span style='color:{color}'>{sign}{v:.2f}%</span>"


def _score_badge(s: int) -> str:
    direction = " up" if s > 0 else " down" if s < 0 else ""
    return f"<span class='pattern-badge pattern-score{direction}'>{s:+d}</span>"


def _composite_badge(score: int | None) -> str:
    if score is None:
        return "<span style='color:var(--ui-muted);font-size:.72rem'>─</span>"
    return f"<span class='pattern-badge pattern-score'>綜合分 {score}</span>"


def _pattern_badges(patterns: list[str]) -> str:
    return " ".join(f"<span class='pattern-badge'>{pattern}</span>" for pattern in patterns)


def _inst_label(f: int, t: int) -> str:
    parts = []
    for name, streak in (("外資", f), ("投信", t)):
        if streak > 0:
            direction, label = "up", f"+{streak}"
        elif streak < 0:
            direction, label = "down", str(streak)
        else:
            continue
        parts.append(f"<span style='color:var(--ui-{direction});font-size:.7rem'>{name}{label}日</span>")
    return " ".join(parts) or "<span style='color:var(--ui-muted);font-size:.7rem'>─</span>"


def _holder_cell(lv_pct: float | None, sh_streak: int) -> str:
    if lv_pct is None:
        return "<span style='color:var(--ui-muted);font-size:.7rem'>─</span>"
    pct_color = "var(--ui-text)" if lv_pct >= 70 else "var(--ui-muted)"
    streak_str = ""
    if sh_streak > 0:
        streak_str = f"<span style='color:var(--ui-up);font-size:.7rem'> ↑{sh_streak}w</span>"
    elif sh_streak < 0:
        streak_str = f"<span style='color:var(--ui-down);font-size:.7rem'> ↓{abs(sh_streak)}w</span>"
    return f"<span style='color:{pct_color};font-size:.72rem;font-weight:700'>{lv_pct:.0f}%{streak_str}</span>"


def _signal_info_cell(r: dict) -> str:
    """訊號日 + 持倉天數 + 進/停/標價位 + R:R。"""
    anchor = r.get("anchor")
    stop   = r.get("stop")
    target = r.get("target")
    rr     = r.get("rr")
    days   = r.get("days_held")
    sig_dt = r.get("signal_date", "")[:10] if r.get("signal_date") else ""

    if anchor is None:
        return "<span style='color:var(--ui-muted);font-size:.7rem'>─</span>"

    rr_color = "var(--ui-up)" if (rr or 0) >= 2 else ("var(--ui-muted)" if (rr or 0) >= 1 else "var(--ui-down)")
    days_str = f"<span style='color:var(--ui-muted);font-size:.65rem'>D+{days}</span> " if days is not None else ""
    date_str = f"<span style='color:var(--ui-muted);font-size:.65rem'>{sig_dt}</span><br>" if sig_dt else ""
    levels = (
        f"<span style='font-size:.68rem'>"
        f"進<b style='color:var(--ui-text)'>{anchor:.2f}</b> "
        f"停<b style='color:var(--ui-down)'>{stop:.2f}</b> "
        f"標<b style='color:var(--ui-up)'>{target:.2f}</b>"
        f"</span>"
    )
    rr_badge = (
        f"<span style='color:{rr_color};font-size:.7rem;font-weight:700;margin-left:4px'>"
        f"R:{rr:.1f}</span>"
    ) if rr is not None else ""

    return f"{date_str}{days_str}{levels}{rr_badge}"


def _stock_row(r: dict) -> str:
    spark = _sparkline_svg(r.get("closes", []))
    comp = r.get("composite_score")
    lv_pct = r.get("lv12_15_pct")
    sh_streak = r.get("sh_streak", 0) or 0
    exch = r.get("exchange", "")
    exch_badge = (
        "<span style='color:var(--ui-text);font-size:.6rem;border:1px solid var(--ui-border-strong);border-radius:3px;padding:0 4px;margin-left:4px'>上市</span>" if exch == "TWSE"
        else "<span style='color:var(--ui-text);font-size:.6rem;border:1px solid var(--ui-border-strong);border-radius:3px;padding:0 4px;margin-left:4px'>上櫃</span>" if exch == "TPEx"
        else ""
    )
    price = r.get("close_price", "")
    price_str = format_price(price)
    gap = _gap_badge(r)
    return (
        f"<article class='ui-compact-card pattern-card' data-exchange='{exch}' data-search='{r['stock_id']} {r['stock_name']} {r['meta_sector']}'>"
        f"<div class='ui-card-head'><span class='ui-card-name'>{r['stock_name']}</span><span class='ui-card-id'>{r['stock_id']}{exch_badge}</span></div>"
        f"<div class='ui-card-meta'>{r['meta_sector']} · 收盤 <strong>{price_str or '─'}</strong> {_pct(r['change_pct'])}</div>"
        f"<div class='ui-card-stats'><span>量 {r['vol_ratio']:.1f}x</span>{_composite_badge(comp)} {spark}</div>"
        f"<div class='ui-card-stats'><span>{_pattern_badges(r['patterns'])}</span>{gap}</div>"
        f"{platform_badge(r)}"
        f"<details class='pattern-detail'><summary>展開證據與交易計畫</summary>"
        f"<div class='ui-card-detail'>訊號 {_signal_info_cell(r)} · 大戶 {_holder_cell(lv_pct, sh_streak)} · 法人 {_inst_label(r['inst_streak_foreign'], r['inst_streak_trust'])}</div>"
        f"</details></article>"
    )


def _table_header() -> str:
    cols = ["代號", "名稱", "族群", "收盤", "漲跌", "量比", "評分", "走勢", "形態", "訊號/進出價", "大戶", "法人"]
    ths = "".join(f"<th style='color:var(--ui-muted);font-weight:500;padding:6px 10px;text-align:left;"
                  f"border-bottom:1px solid var(--ui-border);white-space:nowrap'>{c}</th>" for c in cols)
    return f"<thead><tr>{ths}</tr></thead>"


def _section(title: str, rows: list[dict], subtitle: str = "") -> str:
    sub = f"<p style='color:var(--ui-muted);font-size:.75rem;margin:2px 0 10px'>{subtitle}</p>" if subtitle else ""
    body = ("".join(_stock_row(r) for r in rows) if rows else
            "<div class='ui-empty'><strong>目前沒有符合的標的</strong>資料不足或未命中訊號</div>")
    return (
        f"<section style='margin-bottom:32px'>"
        f"<h2 style='font-size:1.125rem;font-weight:800;margin:0 0 6px'>{title}</h2>"
        f"{sub}"
        f"<div class='ui-card-grid'>{body}</div></section>"
    )


def _meta_hits_section(results: list[dict], scope: str, trade_date: date) -> str:
    """族群型態熱區：badge 點擊展開該族群命中個股列表。"""
    # {meta: [(stock_id, stock_name, [patterns]}, ...]}
    meta_stocks: dict[str, list[dict]] = defaultdict(list)
    for r in results:
        meta = r.get("meta_sector", "")
        if not meta:
            continue
        bullish = [p for p in r["patterns"] if p in _BULLISH]
        if bullish:
            meta_stocks[meta].append(r)

    if not meta_stocks:
        return ""

    ranked = sorted(meta_stocks.items(), key=lambda x: len(x[1]), reverse=True)

    badges = []
    panels = []
    for meta, stocks in ranked:
        n   = len(stocks)
        mid = f"mh-{scope}-{_q(meta)}"

        # 展開面板：個股列表（table 確保欄位對齊）
        rows = []
        for r in sorted(stocks, key=lambda x: -(x.get("composite_score") or 0)):
            bullish_pats = [p for p in r["patterns"] if p in _BULLISH]
            pat_html = _pattern_badges(bullish_pats)
            chg = r["change_pct"]
            chg_color = "var(--ui-up)" if chg > 0 else "var(--ui-down)"
            sign = "+" if chg > 0 else ""
            price = r.get("close_price")
            price_str = format_price(price)
            rows.append(
                f"<tr data-exchange='{r.get('exchange', '')}' style='border-bottom:1px solid var(--ui-border)'>"
                f"<td style='color:var(--ui-text);font-weight:700;padding:4px 8px 4px 0;white-space:nowrap'>{r['stock_id']}</td>"
                f"<td style='color:var(--ui-muted);font-size:.78rem;padding:4px 8px;white-space:nowrap'>{r['stock_name']}</td>"
                f"<td style='color:var(--ui-text);font-size:.78rem;font-weight:600;text-align:right;padding:4px 8px;white-space:nowrap'>{price_str}</td>"
                f"<td style='color:{chg_color};font-size:.78rem;text-align:right;padding:4px 8px;white-space:nowrap'>{sign}{chg:.2f}%</td>"
                f"<td style='padding:4px 0'>{pat_html}</td>"
                f"</tr>"
            )
        panels.append(
            f"<div id='{mid}' hidden style='background:var(--ui-bg);border:1px solid var(--ui-border);"
            f"border-radius:6px;padding:10px 14px;margin-top:6px;margin-bottom:4px'>"
            f"<div class='pt-scroll' role='region' tabindex='0' aria-label='族群命中股票表'>"
            # 表頭讓全站自動排序（ui_theme.SORTABLE_TABLE_JS）點得到；原本沒有表頭，排不了（2026-12-03）
            f"<table style='width:100%;border-collapse:collapse'><thead><tr style='color:var(--ui-muted);font-size:.7rem;text-align:left'>"
            f"<th style='padding:2px 8px 4px 0;font-weight:600'>代號</th><th style='padding:2px 8px 4px;font-weight:600'>名稱</th>"
            f"<th style='padding:2px 8px 4px;font-weight:600'>收盤</th><th style='padding:2px 8px 4px;font-weight:600'>漲跌</th>"
            f"<th style='padding:2px 0 4px;font-weight:600'>形態</th></tr></thead><tbody>{''.join(rows)}</tbody></table>"
            f"</div></div>"
        )

        badges.append(
            f"<button type='button' class='meta-toggle' aria-controls='{mid}' aria-expanded='false' "
            f"onclick='toggleMeta(this)' style='min-height:44px;cursor:pointer;"
            f"background:var(--ui-surface);border:1px solid var(--ui-border-strong);border-radius:6px;"
            f"padding:4px 10px;color:var(--ui-text);font-size:.78rem;font-weight:600;white-space:nowrap'>"
            f"{meta}<span style='background:var(--ui-surface-2);border-radius:4px;padding:0 5px;"
            f"font-size:.7rem;margin-left:5px'>{n}</span></button>"
        )

    return (
        "<div style='margin-bottom:20px'>"
        "<div style='color:var(--ui-muted);font-size:.72rem;margin-bottom:6px;letter-spacing:.05em'>"
        f"今日（{trade_date:%m/%d}）族群型態熱區（點擊展開個股）</div>"
        "<div style='display:flex;flex-wrap:wrap;gap:6px'>"
        + "".join(badges)
        + "</div>"
        + "".join(panels)
        + "</div>"
        "<hr style='border-color:var(--ui-muted);margin:0 0 20px'>"
    )


def _backtest_row(name: str, n: int, w3: int, w5: int, w10: int, ret10: float) -> str:
    """生成一列回測資料，自動計算 2R 期望值（1:2 風險報酬比）。"""
    def _wc(w: int) -> str:
        c = "var(--ui-up)" if w >= 50 else ("var(--ui-muted)" if w >= 40 else "var(--ui-down)")
        return f"<td style='text-align:right;color:{c}'>{w}%</td>"
    ret_c = "var(--ui-up)" if ret10 > 0 else "var(--ui-down)"
    sign = "+" if ret10 > 0 else ""
    ev2r = 3 * (w10 / 100) - 1          # 2R 期望值 (1:2 RR)
    ev_c = "var(--ui-up)" if ev2r > 0 else "var(--ui-down)"
    ev_sign = "+" if ev2r > 0 else ""
    return (
        f"<tr><td>{name}</td>"
        f"<td style='text-align:right;color:var(--ui-muted)'>{n:,}</td>"
        f"{_wc(w3)}{_wc(w5)}{_wc(w10)}"
        f"<td style='text-align:right;color:{ret_c}'>{sign}{ret10:.1f}%</td>"
        f"<td style='text-align:right;color:{ev_c};font-weight:700'>{ev_sign}{ev2r:.2f}R</td>"
        f"</tr>"
    )


_BACKTEST_NOTE = (
    "<div class='pt-section'>"
    "<div class='pt-title'>回測統計參考（120日，2026H1，未分級）</div>"
    "<div class='pt-scroll' role='region' tabindex='0' aria-label='形態回測統計表'>"
    "<table class='pt'>"
    "<thead><tr>"
    "<th>形態</th><th style='text-align:right'>樣本</th>"
    "<th style='text-align:right'>D+3勝率</th><th style='text-align:right'>D+5勝率</th>"
    "<th style='text-align:right'>D+10勝率</th><th style='text-align:right'>D+10均報</th>"
    "<th style='text-align:right' title='假設每筆獲利 2R 或虧損 1R'>固定盈虧假設試算</th>"
    "</tr></thead>"
    "<tbody>"
    + _backtest_row("雙底",           5248, 41, 40, 43, -1.1)
    + _backtest_row("三角突破",        3146, 43, 45, 48, +2.9)
    + _backtest_row("多頭拐點",          582, 27, 25, 21, -5.5)
    + _backtest_row("雙頂（做空）",     905, 51, 58, 60, +4.3)
    + _backtest_row("▽三角跌破（做空）",  951, 47, 49, 55, +3.1)
    + "</tbody></table>"
    "</div>"
    "<p style='color:var(--ui-muted);font-size:.7rem;margin-top:8px'>"
    "※ 固定盈虧假設試算 = 3×D+10勝率 − 1。假設每筆獲利 2R 或虧損 1R，實際損益可能不同。"
    "<br>※ 2026H1 VCP 樣本數不足，暫無統計。</p>"
    "</div>"
)

_CSS = SHARED_CSS + """
.pattern-badge{display:inline-block;padding:1px 6px;border:1px solid var(--ui-border-strong);border-radius:4px;color:var(--ui-muted);font-size:.7rem;white-space:nowrap}
.pattern-score{background:var(--ui-surface-2);font-weight:750;color:var(--ui-text)}
.pattern-score.up{color:var(--ui-up)}.pattern-score.down{color:var(--ui-down)}
.s-search:focus-visible,.tab-btn:focus-visible,.exch-btn:focus-visible{outline:2px solid var(--ui-muted);outline-offset:2px}
*{box-sizing:border-box;margin:0;padding:0}
main a{color:var(--ui-text);text-underline-offset:3px}
.filter-bar{display:flex;align-items:center;gap:8px;flex-wrap:wrap;margin:0}
.exch-btn{background:transparent;color:var(--ui-muted);border:1px solid var(--ui-border);border-radius:6px;padding:4px 12px;cursor:pointer;font-size:.72rem;transition:all .15s}
.exch-btn.active{background:var(--ui-surface-2);color:var(--ui-text);border-color:var(--ui-border-strong)}
.s-search{flex:1;min-width:160px;max-width:260px;background:var(--ui-surface);color:var(--ui-text);border:1px solid var(--ui-border);border-radius:6px;padding:4px 10px;font-size:.78rem;outline:none}
.tab-bar{display:flex;gap:2px;margin:14px 0 0;border-bottom:1px solid var(--ui-border)}
.tab-btn{font-size:.8rem;padding:9px 16px;border:none;border-bottom:2px solid transparent;margin-bottom:-1px;background:none;color:var(--ui-muted);cursor:pointer;font-weight:600;letter-spacing:.02em;transition:all .15s;border-radius:4px 4px 0 0}
.tab-btn:hover{color:var(--ui-muted);background:var(--ui-surface)}
.tab-btn.active{color:var(--ui-text);border-bottom-color:var(--ui-muted);background:var(--ui-surface)}
.tab-panel{display:none;padding-top:16px}
.tab-panel.active{display:block}
tbody tr:hover{background:var(--ui-surface)}
tbody td{padding:5px 10px;border-bottom:1px solid var(--ui-border);vertical-align:middle;white-space:nowrap}
.pt-section{background:var(--ui-surface);border:1px solid var(--ui-border);border-radius:var(--ui-radius);padding:14px 16px;margin-bottom:16px}
.pt-title{font-size:1.125rem;font-weight:800;color:var(--ui-text);margin-bottom:10px}
.pt{width:100%;border-collapse:collapse;font-size:.875rem}
.pt th{text-align:left;padding:5px 10px;font-size:.65rem;color:var(--ui-muted);text-transform:uppercase;border-bottom:1px solid var(--ui-border)}
.pt td{padding:7px 10px;border-bottom:1px solid var(--ui-bg)}
.pt tr:last-child td{border-bottom:none}
.pt tr:hover td{background:var(--ui-surface-2)}
.pattern-card .pattern-detail summary{cursor:pointer;color:var(--ui-muted);font-size:.7rem}.pattern-card .pattern-detail[open] summary{color:var(--ui-muted)}
.pattern-overview{display:grid;grid-template-columns:minmax(0,1fr);gap:10px}.pattern-group{background:var(--ui-surface);border:1px solid var(--ui-border);border-radius:6px;padding:12px 14px}.pattern-group>summary{cursor:pointer;list-style:none;color:var(--ui-text);font-size:.78rem;font-weight:700;letter-spacing:.04em}.pattern-group>summary::-webkit-details-marker{display:none}.pattern-group>summary::before{content:'＋';display:inline-block;width:18px;color:var(--ui-muted)}.pattern-group[open]>summary{margin-bottom:12px}.pattern-group[open]>summary::before{content:'−'}.pattern-group .ui-card-grid{margin-top:0}
.pt-scroll{max-width:100%;overflow-x:auto}
.pt-scroll:focus-visible{outline:2px solid var(--ui-muted);outline-offset:2px}
@media(max-width:600px){
  .tab-bar{display:grid;grid-template-columns:repeat(6,minmax(0,1fr));gap:4px}
  .tab-btn,.exch-btn{min-height:44px;font-size:.875rem}
  .tab-btn{grid-column:span 2;padding:4px;margin:0}
  .tab-btn:nth-child(n+4){grid-column:span 3}
  .tab-btn.active{border-bottom-color:var(--ui-text);background:var(--ui-surface-2)}
}
@media(max-width:540px){
  .pt-scroll th:first-child,.pt-scroll td:first-child{position:sticky;left:0;z-index:1;background:var(--ui-bg)}
  .pt-section .pt-scroll th:first-child,.pt-section .pt-scroll td:first-child{background:var(--ui-surface)}
}
"""

_TAB_JS = """
<script>
// keepHash：開頁初始化時不改網址——改成 #tab-xxx 的話瀏覽器載完會捲到那個分頁，一進來就往下跳（2026-11-30）
function switchTab(id, keepHash=false){
  document.querySelectorAll('.tab-btn').forEach(b=>b.classList.remove('active'));
  document.querySelectorAll('.tab-panel').forEach(p=>p.classList.remove('active'));
  document.querySelector('.tab-btn[data-tab="'+id+'"]').classList.add('active');
  document.getElementById(id).classList.add('active');
  if(!keepHash)history.replaceState(null,'','#'+id);
}
const _tabs=['tab-overview','tab-screener','tab-patterns','tab-meta','tab-avoid'];
const _h=location.hash.slice(1);
switchTab(_tabs.includes(_h)?_h:'tab-screener',true);
let _exch='';
function toggleMeta(btn){
  const panel=document.getElementById(btn.getAttribute('aria-controls'));
  panel.hidden=!panel.hidden;
  btn.setAttribute('aria-expanded',String(!panel.hidden));
}
function applyFilters(btn){
  if(btn&&btn.dataset.exch!==undefined){
    document.querySelectorAll('.exch-btn').forEach(b=>b.classList.remove('active'));
    btn.classList.add('active');
    _exch=btn.dataset.exch;
  }
  document.querySelectorAll('[data-exchange]').forEach(row=>{
    row.style.display=(!_exch||row.dataset.exchange===_exch)?'':'none';
  });
  document.querySelectorAll('.meta-toggle').forEach(toggle=>{
    const panel=document.getElementById(toggle.getAttribute('aria-controls'));
    const n=Array.from(panel.querySelectorAll('tbody tr')).filter(row=>row.style.display!=='none').length;
    toggle.querySelector('span').textContent=n;
    toggle.hidden=!n;
    if(!n && !panel.hidden) toggleMeta(toggle);
  });
}
</script>
"""


def generate(trade_date: date, results: list[dict], output_path: str, data_mode: str = "close") -> None:
    date_str = trade_date.strftime("%Y-%m-%d")

    # Classify
    bullish = [r for r in results if any(p in _BULLISH for p in r["patterns"])]
    bearish = [r for r in results if any(p in _BEARISH for p in r["patterns"])
               and not any(p in _BULLISH for p in r["patterns"])]
    neutral = [r for r in results if r["patterns"] == ["箱型整理"]]

    # Screener: bullish only, composite_score >= 55 or score >= 2, top 50 by composite
    screener = sorted(
        [r for r in bullish if (r.get("composite_score", 50) >= 55 or r["score"] >= 2)],
        key=lambda x: (x.get("composite_score") or 0, x["score"]),
        reverse=True,
    )[:50]

    # Pattern groups
    s60d   = [r for r in bullish if "多頭拐點"  in r["patterns"] and r["score"] >= 2]
    s_dbl  = [r for r in bullish if "雙底"      in r["patterns"] and r["score"] >= 2]
    s_tri  = [r for r in bullish if any(p in r["patterns"] for p in ("收斂三角", "上升三角", "下降楔型")) and r["score"] >= 2]
    s_vcp  = [r for r in bullish if "VCP突破"   in r["patterns"] and r["score"] >= 2]
    s_avoid = [r for r in bearish if r["score"] <= -2]
    s_box  = sorted(neutral, key=lambda x: abs(x["score"]), reverse=True)
    has_gaps = any("gap_direction" in r and "gap_pct" in r for r in results)
    gap_count = sum(1 for r in results if _gap_badge(r)) if has_gaps else "—"
    gap_note = "全市場" if has_gaps else "接入資料後顯示"
    summary = (
        "<div class='ui-page-summary' aria-label='形態掃描摘要'>"
        f"<div class='ui-summary-item'><span class='ui-summary-label'>訊號總量</span><span class='ui-summary-value'>{len(results)}</span><span class='ui-summary-note'>全市場掃描結果</span></div>"
        f"<div class='ui-summary-item'><span class='ui-summary-label'>偏多／偏空</span><span class='ui-summary-value'>{len(bullish)} / {len(bearish)}</span><span class='ui-summary-note'>全市場方向分類</span></div>"
        f"<div class='ui-summary-item'><span class='ui-summary-label'>跳空事件</span><span class='ui-summary-value'>{gap_count}</span><span class='ui-summary-note'>{gap_note}</span></div>"
        "</div>"
    )

    # Tab panels
    tab1 = _section("做多候選", screener,
                     f"命中任一看多形態，綜合分 ≥ 55 或形態分 ≥ 2，依綜合分、形態分取前 50 檔 · {date_str}")

    tab2 = "\n".join([
        _section("VCP 量縮底部突破",  s_vcp),
        _section("三角整理向上突破",  s_tri),
        _section("雙底",              s_dbl),
        _section("多頭排列拐點",     s60d),
    ])

    tab3 = _meta_hits_section(results, "meta", trade_date)

    tab4 = "\n".join([
        _section("避開清單", s_avoid, "僅命中看空、未命中看多 · 形態分 ≤ -2"),
        "<div style='height:16px'></div>",
        _section("盤整觀察（箱型整理）", s_box, "尚未突破，等待方向"),
        "<div style='height:16px'></div>",
        _BACKTEST_NOTE,
    ])
    meta_overview = _meta_hits_section(results, "overview", trade_date) or "<div class='ui-empty'>目前沒有族群型態命中資料</div>"
    overview = (
        "<div class='pattern-overview' aria-label='型態研究總覽'>"
        f"<details class='pattern-group' open><summary>值得研究 · 即日證據優先</summary>{tab1}</details>"
        f"<details class='pattern-group' open><summary>型態分區 · 結構型態與事件 badge</summary>{tab2}</details>"
        f"<details class='pattern-group'><summary>META 熱區 · 族群命中分布</summary>{meta_overview}</details>"
        f"<details class='pattern-group'><summary>避開／觀察 · 方向相反或尚未突破</summary>{tab4}</details>"
        "</div>"
    )

    html = f"""<!DOCTYPE html>
<html lang="zh-Hant">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<!-- 禁止瀏覽器快取：同 index.html，每天重產、檔名固定，避免普通 F5 看到舊資料。 -->
<meta http-equiv="Cache-Control" content="no-cache, no-store, must-revalidate">
<meta http-equiv="Pragma" content="no-cache">
<meta http-equiv="Expires" content="0">
<title>形態掃描 {date_str}</title>
<style>{_CSS}</style>
</head>
<body>
{render_topbar("形態掃描", "patterns.html", trade_date, data_mode)}
<main id="main-content" class="ui-main">
<div class="filter-bar">
  <button class="exch-btn active" data-exch="" onclick="applyFilters(this)">全部</button>
  <button class="exch-btn" data-exch="TWSE" onclick="applyFilters(this)">上市</button>
  <button class="exch-btn" data-exch="TPEx" onclick="applyFilters(this)">上櫃</button>
</div>
{summary}
<div class="tab-bar ui-sticky-tabs">
  <button class="tab-btn" data-tab="tab-overview" onclick="switchTab('tab-overview')">研究總覽</button>
  <button class="tab-btn" data-tab="tab-screener" onclick="switchTab('tab-screener')">做多候選</button>
  <button class="tab-btn" data-tab="tab-patterns" onclick="switchTab('tab-patterns')">形態分區</button>
  <button class="tab-btn" data-tab="tab-meta"     onclick="switchTab('tab-meta')">META 熱區</button>
  <button class="tab-btn" data-tab="tab-avoid"    onclick="switchTab('tab-avoid')">避開 / 觀察</button>
</div>

<div class="tab-panel" id="tab-overview">
  {overview}
</div>

<div class="tab-panel" id="tab-screener">
  {tab1}
</div>
<div class="tab-panel" id="tab-patterns">
  {tab2}
</div>
<div class="tab-panel" id="tab-meta">
  {tab3}
</div>
<div class="tab-panel" id="tab-avoid">
  {tab4}
</div>
</main>

{_TAB_JS}
</body>
</html>"""

    Path(output_path).parent.mkdir(parents=True, exist_ok=True)
    Path(output_path).write_text(html, encoding="utf-8")
