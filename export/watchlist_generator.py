"""Generate the user-owned static watchlist workspace."""

from datetime import date
from html import escape
import json
from pathlib import Path
from typing import Any, Iterable, Optional

import pandas as pd

from export.kell_holdings_view import HOLDINGS_CSS, HOLDINGS_HTML, HOLDINGS_PAGE_JS
from export.kell_plan_view import KELL_PLAN_JS
from export.stock_chart_js import STOCK_CHART_CSS, STOCK_CHART_JS
from export.stock_chips_view import CHIPS_RENDER_JS, STOCK_CARD_CSS, STOCK_CARD_JS
from export.ui_theme import SHARED_CSS, render_topbar
from processors.branch_exit import BACKTEST


WATCHLIST_KEY = "tw-sector-watchlist-v1"


_BRANCH_JS = """
function exitTriggers(branch) {
  if (!branch || branch.error) return [];
  const out = [];
  for (const kind of ['bottom','pushers']) {
    const brokers = (branch[kind] || []).filter(r=>r.status==='離場' && r.broker).map(r=>r.broker);
    if (brokers.length) out.push({kind, brokers});
  }
  return out;
}
async function loadBranch(el) {
  const id = el.dataset.branchId;
  if (location.protocol==='file:' || !/^[0-9A-Za-z]+$/.test(id)) return;
  try {
    const response = await fetch('stocks/'+id+'.json');
    if (!response.ok) return;
    const {branch} = await response.json();
    const bt = branch?.backtest || watchBacktest;
    el.innerHTML = exitTriggers(branch).map(({kind,brokers})=>{
      const bottom = kind==='bottom';
      const rows = bottom ? bt.rows.slice(0,2) : [bt.rows[2]];
      const evidence = rows.map((r,i)=>{
        const label = bottom && !i ? '有離場比沒離場' : '離場比續抱';
        return label+' '+Number(r.diff).toFixed(2)+'%（t '+Number(r.t).toFixed(2)+'）';
      });
      return `<details><summary>${bottom?'底部':'推升'}離場 ${brokers.length} 家（${esc(rows[0].grade)}）</summary>
        <div>${esc(brokers.join('、'))}</div><div>回測 ${Number(bt.days)} 日 · ${evidence.join('，')}</div>
        <a href="chips.html#stock=${id}">查看 ${id} 完整籌碼</a></details>`;
    }).join('');
  } catch (_) { /* 沒有可用的個股 JSON，保留原本的自選卡。 */ }
}
function observeBranches(wrap) {
  if (branchObserver) branchObserver.disconnect();
  const nodes = wrap.querySelectorAll('[data-branch-id]');
  if (!('IntersectionObserver' in window)) return nodes.forEach(loadBranch);
  branchObserver = new IntersectionObserver(entries=>{
    for (const entry of entries) if (entry.isIntersecting) {
      branchObserver.unobserve(entry.target);
      loadBranch(entry.target);
    }
  });
  nodes.forEach(el=>branchObserver.observe(el));
}
"""


def _clean(value: Any) -> Optional[str]:
    if value is None or pd.isna(value):
        return None
    return str(value)


def build_watchlist_rows(
    universe_df: pd.DataFrame,
    prices_df: pd.DataFrame,
    selected_ids: Iterable[str] = (),
    rolling_returns: Optional[dict] = None,
    chips_df: Optional[pd.DataFrame] = None,
    oliver_analysis: Optional[dict] = None,
    trade_date: Optional[date] = None,
) -> list[dict[str, Any]]:
    """Build only the user-selected rows; keep missing selections visible."""
    selected = [str(stock_id) for stock_id in selected_ids]
    universe = universe_df.copy() if universe_df is not None else pd.DataFrame()
    if not universe.empty:
        universe["stock_id"] = universe["stock_id"].astype(str)
    info = universe.drop_duplicates("stock_id").set_index("stock_id").to_dict("index") if not universe.empty else {}

    prices = prices_df.copy() if prices_df is not None else pd.DataFrame()
    if not prices.empty:
        prices["stock_id"] = prices["stock_id"].astype(str)
        if "date" in prices.columns:
            prices = prices.sort_values("date").drop_duplicates("stock_id", keep="last")
    price_map = prices.set_index("stock_id").to_dict("index") if not prices.empty else {}

    chips = chips_df.copy() if chips_df is not None else pd.DataFrame()
    if not chips.empty:
        chips["stock_id"] = chips["stock_id"].astype(str)
    chips_map = chips.set_index("stock_id").to_dict("index") if not chips.empty else {}
    rolling = rolling_returns or {}
    analyses = oliver_analysis or {}

    rows = []
    for stock_id in selected:
        stock = info.get(stock_id, {})
        price = price_map.get(stock_id, {})
        quote_day = _clean(price.get("date"))
        if pd.isna(price.get("close")) or (trade_date and quote_day and quote_day[:10] != trade_date.isoformat()):
            price = {}
        chip = chips_map.get(stock_id, {})
        status = "unknown-stock" if not stock else ("ok" if price else "no-data")
        row = {
            "stock_id": stock_id,
            "stock_name": _clean(stock.get("stock_name")) or "未知股票",
            "meta_sector": _clean(stock.get("meta_sector")) or "",
            "close": price.get("close"),
            "change_pct": price.get("change_pct"),
            "date": _clean(price.get("date")),
            "last_price_date": (rolling.get(stock_id) or {}).get("last_price_date"),
            "data_status": status,
            "foreign_net": chip.get("foreign_net"),
            "trust_net": chip.get("trust_net"),
            "dealer_net": chip.get("dealer_net"),
            "oliver": analyses.get(stock_id) or {
                "weekly_structure": {"state": "unknown", "summary": "週線資料不足", "close_vs_10w_ema_pct": None},
                "daily_cycle": {"state": "unknown", "summary": "日線資料不足"},
                "extension_state": "normal",
                "reversal_state": "none",
                "pivotal_point": {"status": "none", "trigger": None, "invalidation": None, "risk_pct": None},
                "risk_state": "unknown",
                "action_state": "unknown",
                "evidence": [],
                "uncertainty": ["尚未取得足夠 OHLCV 資料"],
                "parameter_status": "unverified-project-parameters",
            },
        }
        for period in (5, 7, 10, 14):
            row[f"roll{period}"] = (rolling.get(stock_id) or {}).get(period)
        rows.append(row)
    return rows


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")


def _pct(value: Any) -> str:
    if value is None or pd.isna(value):
        return "—"
    return f"{float(value):+.2f}%"


def generate(
    trade_date: date,
    universe_df: pd.DataFrame,
    prices_df: pd.DataFrame,
    rolling_returns: Optional[dict] = None,
    chips_df: Optional[pd.DataFrame] = None,
    oliver_analysis: Optional[dict] = None,
    market_context: Optional[dict] = None,
    output_path: str = "docs/watchlist.html",
    data_mode: str = "close",
    emerging_rows: Optional[dict] = None,
) -> None:
    """Generate a static page; the browser supplies the user's local selection."""
    catalog = []
    if universe_df is not None and not universe_df.empty:
        for _, row in universe_df.drop_duplicates("stock_id").iterrows():
            catalog.append({
                "stock_id": str(row["stock_id"]),
                "stock_name": _clean(row.get("stock_name")) or "未知股票",
                "meta_sector": _clean(row.get("meta_sector")) or "",
            })
    market_rows = build_watchlist_rows(
        universe_df,
        prices_df,
        [row["stock_id"] for row in catalog],
        rolling_returns,
        chips_df,
        oliver_analysis,
        trade_date,
    )
    market_map = {row["stock_id"]: row for row in market_rows}
    for sid, row in (emerging_rows or {}).items():      # 興櫃（2026-12-18）：同代號以上市櫃為準
        market_map.setdefault(sid, row)
    catalog_js = _json(catalog)
    market_js = _json(market_map)
    market_context_js = _json(market_context or {
        "weekly_structure": {"state": "unknown", "summary": "TAIEX 週線資料不足", "close_vs_10w_ema_pct": None},
        "market_phase": "unknown",
        "market_action": "unknown",
        "as_of": None,
    })
    generated = trade_date.isoformat()

    html = f"""<!doctype html>
<html lang="zh-Hant"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>我的自選股 {escape(generated)}</title>
<style>{SHARED_CSS}{STOCK_CHART_CSS}{STOCK_CARD_CSS}{HOLDINGS_CSS}
.button{{display:inline-flex;align-items:center;min-height:40px;padding:0 12px;border:1px solid var(--ui-border);border-radius:5px;background:var(--ui-surface-2);color:var(--ui-ink);text-decoration:none;font-size:.78rem;cursor:pointer}}
main{{max-width:1400px;margin:0 auto;padding:24px}}.intro{{display:flex;align-items:end;justify-content:space-between;gap:16px;margin-bottom:18px;flex-wrap:wrap}}
.intro h2{{margin:5px 0;font-size:1.125rem;font-weight:800}}.intro p{{margin:0;color:var(--ui-muted);font-size:.78125rem}}.count{{color:var(--ui-muted);font:700 .75rem monospace}}
.market-context{{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:1px;margin-bottom:18px;border:1px solid var(--ui-border);border-radius:var(--ui-radius);overflow:hidden;background:var(--ui-border)}}.market-cell{{padding:12px 14px;background:var(--ui-surface)}}.market-cell label{{display:block;margin-bottom:5px;color:var(--ui-muted);font:.62rem monospace;letter-spacing:.08em}}.market-cell strong{{font-size:.9rem}}.market-detail{{display:block;margin-top:4px;color:var(--ui-muted);font-size:.7rem}}
/* 卡片有 K 棒（2026-12-17），桌機兩欄、窄螢幕一欄 */.grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(560px,100%),1fr));gap:12px}}.card .tv-chart{{height:400px}}.card .sc-mini{{margin:12px 0}}.card{{background:var(--ui-surface);border:1px solid var(--ui-border);border-radius:var(--ui-radius);padding:16px}}
.card-head{{display:flex;align-items:baseline;gap:8px}}.id{{color:var(--ui-muted);font:700 .75rem monospace}}.name{{font-size:1.05rem;font-weight:700;flex:1}}.meta{{margin:5px 0 14px;color:var(--ui-muted);font-size:.72rem}}
.price{{font:700 1.15rem monospace}}.pct{{margin-left:9px;font:700 .85rem monospace}}.positive{{color:var(--ui-up)}}.negative{{color:var(--ui-down)}}.muted{{color:var(--ui-muted)}}
.metrics{{display:grid;grid-template-columns:repeat(4,1fr);gap:7px;margin:15px 0}}.metric{{padding:8px;background:var(--ui-surface-2);border-radius:4px}}.metric label{{display:block;color:var(--ui-muted);font: .62rem monospace}}.metric strong{{display:block;margin-top:4px;font:700 .8rem monospace}}
.branch-exit{{font-size:.8125rem;line-height:1.55;overflow-wrap:anywhere}}
.branch-exit details{{border-top:1px solid var(--ui-border);color:var(--ui-muted)}}
.branch-exit summary,.branch-exit a{{padding:12px 0;min-height:44px;cursor:pointer;color:var(--ui-ink);font-weight:600}}
.branch-exit a{{display:inline-block;text-decoration:underline}}
.analysis{{border-top:1px solid var(--ui-border);padding-top:12px;color:var(--ui-muted);font-size:.75rem;line-height:1.6}}.analysis b{{color:var(--ui-ink)}}.analysis-row{{margin:3px 0}}.state{{display:inline-flex;margin-left:7px;padding:1px 6px;border:1px solid var(--ui-border);border-radius:3px;color:var(--ui-muted);font:700 .65rem monospace}}.evidence{{margin:8px 0 0;padding-left:18px}}.uncertainty{{margin-top:7px;color:var(--ui-muted)}}.note{{width:100%;margin-top:12px;min-height:56px;padding:8px;border:1px solid var(--ui-border);border-radius:4px;background:var(--ui-surface-2);color:var(--ui-ink);font: .78rem Arial}}
.card-actions{{display:flex;gap:8px;margin-top:10px}}.empty{{padding:48px 20px;text-align:center;border:1px dashed var(--ui-border);border-radius:var(--ui-radius);color:var(--ui-muted)}}
@media(max-width:600px){{main{{padding:14px}}.metrics{{grid-template-columns:repeat(2,1fr)}}.market-context{{grid-template-columns:1fr}}}}
</style></head><body>
{render_topbar("自選股", "watchlist.html", trade_date, data_mode)}
<main>{HOLDINGS_HTML}
<div class="intro"><div><h2>只看你挑選的股票</h2><p>週線看背景，日線看週期；資料不足時保留不確定性。</p></div><span class="count" id="count"></span></div>
<section id="market-context" class="market-context" aria-label="大盤週線 Market Context"></section>
<section id="watchlist" class="grid" aria-live="polite"></section></main>
<script>
{CHIPS_RENDER_JS}{STOCK_CARD_JS}{STOCK_CHART_JS}{KELL_PLAN_JS}
const WATCHLIST_KEY = {json.dumps(WATCHLIST_KEY)};
const STOCK_CATALOG = {catalog_js};
const MARKET_DATA = {market_js};
const MARKET_CONTEXT = {market_context_js};
function esc(s) {{ const d=document.createElement('div'); d.textContent=String(s ?? ''); return d.innerHTML; }}
function readList() {{ try {{ const v=JSON.parse(localStorage.getItem(WATCHLIST_KEY)||'[]'); return Array.isArray(v)?v.map(String):[]; }} catch (_) {{ return []; }} }}
function writeList(ids) {{ try {{ localStorage.setItem(WATCHLIST_KEY, JSON.stringify([...new Set(ids)])); }} catch (_) {{}} }}
function noteKey(id) {{ return WATCHLIST_KEY + ':note:' + id; }}
function readNote(id) {{ try {{ return localStorage.getItem(noteKey(id)) || ''; }} catch (_) {{ return ''; }} }}
function writeNote(id, value) {{ try {{ localStorage.setItem(noteKey(id), value); }} catch (_) {{}} }}
function pct(v) {{ return v === null || v === undefined || !Number.isFinite(Number(v)) ? '—' : (Number(v)>=0?'+':'') + Number(v).toFixed(2) + '%'; }}
function metric(label, value) {{ return `<div class="metric"><label>${{label}}</label><strong>${{esc(pct(value))}}</strong></div>`; }}
function attr(s) {{ return esc(s).replaceAll('"','&quot;').replaceAll("'",'&#39;'); }}
const STATE_LABELS={{bullish:'多頭趨勢',bearish:'空頭趨勢',correction:'修正',base:'築底／整理',extended:'延伸',transition:'轉換中',unknown:'未知',leading:'領先',correcting:'修正中',transitioning:'轉換中','leading-extended':'領先但延伸','normal-research':'正常研究','avoid-chasing':'避免追價',selective:'選擇性研究',defensive:'防禦／降風險','reversal-extension-confirmed':'反轉延伸已確認','reversal-extension-watch':'反轉延伸觀察','reversal-extension-failed':'反轉失效','exhaustion-extension':'耗竭延伸','exhaustion-reversal-warning':'耗竭反轉警訊','wedge-pop':'Wedge Pop','wedge-drop':'Wedge Drop','ema-crossback-bullish':'EMA Crossback 向上','ema-crossback-bearish':'EMA Crossback 向下警訊','base-n-break-bullish':'Base N’ Break 向上','base-n-break-bearish':'Base N’ Break 向下','no-clear-cycle':'無清楚週期',normal:'正常',risk:'風險',extreme:'極端',none:'無',watch:'觀察',confirmed:'確認',failed:'失效','defined-risk':'風險已定義','deterioration-warning':'惡化警訊',research:'研究','wait-for-confirmation':'等待確認','reduce-risk':'降低風險'}};
function stateLabel(value) {{ return STATE_LABELS[value] || value || '未知'; }}
function pivotText(pivot) {{ if (!pivot || pivot.status!=='defined') return '尚無明確 Pivotal Point'; return `觸發 ${{Number(pivot.trigger).toFixed(2)}}／失效 ${{Number(pivot.invalidation).toFixed(2)}}／距離 ${{pct(pivot.risk_pct)}}`; }}
function renderMarketContext() {{ const m=MARKET_CONTEXT||{{}}, weekly=m.weekly_structure||{{}}, distance=weekly.close_vs_10w_ema_pct; document.getElementById('market-context').innerHTML=`<div class="market-cell"><label>MARKET PHASE</label><strong>${{esc(stateLabel(m.market_phase))}}</strong><span class="market-detail">截至 ${{esc(m.as_of||'資料不足')}}</span></div><div class="market-cell"><label>TAIEX WEEKLY</label><strong>${{esc(stateLabel(weekly.state))}}</strong><span class="market-detail">${{esc(weekly.summary||'')}}${{distance==null?'':` · 距 10W EMA ${{pct(distance)}}`}}</span></div><div class="market-cell"><label>NEXT ACTION</label><strong>${{esc(stateLabel(m.market_action))}}</strong><span class="market-detail">大盤只限制研究強度，不產生買賣指令</span></div>`; }}
function analysisHtml(o) {{ const weekly=o.weekly_structure||{{}}, daily=o.daily_cycle||{{}}, evidence=Array.isArray(o.evidence)?o.evidence:[], uncertainty=Array.isArray(o.uncertainty)?o.uncertainty:[]; return `<div class="analysis-row"><b>Weekly</b><span class="state">${{esc(stateLabel(weekly.state))}}</span> ${{esc(weekly.summary||'')}}</div><div class="analysis-row"><b>Daily</b><span class="state">${{esc(stateLabel(daily.state))}}</span> ${{esc(daily.summary||'')}}</div><div class="analysis-row"><b>Extension / Reversal</b> ${{esc(stateLabel(o.extension_state))}} / ${{esc(stateLabel(o.reversal_state))}}</div><div class="analysis-row"><b>Pivotal Point</b> ${{esc(pivotText(o.pivotal_point))}}</div><div class="analysis-row"><b>Risk / Action</b><span class="state">${{esc(stateLabel(o.risk_state))}}</span> → ${{esc(stateLabel(o.action_state))}}</div>${{evidence.length?`<ul class="evidence">${{evidence.slice(0,3).map(item=>`<li>${{esc(item)}}</li>`).join('')}}</ul>`:''}}${{uncertainty.length?`<div class="uncertainty">不確定性：${{esc(uncertainty[0])}}</div>`:''}}`; }}
// 每張卡片的 K 棒與籌碼摘要共用一次 stocks/<代號>.json 讀取（2026-12-17 Cody：自選股也要有 K 棒、籌碼分析）
let cardCharts = [];
function destroyCardCharts() {{ cardCharts.forEach(({{chart, observer}}) => {{ if (observer) observer.disconnect(); chart.remove(); }}); cardCharts = []; }}
function mountCard(card) {{
  const data = fetchStockChipsPayload(card.dataset.stockId);
  renderStockKChart(card, {{payload: data, market: card.dataset.market || '', failText: 'K 線載入失敗，請重新整理頁面。',
    keep: (chart, observer) => cardCharts.push({{chart, observer}})}});
  const box = card.querySelector('[data-chips-mini]');
  data.then(p => {{ if (box && box.isConnected) box.outerHTML = p ? renderStockChipsMini(p) : '<div class="sc-mini-loading">這檔目前沒有籌碼資料</div>'; }});
}}
const watchBacktest = {_json(BACKTEST)};
let branchObserver;
{_BRANCH_JS}
function render() {{
  destroyCardCharts();
  const ids=readList(), wrap=document.getElementById('watchlist');
  document.getElementById('count').textContent=`${{ids.length}} 檔自選`;
  if (!ids.length) {{ wrap.innerHTML='<div class="empty">目前還沒有自選股。請從族群總覽的個股明細加入。</div>'; return; }}
  wrap.innerHTML=ids.map(id=>{{ const s=MARKET_DATA[id] || {{stock_id:id,stock_name:'未知股票',data_status:'unknown-stock'}}; const ch=s.change_pct; const cls=ch>0?'positive':(ch<0?'negative':'muted');
    const status=s.data_status==='ok'?'目前資料':(s.data_status==='no-data'?'目前無行情':'找不到此股票');
    const asof = s.last_price_date || s.date || (s.data_status==='ok' ? '{generated}' : null);
    const stamp = asof ? Number(asof.slice(5,7))+'/'+Number(asof.slice(8,10)) : '—';
    const last = s.data_status==='no-data' ? `最後行情日 ${{stamp}}` : `截至 ${{stamp}}`;
    return `<article class="card" data-stock-id="${{attr(s.stock_id)}}" data-market="${{attr(s.market||'')}}"><div class="card-head"><span class="id">${{esc(s.stock_id)}}</span><span class="name">${{esc(s.stock_name)}}</span><button class="button" type="button" data-remove-id="${{attr(s.stock_id)}}">移除</button></div><div class="meta">${{esc(s.meta_sector||'')}} · ${{esc(status)}} · ${{esc(s.date||'')}}</div><div><span class="price">${{fmtPrice(s.close)}}</span><span class="pct ${{cls}}">${{esc(pct(ch))}}</span></div><div class="meta">${{s.market==='emerging'?'成交均價':'原始價'}} · ${{last}}</div><div class="metrics">${{metric('近5日',s.roll5)}}${{metric('近7日',s.roll7)}}${{metric('近10日',s.roll10)}}${{metric('近14日',s.roll14)}}</div>${{stockKChartHTML(s.stock_name, {{ids: false}})}}<div data-chips-mini class="sc-mini-loading">籌碼載入中…</div><div class="branch-exit" data-branch-id="${{attr(s.stock_id)}}"></div><div class="analysis"><b>Oliver Kell · 舊版定義（週線延伸 15%）</b>${{analysisHtml(s.oliver||{{}})}}</div><textarea class="note" data-note-id="${{attr(s.stock_id)}}" aria-label="${{attr(s.stock_id)}} 個人備註" placeholder="寫下你為什麼放進自選…">${{esc(readNote(s.stock_id))}}</textarea></article>`;
  }}).join('');
  wrap.querySelectorAll('article[data-stock-id]').forEach(mountCard);
  observeBranches(wrap);
  wrap.querySelectorAll('[data-remove-id]').forEach(button=>button.addEventListener('click',()=>removeStock(button.dataset.removeId)));
  wrap.querySelectorAll('[data-note-id]').forEach(note=>note.addEventListener('input',()=>writeNote(note.dataset.noteId,note.value)));
}}
function removeStock(id) {{ writeList(readList().filter(x=>x!==String(id))); render(); }}
window.addEventListener('storage', render); renderMarketContext(); render();
{HOLDINGS_PAGE_JS}</script></body></html>"""
    Path(output_path).parent.mkdir(parents=True, exist_ok=True)
    Path(output_path).write_text(html, encoding="utf-8")
