"""Visual styles shared by daily and weekly reports, including archived reports."""

CSS_START, CSS_END = "/*report-styles*/", "/*/report-styles*/"

PAGE_CSS = CSS_START + """
.rp{max-width:980px;margin:0 auto;display:grid;gap:32px;font-size:.875rem;line-height:1.65}
.rp section{min-width:0}
.rp h2{margin:0 0 12px;padding-bottom:8px;border-bottom:1px solid var(--ui-border);font-size:1.125rem;font-weight:700}
.rp h3{margin:0 0 8px;color:var(--ui-ink);font-size:.875rem;font-weight:700}
.rp h3.sub{margin-top:24px}.rp h3.in{color:var(--ui-ink-2);font-weight:500}
.rp .rp-h1{margin:8px 0 12px;font:700 1.5rem/1.35 var(--ui-sans);text-wrap:balance}
.rp-h1 span{display:inline-block}
.rp-picker{display:flex;align-items:center;justify-content:flex-end;gap:8px;color:var(--ui-ink-2);font-size:.75rem}
.rp-picker select{min-height:44px;padding:0 10px;color:var(--ui-ink);background:var(--ui-panel);border:1px solid var(--ui-border-strong);border-radius:6px;font:inherit;font-size:.875rem;cursor:pointer}
.rp-picker select:focus-visible{outline:3px solid var(--ui-muted);outline-offset:2px}
.tone{display:inline-block;padding:2px 8px;border:1px solid var(--ui-border-strong);border-radius:4px;color:var(--ui-ink-2);font-size:.75rem;font-weight:700}
.provisional{border-style:dashed}.tone+.provisional{margin-left:6px}
.points{margin:0;padding:0;list-style:none;display:grid;gap:8px}.points li{padding-left:12px;border-left:2px solid var(--ui-border-strong);font-variant-numeric:tabular-nums}
.up{color:var(--ui-up)}.down{color:var(--ui-down)}
.rp a{color:var(--ui-ink);text-underline-offset:3px}
.rp .tw+.stats{margin-top:16px}
.stats{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:16px 24px}.stat{padding-left:10px}.stat span{display:block;color:var(--ui-ink-2);font-size:.75rem}.stat b{display:block;font-size:1.125rem;font-weight:700;line-height:1.4;font-variant-numeric:tabular-nums}.stat b i{font-style:normal}.stat em{font-style:normal;font-size:.75rem;color:var(--ui-ink-2)}
.sum{display:flex;flex-wrap:wrap;gap:4px 24px;margin-bottom:16px;font-variant-numeric:tabular-nums}.sum b{font-size:1rem;font-weight:700}
.cols{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:24px;align-items:start}.cols h3.sub{margin-top:0}.rp .points+.cols{margin-top:24px}
.bar{display:grid;grid-template-columns:7.5em minmax(0,1fr) 4em;gap:8px;align-items:center;min-height:28px;font-size:.875rem}.bar>span:first-child{white-space:nowrap}.bar b{text-align:right;font-weight:500;font-variant-numeric:tabular-nums}.track{height:8px;background:var(--ui-panel-2);border-radius:2px;overflow:hidden}.track i{display:block;height:100%}.track i.up{background:var(--ui-text)}.track i.down{background:var(--ui-muted)}
.note{margin:8px 0 0;color:var(--ui-ink-3);font-size:.75rem}
.tw{overflow-x:auto}.rp table{width:100%;border-collapse:separate;border-spacing:0;font-size:.875rem;font-variant-numeric:tabular-nums}.rp th,.rp td{box-sizing:border-box;padding:8px 10px;text-align:left;border-bottom:1px solid var(--ui-border);white-space:nowrap}.rp thead th{color:var(--ui-ink-3);font-size:.75rem;font-weight:500}.rp tbody th{font-weight:500}.rp .r{text-align:right}.hot{font-weight:700}.lead{color:var(--ui-ink-2)}
/* 左右兩份名單並排的表：右半的名稱表頭要跟名稱一樣靠左 */
.rp table[data-nosort] thead th:nth-child(3){text-align:left}.rp table[data-nosort] tr>:nth-child(3){padding-left:32px}
.empty{padding:12px 14px;background:var(--ui-panel);border:1px dashed var(--ui-border-strong);border-radius:var(--ui-radius)}
.rp .alert{display:inline-block;margin:0 4px 0 0;padding:0 6px;border:1px solid var(--ui-border-strong);border-radius:4px;color:var(--ui-ink-2);font-size:.75rem}
@media(min-width:761px){
  /* 每張表第一欄同寬，上下看是直的；熱度表多一欄名次，名次加族群剛好等於別張表的第一欄 */
  .rp table{table-layout:fixed}.rp thead th:first-child{width:24%}.rp thead th:last-child:not(.r),.rp td:last-child:not(.r){white-space:normal}
  .rp thead th:nth-child(2):not(.r){width:17%}.rp thead th:last-child:not(.r){width:18%}
  .rp table:has(td.lead) thead th:first-child{width:6%}.rp table:has(td.lead) thead th:nth-child(2){width:18%}.rp table:has(td.lead) thead th:nth-child(3){width:9%}
  .rp table:has(td.lead) thead th:nth-child(6){width:13%}.rp table:has(td.lead) thead th:last-child{width:26%}
  .rp td.r+td:not(.r),.rp th.r+th:not(.r):not(:nth-child(2)){padding-left:28px}
  .rp table[data-nosort] thead th:nth-child(3){width:28%}.cols .tw thead th:first-child{width:50%}
}
@media(max-width:760px){
  /* 左右捲動時股票／族群名稱留在左邊（熱度表留族群，不是名次） */
  .rp table:not([data-nosort]):not(:has(td.lead)) tr>th:first-child,.rp table:has(td.lead) tr>th:nth-child(2){position:sticky;left:0;z-index:1;background:var(--ui-bg)}
  .rp th,.rp td{padding-inline:7px}
  .rp table:has(td.lead) tr>:first-child{padding-right:0}
  .stats{grid-template-columns:repeat(2,minmax(0,1fr))}.cols{grid-template-columns:minmax(0,1fr)}.rp-picker{justify-content:flex-start}
  .rp table[data-nosort] th,.rp table[data-nosort] td{padding-inline:6px}.rp table[data-nosort] tr>:nth-child(3){padding-left:12px}
}
""" + CSS_END
