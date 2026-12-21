"""Visual styles shared by daily and weekly reports, including archived reports."""

CSS_START, CSS_END = "/*report-styles*/", "/*/report-styles*/"

PAGE_CSS = CSS_START + """
.rp{max-width:980px;margin:0 auto;display:grid;gap:40px;font-size:15px;line-height:1.65}
.rp section{min-width:0}
.rp h2{margin:0 0 14px;padding-bottom:7px;border-bottom:1px solid var(--ui-border);font-size:1.125rem;font-weight:800}
.rp h3{margin:0 0 8px;color:var(--ui-ink-2);font-size:.8rem;font-weight:700}
.rp h3.sub{margin-top:16px}
.rp .rp-h1{margin:10px 0 16px;font:800 clamp(1.7rem,5vw,2.5rem)/1.25 var(--ui-sans);text-wrap:balance}
.rp-picker{display:flex;align-items:center;justify-content:flex-end;gap:8px;color:var(--ui-ink-2);font-size:.8rem}
.rp-picker select{min-height:44px;padding:0 10px;color:var(--ui-ink);background:var(--ui-panel);border:1px solid var(--ui-border-strong);border-radius:var(--ui-radius);font:inherit;cursor:pointer}
.rp-picker select:focus-visible{outline:3px solid var(--ui-muted);outline-offset:2px}
.tone{display:inline-block;padding:2px 9px;border:1px solid var(--ui-border-strong);border-radius:4px;color:var(--ui-ink-2);font-size:.76rem;font-weight:700}
.provisional{margin-left:6px;border-style:dashed}
.points{margin:0;padding:0;list-style:none;display:grid;gap:9px;max-width:68ch}.points li{padding-left:13px;border-left:2px solid var(--ui-border-strong);font-variant-numeric:tabular-nums}
.up{color:var(--ui-up)}.down{color:var(--ui-down)}
.rp a{color:var(--ui-ink);text-underline-offset:3px}
.rp .tw+.stats{margin-top:18px}
.stats{display:grid;grid-template-columns:repeat(5,minmax(0,1fr));gap:18px 22px}.stat span{display:block;color:var(--ui-ink-2);font-size:.76rem}.stat b{display:block;font-size:1.35rem;font-weight:800;line-height:1.3;font-variant-numeric:tabular-nums}.stat b i{font-style:normal}.stat em{font-style:normal;font-size:.76rem;color:var(--ui-ink-2)}
.sum{display:flex;flex-wrap:wrap;gap:6px 26px;margin-bottom:16px;font-variant-numeric:tabular-nums}.sum b{font-size:1.05rem}
.cols{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:24px}
.bar{display:grid;grid-template-columns:5.5em minmax(0,1fr) 3.8em;gap:8px;align-items:center;min-height:27px;font-size:.84rem}.bar b{text-align:right;font-variant-numeric:tabular-nums}.track{height:9px;background:var(--ui-panel-2);border-radius:2px;overflow:hidden}.track i{display:block;height:100%}.track i.up{background:var(--ui-text)}.track i.down{background:var(--ui-muted)}
.note{margin:10px 0 0;color:var(--ui-ink-3);font-size:.76rem}
.tw{overflow-x:auto}.rp table{width:100%;border-collapse:collapse;font-size:.875rem;font-variant-numeric:tabular-nums}.rp th,.rp td{padding:8px 10px;text-align:left;border-bottom:1px solid var(--ui-border);white-space:nowrap}.rp thead th{color:var(--ui-ink-3);font-size:.74rem;font-weight:600}.rp tbody th{font-weight:700}.rp .r{text-align:right}.hot{color:var(--ui-muted);font-weight:800}.lead{color:var(--ui-ink-2)}
.empty{padding:13px 14px;background:var(--ui-panel);border:1px dashed var(--ui-border-strong);border-radius:var(--ui-radius)}
.rp .alert{display:inline-block;margin-left:5px;padding:0 6px;border:1px solid var(--ui-border-strong);border-radius:4px;color:var(--ui-ink-2);font-size:.72rem}
@media(max-width:760px){
  .rp table:has(th[scope="row"]) tr>th:first-child{position:sticky;left:0;z-index:1;background:var(--ui-panel);box-shadow:1px 0 var(--ui-border);max-width:8rem;white-space:normal;min-width:5rem}
}
@media(max-width:760px){.stats{grid-template-columns:repeat(2,minmax(0,1fr))}.cols{grid-template-columns:minmax(0,1fr)}.rp-picker{justify-content:flex-start}}
""" + CSS_END
