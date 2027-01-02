"""
產生 docs/patterns.html — 量價形態掃描頁
"""
from collections import defaultdict
from datetime import date
from pathlib import Path
from urllib.parse import quote as _q

from export.kell_panel import panel as kell_panel, ready_panel
from export.formatting import format_price
from export.pattern_wall import WALL_CSS, WALL_JS, card, controls, number
from export.ui_theme import SHARED_CSS, render_topbar
from screener.patterns import PAUSED_PATTERNS

_BULLISH = {"雙底", "頭肩底", "收斂三角", "上升三角", "下降楔型", "多頭拐點", "VCP突破"}
_BEARISH = {"雙頂", "三角跌破"}
_NEUTRAL = {"箱型整理"}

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


def _pattern_badges(patterns: list[str]) -> str:
    return " ".join(f"<span class='pattern-badge'>{pattern}</span>" for pattern in patterns)


def _stock_row(r: dict) -> str:
    return card(r, _gap_badge(r))


def _section(title: str, rows: list[dict], subtitle: str = "", pattern: str = "") -> str:
    sub = f"<p style='color:var(--ui-muted);font-size:.75rem;margin:2px 0 10px'>{subtitle}</p>" if subtitle else ""
    def order(row):
        value = number(row.get("change_pct"))
        return (value is None, -(value or 0))
    rows = sorted(rows, key=order)
    empty = ("<strong>暫停偵測</strong>規則還要調整，這裡空白不代表沒有這種形態" if pattern in PAUSED_PATTERNS else
             "<strong>目前沒有符合的標的</strong>資料不足或未命中訊號")
    body = "".join(_stock_row(r) for r in rows) if rows else f"<div class='ui-empty'>{empty}</div>"
    return (
        f"<section style='margin-bottom:32px'>"
        f"<h2 style='font-size:1.125rem;font-weight:800;margin:0 0 6px'>{title}</h2>"
        f"{sub}"
        f"<div class='wall-grid'>{body}</div></section>"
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
            chg = number(r.get("change_pct"))
            change_text = f"{chg:+.2f}%" if chg is not None else "—"
            chg_color = "var(--ui-up)" if chg and chg > 0 else "var(--ui-down)" if chg else "var(--ui-muted)"
            price = r.get("close_price")
            price_str = format_price(price)
            rows.append(
                f"<tr data-exchange='{r.get('exchange', '')}' style='border-bottom:1px solid var(--ui-border)'>"
                f"<td style='color:var(--ui-text);font-weight:700;padding:4px 8px 4px 0;white-space:nowrap'>{r['stock_id']}</td>"
                f"<td style='color:var(--ui-muted);font-size:.78rem;padding:4px 8px;white-space:nowrap'>{r['stock_name']}</td>"
                f"<td style='color:var(--ui-text);font-size:.78rem;font-weight:600;text-align:right;padding:4px 8px;white-space:nowrap'>{price_str}</td>"
                f"<td style='color:{chg_color};font-size:.78rem;text-align:right;padding:4px 8px;white-space:nowrap'>{change_text}</td>"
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
    def _wc(w: int) -> str:
        c = "var(--ui-up)" if w >= 50 else ("var(--ui-muted)" if w >= 40 else "var(--ui-down)")
        return f"<td style='text-align:right;color:{c}'>{w}%</td>"
    ret_c = "var(--ui-up)" if ret10 > 0 else "var(--ui-down)"
    sign = "+" if ret10 > 0 else ""
    return (
        f"<tr><td>{name}</td>"
        f"<td style='text-align:right;color:var(--ui-muted)'>{n:,}</td>"
        f"{_wc(w3)}{_wc(w5)}{_wc(w10)}"
        f"<td style='text-align:right;color:{ret_c}'>{sign}{ret10:.1f}%</td>"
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
    "<br>※ 2026H1 VCP 樣本數不足，暫無統計。</p>"
    "</div>"
)

_CSS = SHARED_CSS + WALL_CSS + """
.pattern-badge{display:inline-block;padding:1px 6px;border:1px solid var(--ui-border-strong);border-radius:4px;color:var(--ui-muted);font-size:.7rem;white-space:nowrap}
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
.pattern-overview{display:grid;grid-template-columns:minmax(0,1fr);gap:10px}.pattern-group{background:var(--ui-surface);border:1px solid var(--ui-border);border-radius:6px;padding:12px 14px}.pattern-group>summary{cursor:pointer;list-style:none;color:var(--ui-text);font-size:.78rem;font-weight:700;letter-spacing:.04em}.pattern-group>summary::-webkit-details-marker{display:none}.pattern-group>summary::before{content:'＋';display:inline-block;width:18px;color:var(--ui-muted)}.pattern-group[open]>summary{margin-bottom:12px}.pattern-group[open]>summary::before{content:'−'}
details.pattern-group{scroll-margin-top:120px}
.pt-scroll{max-width:100%;overflow-x:auto}
.pt-scroll:focus-visible{outline:2px solid var(--ui-muted);outline-offset:2px}
@media(max-width:600px){
  .tab-bar{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:4px}
  .tab-btn,.exch-btn{min-height:44px;font-size:.875rem}
  .tab-btn{padding:4px;margin:0}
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
const sorts={wall:'change',kell:'volume'};
const sortBar=document.querySelector('[data-control=sort]');
const sortKey=()=>document.querySelector('#tab-kell.active')?'kell':'wall';
sortBar.addEventListener('click',e=>{
  if(e.target.matches('button'))sorts[sortKey()]=e.target.value;
});
function sortPanel(){
  if(document.querySelector('#tab-ready.active')){sortBar.hidden=true;return;}   // 進場階段的順序由產生器排好
  const near=sortKey()==='kell' && document.querySelector('#kell-layers:not([hidden]) [aria-pressed=true]')?.value==='settling';
  sortBar.hidden=near;
  if(near){
    const grid=document.querySelector('#tab-kell .wall-grid');
    grid.append(...Array.from(grid.children).sort((a,b)=>Number(a.dataset.distancePct)-Number(b.dataset.distancePct)));
  }else{
    sortBar.querySelector('button[value="'+sorts[sortKey()]+'"]').click();
  }
}
const modeBar=document.querySelector('[data-control=mode]');
let previousMode=null;
function selectTabMode(id){
  const kell=['tab-ready','tab-kell'].includes(id);
  modeBar.hidden=kell;
  if(kell){
    if(previousMode)return;
    previousMode=modeBar.querySelector('[aria-pressed=true]');
    modeBar.querySelector('[value=kell]').click();
  }else if(previousMode){
    previousMode.click();
    previousMode=null;
  }
}
// Kell 看最近幾天的關鍵價，預設 3 個月；舊形態的轉折點較早，預設 6 個月。兩邊各記各的選擇
const tabMonths={kell:'3',other:'6'};
let monthsFor='other';
function selectTabMonths(id){
  const bar=document.querySelector('[data-control=months]');
  tabMonths[monthsFor]=bar.querySelector('[aria-pressed=true]').value;
  monthsFor=id==='tab-overview'?'other':'kell';
  bar.querySelector('[value="'+tabMonths[monthsFor]+'"]').click();
}
function switchTab(id, keepHash=false){
  selectTabMode(id);
  selectTabMonths(id);
  document.querySelectorAll('.tab-btn').forEach(b=>b.classList.remove('active'));
  document.querySelectorAll('.tab-panel').forEach(p=>p.classList.remove('active'));
  document.querySelector('.tab-btn[data-tab="'+id+'"]').classList.add('active');
  document.getElementById(id).classList.add('active');
  sortPanel();
  if(!keepHash)history.replaceState(null,'','#'+id);
}
const _tabs=Array.from(document.querySelectorAll('.tab-btn'),b=>b.dataset.tab);
const _h=location.hash.slice(1);
// 舊分頁現在是「其他形態」裡的一段，舊網址照樣開得到
const _part=Array.from(document.querySelectorAll('details.pattern-group[id]')).find(d=>d.id===_h);
switchTab(_tabs.includes(_h)?_h:_part?'tab-overview':'tab-ready',true);
if(_part){_part.open=true;_part.scrollIntoView();}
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
  const selected=document.querySelector('#kell-rules [aria-pressed=true]');
  const rule=selected?.value;
  const layers=document.getElementById('kell-layers');
  const group=rule==='0'?layers.querySelector('[aria-pressed=true]').value:rule;
  if(layers){
    layers.hidden=rule!=='0';
    const descriptions={
      quiet:'觸發後至少隔一天，今天出現縮量內縮 K 棒，收盤守住 20 日 EMA。',
      settling:'10 週線上且未延伸，守住 20 日 EMA，距 10 日 EMA 在 ±5% 內，量縮且波幅不高於近 20 日均值。依距 10 週 EMA 由近到遠排列。',
      all:'近 40 個交易日曾爆量或跳空，含今天剛觸發的股票。',
    };
    document.getElementById('kell-description').textContent=descriptions[group] ?? selected.dataset.description;
  }
  const weekly=document.querySelector('#kell-week')?.getAttribute('aria-pressed')==='true';
  const ready=document.querySelector('#kell-ready [aria-pressed=true]')?.value||'', readyCount={};
  let count=0;
  document.querySelectorAll('[data-exchange]').forEach(row=>{
    let show=!_exch||row.dataset.exchange===_exch;
    if(row.hasAttribute('data-groups')){
      show=show&&row.dataset.groups.split(' ').includes(group)&&(!weekly||row.dataset.week==='1');
      if(show)count++;
    }
    if(row.dataset.ready!==undefined){
      const tags=row.dataset.ready.split(' ');
      if(show) for(const tag of ['',...tags]) readyCount[tag]=(readyCount[tag]||0)+1;
      show=show&&(!ready||tags.includes(ready));
    }
    row.style.display=show?'':'none';
  });
  document.querySelectorAll('#kell-ready button').forEach(b=>{b.querySelector('small').textContent=readyCount[b.value]||0;});
  const counter=document.getElementById('kell-count');
  if(counter)counter.textContent=count?count+' 檔':group==='quiet'?'今天沒有':'沒有符合的股票';
  document.querySelectorAll('.meta-toggle').forEach(toggle=>{
    const panel=document.getElementById(toggle.getAttribute('aria-controls'));
    const n=Array.from(panel.querySelectorAll('tbody tr')).filter(row=>row.style.display!=='none').length;
    toggle.querySelector('span').textContent=n;
    toggle.hidden=!n;
    if(!n && !panel.hidden) toggleMeta(toggle);
  });
}
document.getElementById('kell-filters')?.addEventListener('click',e=>{
  const b=e.target.closest('button');
  if(!b)return;
  if(b.id==='kell-week')b.setAttribute('aria-pressed',String(b.getAttribute('aria-pressed')!=='true'));
  else b.parentElement.querySelectorAll('button').forEach(x=>x.setAttribute('aria-pressed',String(x===b)));
  applyFilters();
  sortPanel();
});
document.getElementById('kell-ready')?.addEventListener('click',e=>{
  const b=e.target.closest('button');
  if(!b)return;
  document.querySelectorAll('#kell-ready button').forEach(x=>x.setAttribute('aria-pressed',String(x===b)));
  applyFilters();
});
applyFilters();
</script>
"""


def generate(trade_date: date, results: list[dict], output_path: str, data_mode: str = "close", *, wall=None) -> None:
    date_str = trade_date.strftime("%Y-%m-%d")

    if wall is not None:
        results = [dict(r, **wall["stocks"].get(r["stock_id"], {}))
                   for r in results if r["stock_id"] in wall["ids"]]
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
    gap_note = "網站股票池" if has_gaps else "接入資料後顯示"
    summary = (
        "<div class='ui-page-summary' aria-label='形態掃描摘要'>"
        f"<div class='ui-summary-item'><span class='ui-summary-label'>訊號總量</span><span class='ui-summary-value'>{len(results)}</span><span class='ui-summary-note'>網站股票池掃描結果</span></div>"
        f"<div class='ui-summary-item'><span class='ui-summary-label'>偏多／偏空</span><span class='ui-summary-value'>{len(bullish)} / {len(bearish)}</span><span class='ui-summary-note'>網站股票池方向分類</span></div>"
        f"<div class='ui-summary-item'><span class='ui-summary-label'>跳空事件</span><span class='ui-summary-value'>{gap_count}</span><span class='ui-summary-note'>{gap_note}</span></div>"
        "</div>"
    )

    # Tab panels
    tab1 = _section("做多候選", screener,
                     f"多方 · 最多 50 檔 · {date_str}")

    tab2 = "\n".join([
        _section("VCP 量縮底部突破",  s_vcp, pattern="VCP突破"),
        _section("三角整理向上突破",  s_tri),
        _section("雙底",              s_dbl),
        _section("頭肩底", [r for r in bullish if "頭肩底" in r["patterns"] and r["score"] >= 2]),
        _section("多頭排列拐點",     s60d, pattern="多頭拐點"),
    ])

    tab4 = "\n".join([
        _section("避開清單", s_avoid, "空方 · 僅命中看空形態"),
        "<div style='height:16px'></div>",
        _section("盤整觀察（箱型整理）", s_box, "尚未突破，等待方向"),
        "<div style='height:16px'></div>",
        _BACKTEST_NOTE,
    ])
    meta_overview = _meta_hits_section(results, "overview", trade_date) or "<div class='ui-empty'>目前沒有族群型態命中資料</div>"
    overview = (
        "<div class='pattern-overview' aria-label='型態研究總覽'>"
        f"<details class='pattern-group' id='tab-screener' open><summary>值得研究 · 即日證據優先</summary>{tab1}</details>"
        f"<details class='pattern-group' id='tab-patterns' open><summary>形態分區 · 結構與事件</summary>{tab2}</details>"
        f"<details class='pattern-group' id='tab-meta'><summary>META 熱區 · 族群命中分布</summary>{meta_overview}</details>"
        f"<details class='pattern-group' id='tab-avoid'><summary>避開／觀察 · 方向相反或尚未突破</summary>{tab4}</details>"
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
<main id="main-content" class="ui-main" data-wall-day="{date_str}" data-intraday="{int(data_mode=='intraday')}">
<p class="wall-info">逆風大與 Kell 兩套規則回測<b>「沒有證據」</b> · Kell 篩選條件<b>「還沒回測」</b> · 階段與門檻為本專案定義</p>
<div class="wall-head"><div class="filter-bar">
  <button class="exch-btn active" data-exch="" onclick="applyFilters(this)">全部</button>
  <button class="exch-btn" data-exch="TWSE" onclick="applyFilters(this)">上市</button>
  <button class="exch-btn" data-exch="TPEx" onclick="applyFilters(this)">上櫃</button>
</div></div>
{controls()}
<div class="tab-bar ui-sticky-tabs">
  <button class="tab-btn" data-tab="tab-ready" onclick="switchTab('tab-ready')">Kell 進場階段</button>
  <button class="tab-btn" data-tab="tab-kell" onclick="switchTab('tab-kell')">Kell 觀察名單</button>
  <button class="tab-btn" data-tab="tab-overview" onclick="switchTab('tab-overview')">其他形態</button>
</div>

<div class="tab-panel" id="tab-ready">
  {ready_panel((wall or {}).get("kell"))}
</div>
<div class="tab-panel" id="tab-kell">
  {kell_panel((wall or {}).get("kell"))}
</div>
<div class="tab-panel" id="tab-overview">
  <p class="wall-info">這些不是 Kell 的形態，保留給你對照。舊規則回測「沒有證據」。</p>
  <div class="wall-head">{summary}</div>
  {overview}
</div>
<p class="wall-info">網站股票池 · 行情落後 {(wall or {}).get('lagging','—')} 檔，未列入掃描結果</p>
</main>
<script>{WALL_JS}</script>

{_TAB_JS}
</body>
</html>"""

    Path(output_path).parent.mkdir(parents=True, exist_ok=True)
    Path(output_path).write_text(html, encoding="utf-8")
