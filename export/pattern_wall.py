"""可重用的走勢卡、檢視控制與按需繪圖。資料只含訊號日的線段，K 線留在各股 JSON。"""
from decimal import Decimal, ROUND_HALF_UP
from html import escape
from math import isfinite
from urllib.parse import quote
import json

from export.formatting import format_price
from export.platform_badge import platform_badge
from export.stock_chart_js import CHART_STYLE_JS


def number(n):
    return n if isinstance(n, (int, float)) and isfinite(n) else None


def _text(value):
    return escape(str(value or "—"))


def _direction(value, label):
    if value is None:
        return "—"
    tone = "up" if value > 0 else "down" if value < 0 else "text"
    return f'<span style="color:var(--ui-{tone})">{label}</span>'


def _days(n):
    if not n:
        return "0 日" if n == 0 else "—"
    return _direction(n, f"{n:+} 日")


def volume_label(ratio):
    if ratio is None:
        return "—"
    value = Decimal(str(ratio))
    rounded = value.quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)
    if rounded in (1, 3) and value != rounded:
        rounded = value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return f"{rounded}×"


def _adverse_note(signal):
    """只寫事實（2026-12-28 Cody 選 A：找新標的用，小灰字、不改排序不隱藏）。"""
    days = signal.get("adverse") or 0
    return f' · 已 {days} 天{"站上" if signal.get("bearish") else "跌破"}關鍵價' if days else ""


def card(r, extra="", *, groups=None):
    filters = ""
    if groups is not None:
        filters = (f' data-groups="{escape(groups)}" data-week="{int(r["weekly_ok"])}"'
                   f' data-distance-pct="{r.get("week_distance") or 0}"')
    sid = str(r["stock_id"])
    change = number(r.get("change_pct"))
    ratio = number(r.get("vol_ratio"))
    price = format_price(number(r.get("close_price")))
    signals = r.get("signals", [])
    labels, reasons = [], []
    # 一檔常有好幾個形態，全畫會看不懂：只畫最新、有線的一個（signals 由新到舊）
    drawn = [s for s in signals if (s.get("drawing") or {}).get("lines")]
    shape = drawn[0] if drawn else {}
    lines = shape["drawing"]["lines"] if drawn else []
    for signal in signals:
        warning = (signal.get("drawing") or {}).get("warning")
        if warning:
            reasons.append(f'{signal["pattern"]}：{warning}' if len(signals) > 1 else warning)
        labels.append(f'<span>{_text(signal["pattern"])} <small>{_text(signal["date"])[5:].replace("-", "/")} D+{int(signal["days"])}{_adverse_note(signal)}</small></span>')
    if not labels:
        labels = [f"<span>{_text(p)}</span>" for p in r.get("patterns", [])]
    if len(drawn) > 1:
        labels.append(f'<small class="wall-drawn">圖上只畫{_text(shape["pattern"])}這一個</small>')
    warning = (f'<details class="shape-warning"><summary>形狀不標準</summary>{_text("、".join(reasons))}</details>'
               if reasons else "")
    fields = " ".join(_text(r.get(key)) for key in ("stock_id", "stock_name", "meta_sector"))
    return f"""<article class="pattern-card"{filters} data-id="{escape(sid)}" data-search="{fields}"
      data-exchange="{escape(r.get('exchange') or '')}" data-change="{change if change is not None else ''}"
      data-volume="{ratio if ratio is not None else ''}" data-shape="{escape(shape.get('pattern', ''))}" data-lines="{escape(json.dumps(lines, allow_nan=False))}">
      <a class="wall-open" href="chips.html#stock={quote(sid, safe='')}">
        <div class="wall-name"><b>{_text(r.get('stock_name'))}</b> {_text(sid)}
        <strong>{price or '—'}</strong> {_direction(change, f'{change:+.2f}%' if change is not None else '')}</div>
        <div class="wall-week"><span data-combined>—</span><span data-distance></span></div>
        <div class="wall-sector">{_text(r.get('meta_sector'))}<span data-asof></span></div>
        <div class="wall-plot">讀取走勢中…</div>
        <div class="wall-patterns">{' '.join(labels)}{extra}</div>
        <div class="wall-data"><span>量比 <b>{volume_label(ratio)}</b></span>
          <span>外資 <b>{_days(number(r.get('inst_streak_foreign')))}</b></span>
          <span>投信 <b>{_days(number(r.get('inst_streak_trust')))}</b></span>
          <span>大戶週變化 <b data-holder>—</b></span></div>
      </a>{warning}{platform_badge(r)}</article>"""


def controls():
    groups = [
        ("period", "週期", [("day","日線"),("wk","週線")], ["day"]),
        ("months", "期間", [(str(n),f"{n} 月") for n in (3,6,9)], ["6"]),
        ("mode", "畫線", [("shape","形態線"),("kell","Kell")], ["shape"]),
        ("ma", "均線", [(n,n) for n in ["5","10","20","60"]], ["20","60"]),
        ("sort", "排序", [("change","今日漲幅"),("volume","量比")], ["change"]),
    ]
    out = []
    for name, label, options, defaults in groups:
        buttons = "".join(f'<button type="button" value="{v}" aria-pressed="{str(v in defaults).lower()}">{text}</button>'
                          for v, text in options)
        out.append(f'<div role="group" aria-label="{label}" data-control="{name}">{buttons}</div>')
    return '<div class="wall-controls">' + "".join(out) + '</div><p class="wall-legend"></p>'


WALL_CSS = """
.wall-head{display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;gap:6px 16px}
.tab-panel .wall-head{margin-bottom:12px}
.wall-head .ui-page-summary{margin:0;gap:8px 18px}
.wall-head .ui-summary-item{flex:none;min-width:0;background:none;border:0;padding:0;display:flex;align-items:baseline;gap:6px}
.wall-head .ui-summary-label{font-size:13px}
.wall-head .ui-summary-note{font-size:12px}
.wall-head .ui-summary-value{font-size:15px}
.wall-grid{display:grid;gap:14px;grid-template-columns:repeat(3,minmax(0,1fr))}
#kell-filters div{flex-wrap:wrap}
#kell-filters{gap:8px 12px}
#kell-rules{flex-basis:100%}
#kell-description{margin:8px 0 0}
.kell-method summary{cursor:pointer;width:fit-content;padding:8px 0}
.kell-method p{max-width:76ch;margin:5px 0}
#kell-layers button[aria-pressed=true]{box-shadow:inset 0 -2px var(--ui-text)}
#kell-week{border:1px solid var(--ui-border)}
#kell-count{font:600 14px var(--ui-mono)}
.wall-stage{display:flex;flex-wrap:wrap;align-items:baseline;gap:4px 8px;margin:8px 0 2px;color:var(--ui-muted);font-size:14px}
.wall-stage b{color:var(--ui-text);font-size:15px}
.wall-stage span:last-child{margin-left:auto}
.wall-say{margin:0;color:var(--ui-text);font-size:14px;line-height:1.6;min-height:3.2em;text-wrap:pretty}
.wall-warn{display:flex;flex-wrap:wrap;gap:5px;min-height:26px;font-size:13px;color:var(--ui-ink-2,var(--ui-text))}
.wall-warn span{border:1px solid var(--ui-border-strong);border-radius:5px;padding:2px 7px}
.wall-market{font-size:15px;line-height:1.6;margin:0 0 6px;color:var(--ui-text)}
#kell-ready div{flex-wrap:wrap}
#kell-ready small{color:var(--ui-muted);font-size:13px;margin-left:3px}
.wall-patterns .wall-drawn{flex-basis:100%;margin-left:0}
.kell-trigger{width:100%;font-size:13px;color:var(--ui-muted)}
.wall-grid .ui-empty{grid-column:1/-1}
.pattern-card{position:relative;min-width:0;overflow-wrap:anywhere;background:var(--ui-surface);border:1px solid var(--ui-border);border-radius:10px;transition:border-color .14s;font-variant-numeric:tabular-nums}
.pattern-card:hover,.pattern-card:focus-within{border-color:var(--ui-muted)}
.wall-open{display:block;text-decoration:none;padding:14px;outline-offset:3px;border-radius:10px}
.wall-open:focus-visible,.wall-controls button:focus-visible,.pattern-card summary:focus-visible{outline:2px solid var(--ui-text)}
.wall-name,.wall-sector,.wall-patterns,.wall-data,.wall-week,.wall-controls,.wall-controls div,.wall-legend{display:flex;flex-wrap:wrap;align-items:baseline;gap:4px 8px}
.wall-name{font:500 13px var(--ui-mono);color:var(--ui-muted)}
.wall-name b{font:700 17px var(--ui-sans);color:var(--ui-text)}
.wall-name strong{margin-left:auto;color:var(--ui-text);font-size:16px}
.wall-name span{font-size:14px;font-weight:700}
.wall-sector,.wall-data,.wall-week,.wall-legend,.wall-info{color:var(--ui-muted);font-size:13px}
.wall-sector,.wall-week{justify-content:space-between}
.wall-plot{margin:8px 0;display:grid;place-items:center;aspect-ratio:1.92;font-size:13px;color:var(--ui-muted)}
.wall-plot svg{width:100%;display:block;overflow:visible}
.wall-patterns{font-size:14px;font-weight:650}
.wall-patterns small{font-size:12px;color:var(--ui-muted);font-weight:500;margin-left:6px}
.wall-data{display:grid;grid-template-columns:repeat(3,minmax(0,1fr)) minmax(90px,1.5fr);gap:0 4px;margin:10px 0 4px}
.wall-data>span{font-size:12px;white-space:nowrap}
.wall-data b{display:block;margin-top:2px;font-size:14px;color:var(--ui-text);font-weight:550}
.wall-week{margin:6px 0;line-height:1.5}
.wall-week span:first-child{color:var(--ui-text)}
.pattern-card details{margin:0 14px 10px;color:var(--ui-muted);font-size:13px}
.shape-warning summary{width:fit-content;border:1px solid var(--ui-border-strong);border-radius:5px;cursor:pointer;padding:4px 9px}
.wall-controls{gap:8px 16px;align-items:center;margin:14px 0 6px}
.wall-controls div{gap:2px;padding:2px;background:var(--ui-surface);border-radius:8px}
.wall-controls button{min-width:44px;min-height:44px;padding:4px 10px;border:0;border-radius:6px;background:transparent;color:var(--ui-muted);font-size:14px;cursor:pointer}
.wall-controls [aria-pressed=true]{background:var(--ui-line);color:var(--ui-text);font-weight:650}
.wall-controls button:hover{color:var(--ui-text)}
.wall-controls [hidden]{display:none}
.wall-controls [data-control=sort]{margin-left:auto}
.wall-legend{gap:5px 14px;margin-top:6px}
.wall-legend i{width:15px;height:2px;display:inline-block;vertical-align:middle;margin-right:5px}
.wall-info{line-height:1.7;margin-bottom:10px}
.wall-info b{color:var(--ui-text)}
@media(max-width:1180px){.wall-grid{grid-template-columns:repeat(2,minmax(0,1fr))}}
@media(max-width:640px){
 .wall-head .ui-summary-note{position:absolute;width:1px;height:1px;overflow:hidden;clip-path:inset(50%)}
 .wall-head .ui-page-summary{width:100%;justify-content:space-between;gap:5px}
 .wall-grid{grid-template-columns:minmax(0,1fr)}
 .wall-info{line-height:1.45}
 .wall-say{min-height:0}
 .wall-head+.wall-controls{margin-top:6px}
 .wall-controls{gap:6px;justify-content:space-between}
 .wall-controls button{padding:3px 6px;font-size:13px}
 .wall-controls [data-control=sort]{margin-left:0}
 .wall-controls [data-control=ma] button{min-width:44px}
}
@media(prefers-reduced-motion:reduce){.pattern-card{transition:none}}
"""

WALL_JS = CHART_STYLE_JS + r"""
// 以完整交易棒序號裁切原線，保留斜率與窗內折點，不按日曆天估算。
function visibleShapeLine(line,dates,start,n) {
  const points=[];
  for(const [day,price] of line){
    const i=dates.indexOf(day);
    if(i<0) return [];
    points.push([i-start,price]);
  }
  const visible=[];
  for(let j=1;j<points.length;j++){
    const [x0,y0]=points[j-1], [x1,y1]=points[j];
    const left=Math.max(0,x0), right=Math.min(n-1,x1);
    if(left>=right) continue;
    const at=i=>i===x0?y0:i===x1?y1:y0+(y1-y0)*(i-x0)/(x1-x0);
    if(!visible.length) visible.push([left,at(left)]);
    visible.push([right,at(right)]);
  }
  return visible;
}
// 轉折點直接寫名稱和價格；其他形態（三角、楔型）的兩條線是上緣、下緣。
const SHAPE_POINTS={'雙底':['底 1','底 2'],'雙頂':['頂 1','頂 2'],'頭肩底':['左肩','頭','右肩']};
const wallPrice=v=>v.toFixed(2).replace(/\.?0+$/,'');
// 右側文字由上往下排，至少隔 gap，超出底部再整串往上推。
function spreadLabels(items,top,bottom,gap){
  items.sort((a,b)=>a.y-b.y);
  items.forEach((p,i)=>{p.ty=Math.max(p.y,i?items[i-1].ty+gap:top);});
  for(let i=items.length-1;i>=0;i--) items[i].ty=Math.min(items[i].ty,i===items.length-1?bottom:items[i+1].ty-gap);
  return items;
}
(() => {
  const root = document.querySelector('[data-wall-day]');
  const cache = new Map(), visible = new Set();
  const state = {period:'day', months:6, mode:'shape', ma:[20,60], sort:'change'};
  const mmdd = d => d.slice(5,10).replace('-','/');
  const metric = (el, value, suffix) => {
    el.textContent = Number.isFinite(value) ? (value>0?'+':'') + value.toFixed(2) + suffix : '—';
    el.style.color = value>0 ? 'var(--ui-up)' : value<0 ? 'var(--ui-down)' : '';
  };
  function history(id) {
    if (!cache.has(id)) cache.set(id, fetch('stocks/'+encodeURIComponent(id)+'.json',{cache:'no-cache'})
      .then(r => { if(!r.ok) throw Error('HTTP '+r.status); return r.json(); }));
    return cache.get(id);
  }
  function curves(src, k, weekly) {
    if (weekly || state.mode==='kell') {
      const pairs=(weekly ? k?.week : k)?.ema || [];
      return [10,20].map((n,i)=>[n,pairs.map(pair=>pair[i])]);
    }
    return state.ma.map(n => [n,src.map((_,i) => {
      if(i+1<n) return null;
      let sum=0;
      for(let j=i-n+1;j<=i;j++) sum+=src[j][4];
      return sum/n;
    })]);
  }
  function plot(card, p, k) {
    const target=card.querySelector('.wall-plot');
    const weekly=state.period==='wk', kell=state.mode==='kell';
    const src=weekly?p.wk:p.ohlcv;
    if (weekly && p.adj_missing) {target.textContent='缺還原資料，週 K —';return;}
    if (!src?.length) {target.textContent='K 線資料不足 —';return;}
    const bars=src.slice(-(weekly?state.months/3*13:state.months*20));
    const n=bars.length, start=src.length-n, width=300, full=384, step=width/n;
    const ma=curves(src,k,weekly).map(([m,v])=>[m,v.slice(start)]);
    const prices=bars.flatMap(b=>[b[2],b[3]]).concat(ma.flatMap(([,v])=>v.filter(Number.isFinite)));
    const lines=[];
    if(!weekly && !kell) {
      const dates=src.map(b=>b[0]);
      // 盤中訊號日尚無收盤 K 棒，只用其位置定斜率，繪圖仍截止最後收盤。
      if(root.dataset.intraday==='1' && root.dataset.wallDay>dates.at(-1)) dates.push(root.dataset.wallDay);
      for(const line of JSON.parse(card.dataset.lines)){
        const points=visibleShapeLine(line,dates,start,n);
        lines.push({points, anchors:line.map(([day])=>dates.indexOf(day)-start)});
        for(const [,price] of points) prices.push(price);
      }
    }
    // 關鍵價和停損：同個股頁，只在等突破或已突破時畫，除權息後從事件日開始
    const pivot=!weekly && kell && ['wait','broken'].includes(k?.plan?.pivot?.state) ? k.plan.pivot : null;
    if(pivot) prices.push(pivot.key,pivot.stop);
    const lo=Math.min(...prices), hi=Math.max(...prices);
    const volume=Math.max(1,...bars.map(b=>b[5]||0)), bw=Math.max(1,step*.72);
    const x=i=>+(step*(i+.5)).toFixed(2);
    const indices=new Map(bars.map((r,i)=>[r[0],i]));
    const notes=[], labels=[];
    function mark(day,text,above){
      if(!indices.has(day)) return;
      notes.push(day+' '+text);
      const i=indices.get(day);
      labels.push({x:x(i),price:bars[i][above?2:3],above,text,line:kell});
    }
    if(!weekly) {
      for(const [day,label] of p.events||[]) mark(day,label,true);
      const recent=kell?kellMarks(k).recent:[];
      for(const m of card.dataset.ready===undefined?recent:recent.slice(-1)) mark(m.day,m.plain,m.above);
    }
    const rows=layoutChartLabels(labels,width);
    const topY=Math.max(21,rows.top*LABEL_STEP+3);
    const bottomY=146-Math.max(0,rows.bottom-1)*LABEL_STEP;
    const y=v=>hi===lo?(topY+bottomY)/2:+(topY+(hi-v)*(bottomY-topY)/(hi-lo)).toFixed(2);
    const pieces=[topY,(topY+bottomY)/2,bottomY,198].map(h=>`<path d="M0 ${h}H${width}" stroke="var(--ui-line)"/>`);
    const side=[];
    bars.forEach(([date,o,h,l,c,v],i)=>{
      const tone=stockUp(o,c,src[start+i-1]?.[4])?'var(--ui-up)':'var(--ui-down)';
      const top=y(Math.max(o,c)), bottom=y(Math.min(o,c)), left=x(i)-bw/2;
      if(Number.isFinite(v)){
        const height=+(v/volume*35).toFixed(2);
        pieces.push(`<rect x="${left}" y="${198-height}" width="${bw}" height="${height}" fill="${VOLUME_BLUE}"/>`);
      }
      pieces.push(`<path d="M${x(i)} ${y(h)}V${y(l)}" stroke="${tone}"/><rect x="${left}" y="${top}" width="${bw}" height="${Math.max(1.5,bottom-top)}" fill="${tone}"/>`);
    });
    for(const [m,values] of ma){
      const pts=values.map((v,i)=>Number.isFinite(v)?x(i)+','+y(v):'').filter(Boolean);
      if(pts.length) pieces.push(`<polyline points="${pts.join(' ')}" fill="none" stroke="${MA_COLORS[m]}" stroke-width="1.45"/>`);
      const end=values.at(-1);
      if(Number.isFinite(end)) side.push({y:y(end),text:m+(weekly?' 週':' 日'),color:MA_COLORS[m]});
    }
    const level=(price,from,text,color)=>{
      pieces.push(`<path data-level d="M${from} ${y(price)}H${width}" fill="none" stroke="${color}" stroke-width="1" stroke-dasharray="4 3"/>`);
      side.push({y:y(price),text:text+' '+wallPrice(price),color});
    };
    if(pivot){
      const later=(p.events||[]).map(row=>row[0]).filter(day=>day>pivot.since);
      const from=x(Math.max(0,bars.findIndex(b=>b[0]>=[pivot.since,...later].sort().at(-1))));
      level(pivot.key,from,'關鍵價','var(--ui-text)');
      if(pivot.stop<pivot.key || pivot.distance>0) level(pivot.stop,from,'停損','#f29a9a');
    }
    const names=SHAPE_POINTS[card.dataset.shape], points=[];
    lines.forEach(({points:line,anchors},j)=>{
      if(!line.length) return;
      pieces.push(`<polyline points="${line.map(([i,v])=>[x(i),y(v)]).join(' ')}" fill="none" stroke="${j%2?'var(--ui-text)':'#5ecbe0'}" stroke-width="1.6" stroke-dasharray="${j%2?'4 3':'none'}"/>`);
      const [endAt,end]=line.at(-1);
      if(!names) side.push({y:y(end),text:(j?'下緣 ':'上緣 ')+wallPrice(end),color:j?'var(--ui-text)':'#5ecbe0'});
      else if(j) level(end,x(endAt),'頸線','var(--ui-text)');
      // 視窗邊緣的插值只用來畫線，不標成偵測出的轉折點。
      if(names && !j) for(const [i,v] of line) {
        const at=anchors.indexOf(i);
        if(at<0) continue;
        pieces.push(`<circle cx="${x(i)}" cy="${y(v)}" r="2.8" fill="#5ecbe0"/>`);
        points.push({x:x(i),price:v,above:card.dataset.shape==='雙頂',text:names[at]+' '+wallPrice(v)});
      }
    });
    for(const p of spreadLabels(side,12,196,14))
      pieces.push(`<text data-side x="${width+6}" y="${+(p.ty+4).toFixed(2)}" fill="${p.color}" font-size="12" font-weight="600">${p.text}</text>`);
    points.forEach((p,i)=>{
      const w=p.text.length*8+6;
      p.tx=Math.min(width-w/2,Math.max(w/2,p.x));
      p.ty=y(p.price)+(p.above?-8:16);
      p.w=w;
      // 跟前面任何一個名稱撞到就往外移一行（左肩、右肩可能隔著頭撞在一起）
      while(points.slice(0,i).some(q=>Math.abs(p.ty-q.ty)<14 && Math.abs(p.tx-q.tx)<(w+q.w)/2)) p.ty+=p.above?-14:14;
      pieces.push(`<text data-point x="${p.tx}" y="${+p.ty.toFixed(2)}" text-anchor="middle" fill="#9be3f0" font-size="12" font-weight="600" paint-order="stroke" stroke="var(--ui-surface-2)" stroke-width="3">${p.text}</text>`);
    });
    target.innerHTML=`<svg viewBox="0 0 ${full} 200" role="img">${pieces.join('')}</svg>`;
    const svg=target.firstElementChild;
    for(const label of labels) label.y=y(label.price);
    chartLabels(svg,labels,160);
    svg.setAttribute('aria-label',card.dataset.search+' '+(weekly?'週':'日')+' K，'+bars[0][0]+' 至 '+bars.at(-1)[0]+'，最低 '+lo+'，最高 '+hi+'。'+[...notes,...points.map(p=>p.text),...side.filter(p=>/[價損線緣]/.test(p.text)).map(p=>p.text)].join('，'));
  }
  async function draw(card){
    const box=card.querySelector('.wall-plot');
    if(location.protocol==='file:'){box.textContent='本機開檔無法讀取 K 線，請連到網站。';return;}
    try{
      const p=await history(card.dataset.id);
      const day=p.ohlcv?.at(-1)?.[0];
      if(!day || p.stock_id!==card.dataset.id || day>root.dataset.wallDay) throw Error('行情日期或代號不符');
      const k=p.kell?.date===day && (root.dataset.intraday==='1' || day===root.dataset.wallDay) ? p.kell : null;
      const parts=[];
      if(day<root.dataset.wallDay) parts.push('K 線到 '+mmdd(day));
      if(root.dataset.intraday==='1') parts.push(k?'Kell 算到 '+mmdd(day)+' 收盤':'Kell —');
      const put=(query,text)=>{const el=card.querySelector(query);if(el) el.textContent=text;};   // 進場階段的卡沒有週線、大戶欄
      put('[data-asof]',parts.join(' · '));
      const holder=p.asof?.holder && (!p.holder_day || p.asof.holder===p.holder_day);
      const change=card.querySelector('[data-holder]');
      if(change) metric(change,holder?p.summary?.wk:null,' 百分點');
      const week=k?.week;
      const status=week && !week.below && !week.count ? '10 週線上、未延伸' : k?.summary;
      put('[data-combined]',(card.hasAttribute('data-groups')?status:k?.summary) || '—');
      put('[data-distance]','距 10 週 EMA '+weekDistance(k?.week)+(k?.partial?' · 本週進行中':''));
      if (day<root.dataset.wallDay && root.dataset.intraday!=='1') {
        box.textContent='行情尚未更新 —';return;
      }
      plot(card,p,k);
    }catch(e){box.textContent='K 線讀取失敗 · '+e.message;}
  }
  const observer=new IntersectionObserver(entries=>{
    for(const entry of entries){
      if(entry.isIntersecting){visible.add(entry.target);draw(entry.target);}
      else visible.delete(entry.target);
    }
  });
  document.querySelectorAll('.pattern-card').forEach(c=>observer.observe(c));
  function update(){
    const weekly=state.period==='wk', ema=weekly||state.mode==='kell';
    root.querySelector('[data-control=ma]').hidden=ema;
    root.querySelector('.wall-legend').innerHTML=(ema?[10,20]:state.ma).map(n=>
      `<span><i style="background:${MA_COLORS[n]}"></i>${ema?'EMA':'MA'} ${n}${weekly?' 週':' 日'}</span>`).join('')+
      '<span>'+(weekly?'還原週 K':ema?'原始日 K · 最近一輪':'原始日 K · 形態線')+'</span>';
    visible.forEach(draw);
  }
  for(const group of root.querySelectorAll('[data-control]')){
    group.addEventListener('click',e=>{
      const b=e.target.closest('button');if(!b)return;
      const key=group.dataset.control;
      if(key==='ma'){
        b.setAttribute('aria-pressed',String(b.getAttribute('aria-pressed')!=='true'));
        state.ma=Array.from(group.querySelectorAll('[aria-pressed=true]'),el=>Number(el.value));
      }else{
        group.querySelectorAll('button').forEach(a=>a.setAttribute('aria-pressed',String(a===b)));
        state[key]=b.value;
      }
      if(key==='sort'){
        const score=c=>c.dataset[state.sort]===''?-Infinity:Number(c.dataset[state.sort]);
        for(const grid of root.querySelectorAll('.tab-panel.active .wall-grid')){
          grid.append(...Array.from(grid.querySelectorAll('.pattern-card')).sort((a,b)=>score(b)-score(a)));
        }
      }
      update();
    });
  }
  update();
})();
"""
