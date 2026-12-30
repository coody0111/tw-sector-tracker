from datetime import date, datetime
import re

import pandas as pd

from export.ui_theme import NAV_PAGES, SHARED_CSS, render_topbar, topbar_html
from pathlib import Path as _Path
EXPORT_DIR = _Path(__file__).resolve().parent.parent / "export"   # 不靠目前資料夾（Debugger 12/06 🟡）


def test_nav_has_three_main_and_tools_menu():
    html = topbar_html("t", "index.html", "")
    nav = html.split('<nav class="ui-nav"', 1)[1].split('</nav>', 1)[0]
    assert re.findall(r'<a class="ui-nav-link[^\"]*" href="([^\"]+)"[^>]*>([^<]+)</a>', nav) == [
        ("index.html", "族群與資金"), ("patterns.html", "形態掃描"), ("watchlist.html", "我的研究"),
    ]
    assert re.findall(r'<a role="menuitem" href="([^\"]+)"[^>]*>([^<]+)</a>', nav) == [
        ("report.html", "每日報告"), ("recommend.html", "個股推薦"),  # 每週籌碼 12/06 併進每日報告
        ("momentum.html", "逆轟策略"), ("chips.html", "完整籌碼表"),
    ]
    assert 'class="ui-tools-menu" role="menu" hidden' in nav


def test_tools_page_marks_tools_button_active():
    html = topbar_html("t", "chips.html", "")
    assert 'class="ui-tools-btn active"' in html
    assert 'role="menuitem" href="chips.html" aria-current="page"' in html
    assert 'class="ui-nav-link active"' not in html


def test_tools_menu_keyboard_contract():
    import shutil
    import subprocess
    import pytest

    node = shutil.which("node")
    if not node:
        pytest.skip("沒有 node")
    html = topbar_html("t", "chips.html", "")
    script = html.split('<script>', 1)[1].split('</script>', 1)[0]
    harness = r"""
const assert = require('node:assert/strict');
const events = {};
const menu = {hidden:true};
const first = {};
const button = {expanded:'false', addEventListener:(key, cb)=>events[key]=cb,
  setAttribute:(key, value)=>button.expanded=value,
  focus:()=>document.activeElement=button};
const tools = {querySelector:q=>q==='.ui-tools-btn'?button:menu,
  contains:target=>[button, menu, first].includes(target), addEventListener:(key, cb)=>events[key]=cb};
const document = {querySelector:q=>q==='.ui-tools'?tools:null,
  addEventListener:(key, cb)=>events['doc-'+key]=cb, readyState:'loading'};
const window = {};
""" + script + r"""
events.click(); assert.equal(button.expanded,'true'); assert.equal(menu.hidden,false);
document.activeElement=first;
events.keydown({key:'Escape',preventDefault(){}});
assert.equal(button.expanded,'false'); assert.equal(menu.hidden,true); assert.equal(document.activeElement,button);
events.click(); events['doc-click']({target:first}); assert.equal(menu.hidden,false);
events['doc-click']({target:{}}); assert.equal(menu.hidden,true);
events.click(); events.focusout({relatedTarget:{}}); assert.equal(menu.hidden,true);
"""
    subprocess.run([node, "-e", harness], check=True, capture_output=True, text=True, encoding="utf-8")


def test_every_page_has_header_search():
    for href, _ in NAV_PAGES:
        header = topbar_html("t", href, "").split('</header>', 1)[0]
        assert '<input class="ui-search"' in header
        assert 'aria-label="搜尋股票或族群"' in header


def _run_header_search(root, scenario):
    import shutil
    import subprocess
    import pytest

    node = shutil.which("node")
    if not node:
        pytest.skip("沒有 node")
    script = topbar_html("t", "index.html", "", root=root).split('<script>', 1)[1].split('</script>', 1)[0]
    harness = r"""
const assert=require('node:assert/strict');
const listeners={}; let requests=[]; let mode='ok';
function element(){return {hidden:true, children:[], attributes:{},
  setAttribute(key,value){this.attributes[key]=value;},
  removeAttribute(key){delete this.attributes[key];},
  replaceChildren(...children){this.children=children;}, addEventListener(key,cb){listeners[key]=cb;},
  scrollIntoView(){}};}
const input=element(), results=element(), status=element();
input.value='';
const root={dataset:{root:process.argv[1]},querySelector(q){return {
  '.ui-search':input, '.ui-search-results':results, '.ui-search-status':status}[q];},addEventListener(){}};
const document={querySelector:q=>q==='.ui-search-box'?root:null,createElement:element,
  addEventListener(){}, readyState:'loading', activeElement:input};
const window={}, location={href:''};
const data={'PCB':[{stock_id:'6108',name:'競國'}], 'LED':[{stock_id:'6108',name:'競國'},
  {stock_id:'2466',name:'冠西電'}, {stock_id:'9999',name:'<img src=x onerror=alert(1)>'}]};
global.fetch=async url=>{requests.push(url); if(mode==='reject')throw Error('offline');
  return {ok:mode==='ok',json:async()=>data};};
function key(value){listeners.keydown({key:value,preventDefault(){}});}
async function type(value){input.value=value; await listeners.input();}
""" + script + "\n(async()=>{" + scenario + "\n})().catch(error=>{console.error(error);process.exitCode=1;});"
    subprocess.run([node, "-e", harness, root], check=True, capture_output=True, text=True, encoding="utf-8")


def test_search_matches_code_and_name():
    for root in ("", "../"):
        _run_header_search(root, r"""
assert.equal(requests.length,0);
await listeners.focus();
await type('61'); assert.deepEqual(results.children.map(link=>link.textContent),['6108 競國']);
await type('冠西'); assert.deepEqual(results.children.map(link=>link.textContent),['2466 冠西電']);
key('Enter'); assert.equal(location.href,root.dataset.root+'chips.html#stock=2466');
assert.deepEqual(requests,[root.dataset.root+'stocks/_sectors.json', root.dataset.root+'stocks/_emerging.json']);
await type('9999'); assert.equal(results.children[0].textContent,'9999 <img src=x onerror=alert(1)>');
""")


def test_search_finds_sectors_first():
    """2026-12-06 Cody：全站只留頁首一個搜尋框，原本首頁、形態掃描能搜族群，頁首也要能搜。"""
    for root in ("", "../"):
        _run_header_search(root, r"""
await listeners.focus();
await type('pc'); assert.deepEqual(results.children.map(link=>link.textContent),['PCB（族群）']);
key('Enter'); assert.equal(location.href,root.dataset.root+'index.html#meta=PCB');
await type('LED'); assert.equal(results.children[0].href,root.dataset.root+'index.html#meta=LED');
""")


def test_no_page_level_search_boxes():
    """頁面內不再有自己的搜尋框（2026-12-06 Cody：「留一個就好」）。"""
    from pathlib import Path
    assert len(list(EXPORT_DIR.glob("*.py"))) > 10
    for path in EXPORT_DIR.glob("*.py"):
        src = path.read_text(encoding="utf-8")
        for bad in ("id='stock-search'", 'id="stock-search"', 'id="s-search"', 'id="sectorFilter"', 'id="skvInput"'):
            if path.name == "html_generator.py" and "stock-search" in bad:
                continue          # 舊版首頁產生器（沒有共用頁首），已不輸出到網站
            assert bad not in src, (path.name, bad)


def test_no_search_type_inputs_outside_header():
    """抓沒登記 id 的新搜尋框：export/ 裡 type／inputmode=search 的 input 只准頁首那一個。"""
    import re
    from pathlib import Path
    pattern = re.compile(r"<input[^>]*(type|inputmode)=[\"']search", re.I)
    assert len(list(EXPORT_DIR.glob("*.py"))) > 10
    for path in EXPORT_DIR.glob("*.py"):
        if path.name in ("ui_theme.py", "html_generator.py"):
            continue
        assert not pattern.search(path.read_text(encoding="utf-8")), path.name


def test_closing_sector_drawer_clears_meta_hash():
    """關掉族群抽屜要清掉 #meta=，不然再用頁首搜尋點同一個族群 hash 沒變、抽屜打不開（2026-12-06 Debugger 🔴）。"""
    import inspect
    import export.index_generator as ig
    src = inspect.getsource(ig)
    close = src.split("function closeSectorDrawer()", 1)[1].split("function ", 1)[0]
    assert "history.replaceState" in close and "#meta=" in close
    assert "addEventListener('hashchange', openFromHash)" in src


def test_skv_more_button_keeps_outline_style():
    """展開完整週數是透明灰框按鈕（2026-12-06 Debugger 🔴）。"""
    from export.stock_chips_view import STOCK_VIEW_CSS

    rules = re.findall(r"\.skv-more\s*\{([^}]+)\}", STOCK_VIEW_CSS)
    assert len(rules) == 1
    declarations = dict(declaration.split(":", 1) for declaration in rules[0].split(";"))
    assert declarations["background"] == "transparent"
    assert declarations["border"] == "1px solid var(--ui-border-strong)"


def test_search_handles_missing_index():
    for mode in ("reject", "404", "ok"):
        _run_header_search("", f"""mode={mode!r};
await listeners.focus(); await type('查無資料');
assert.equal(status.textContent,mode==='ok'?'找不到符合的股票或族群':'搜尋資料尚未產生');
key('Enter'); assert.equal(location.href,'');
""")


def test_topbar_matches_index_layout():
    """2026-10-26 Cody：各分頁頁首照族群績效（index.html）：TW SECTOR TRACKER 小字＋頁名、日期靠右、導覽。"""
    html = render_topbar("個股推薦", "recommend.html", "2026-10-22", generated_at=datetime(2026, 10, 22, 15, 1))
    assert '<span class="ui-wordmark">TW Sector Tracker</span><h1 class="ui-title">個股推薦</h1>' in html
    assert html.index('class="ui-date"') > html.index('class="ui-nav"')
    # 右上跟 index.html 同格式：第一行狀態、第二行日期（週幾）時間
    assert '<div class="ui-date"><strong>收盤快照</strong><span>2026-10-22（週四）｜更新 10/22 15:01</span></div>' in html
    for href, label in NAV_PAGES:
        assert f'href="{href}"' in html and label in html
    assert "margin-left:auto" in SHARED_CSS.split(".ui-date{", 1)[1].split("}", 1)[0]


def test_watchlist_uses_shared_topbar_with_all_pages(tmp_path):
    from export.watchlist_generator import generate
    out = tmp_path / "w.html"
    generate(date(2026, 10, 22), pd.DataFrame([{"stock_id": "2330", "stock_name": "台積電", "meta_sector": "晶圓"}]),
             pd.DataFrame(), output_path=str(out))
    html = out.read_text(encoding="utf-8")
    assert 'class="ui-topbar"' in html and 'href="watchlist.html" aria-current="page"' in html
    assert all(f'href="{href}"' in html for href, _ in NAV_PAGES)


def test_topbar_min_height_matches_index():
    """index.html 頁首＝上下 padding 10＋按鈕 32＝52（＋1px 底線）；共用頁首最低高度也要 52，不能比它高（2026-10-26 量到 57 vs 53）。"""
    assert "--ui-topbar-h:60px" in SHARED_CSS


def test_intraday_label_matches_index():
    html = render_topbar("籌碼分析", "chips.html", date(2026, 10, 27), "intraday", generated_at=datetime(2026, 10, 27, 10, 30))
    assert "<strong>盤中資料，尚未收盤確認</strong><span>2026-10-27（週二）｜更新 10/27 10:30</span>" in html


def test_all_pages_pass_data_mode_from_main():
    import inspect
    import main
    src = inspect.getsource(main.run)
    assert src.count('data_mode="intraday" if realtime else "close"') >= 4   # 籌碼、形態、逆轟、自選股


def test_index_header_uses_same_update_stamp():
    import inspect
    from export import index_generator
    src = inspect.getsource(index_generator.generate)
    # 2026-11-30 起族群頁直接用共用頁首，日期與「｜更新」字樣由 format_data_date 產生，不會再跟其他頁分岔
    assert "render_topbar(" in src and "｜更新" not in src


def test_heat_page_merged_into_index_not_in_nav():
    assert {href for href, _ in NAV_PAGES} == {
        "index.html", "patterns.html", "watchlist.html", "report.html", "recommend.html",
        "momentum.html", "chips.html",
    }


def test_topbar_is_border_box_on_every_page():
    """沒有全域 box-sizing reset 的頁面（report／weekly）按鈕會從 32px 變 44px、頁首 72px（2026-11-30 Cody）。
    頁首自己帶 border-box，不靠各頁的 reset。"""
    assert ".ui-topbar,.ui-topbar *,.ui-topbar *::before,.ui-topbar *::after{box-sizing:border-box}" in SHARED_CSS


# ── 全站表格自動排序（2026-12-03 Cody：「只要有欄位都要做好排序」，選「所有表格」）──────────────
# 要關掉某張表的排序：加 data-nosort，並在這裡登記理由。沒登記就加 data-nosort → 測試會擋。
NOSORT_ALLOWED: dict = {
    # 左右並排的「增加｜減少」對照表（融資、族群大戶）：一列是兩份名單各一名，點排序會打亂另一半（2026-12-05 Cody 選 A）
    "weekly_chips_generator.py": "左右並排對照表",
    "report_styles.py": "只有樣式選擇器，替上面那種表對齊；這個檔不產生表格",
}

# weekly_chips_generator 2026-12-06 起只產每日報告裡的段落，不是獨立頁面
PAGE_GENERATORS = ("index_generator", "chips_generator", "patterns_generator", "momentum_generator",
                   "recommend_generator", "watchlist_generator", "report_generator")


def test_every_page_loads_sortable_tables_via_topbar():
    """每一頁都用 render_topbar，而它會帶上 SORTABLE_TABLE_JS——新頁面只要用共用頁首就自動有排序。"""
    import importlib
    import inspect
    from export.ui_theme import SORTABLE_TABLE_JS
    assert SORTABLE_TABLE_JS in render_topbar("x", "index.html", "2026-12-03")
    for name in PAGE_GENERATORS:
        src = inspect.getsource(importlib.import_module(f"export.{name}"))
        assert "render_topbar(" in src, f"{name} 沒用共用頁首，表格不會自動排序"


def test_nosort_only_with_registered_reason():
    from pathlib import Path
    used = sorted({p.name for p in EXPORT_DIR.glob("*.py") if "data-nosort" in p.read_text(encoding="utf-8")
                   and p.name != "ui_theme.py"})
    assert used == sorted(NOSORT_ALLOWED), f"data-nosort 要登記在 NOSORT_ALLOWED（寫理由）：{used}"


def test_sortable_cell_values_parse_like_the_pages():
    """數字欄要讀得懂頁面上的格式；族群名稱、股號＋名稱、日期是文字（用 node 跑真的 JS）。"""
    import json
    import shutil
    import subprocess
    import pytest
    from export.ui_theme import SORTABLE_TABLE_JS
    node = shutil.which("node")
    if not node:
        pytest.skip("沒有 node")
    body = SORTABLE_TABLE_JS[SORTABLE_TABLE_JS.index("function cellValue(td){"):SORTABLE_TABLE_JS.index("function headerRow")]
    cases = {"+3.2%": 3.2, "−1,234 張": -1234, "1.2 億": 1.2e8, "—": None, "持平": 0, "▲14": 14, "▼3": -3,
             "#5": 5, "0.07（A）": 0.07, "+1.18 pp": 1.18, "+0.80R": 0.8, "10.5 萬張": 105000,
             "PCB 18 檔": "pcb 18 檔", "6925 意藍": "6925 意藍", "11-30 第 3 天": "11-30 第 3 天", "12/02": "12/02"}
    script = ("var EMPTY=/^[\s—─\-–]*$/;" + body
              + f"var cases={json.dumps(list(cases), ensure_ascii=False)};"
              + "console.log(JSON.stringify(cases.map(function(c){return cellValue({dataset:{},textContent:c})})));")
    out = subprocess.run([node, "-e", script], capture_output=True, text=True, encoding="utf-8", check=True).stdout
    assert dict(zip(cases, json.loads(out))) == cases


def test_sort_button_does_not_force_nowrap():
    """表頭按鈕跟著 th 換行；nowrap 會在手機上把逆轟策略主表從 366 撐到 411 px（Debugger 2026-12-03）。"""
    assert ".ui-sort{all:unset;cursor:pointer;white-space:inherit}" in SHARED_CSS


def test_header_search_folds_variants_and_full_company_name():
    """2026-12-16 Cody：搜「凌華」找不到。實測：打異體字「淩華」或全名「凌華科技」都找不到 → 異體字折成同字、全名也算。"""
    _run_header_search("", r"""data['工業電腦']=[{stock_id:'6166',name:'凌華'},{stock_id:'2330',name:'台積電'}];
await listeners.focus();
const texts=()=>results.children.map(c=>c.textContent);
await type('凌華'); assert.deepEqual(texts(),['6166 凌華']);
await type('淩華'); assert.deepEqual(texts(),['6166 凌華']);
await type('凌華科技'); assert.deepEqual(texts(),['6166 凌華']);
await type(' 凌 華 '); assert.deepEqual(texts(),['6166 凌華']);
await type('臺積電'); assert.deepEqual(texts(),['2330 台積電']);
await type('冠西電股份有限公司'); assert.deepEqual(texts(),['2466 冠西電']);
await type('凌華電子'); assert.deepEqual(texts(),['6166 凌華']);
await type('華'); assert.deepEqual(texts(),['6166 凌華']);
await type('科技'); assert.equal(results.children.length,0);
""")


def test_header_search_full_name_rule_never_beats_direct_match():
    """2026-12-16 Debugger 🔴：「輸入以股名開頭」讓短股名搶走第一個（宏碁資訊 → 宏碁、中華電多出中華）。
    全名規則只在沒有直接命中時才用，股名長的排前面。"""
    _run_header_search("", r"""data['X']=[{stock_id:'2353',name:'宏碁'},{stock_id:'6811',name:'宏碁資訊'},
  {stock_id:'2204',name:'中華'},{stock_id:'2412',name:'中華電'}];
await listeners.focus();
const texts=()=>results.children.map(c=>c.textContent);
await type('宏碁資訊'); assert.deepEqual(texts(),['6811 宏碁資訊']);
key('Enter'); assert.equal(location.href,'chips.html#stock=6811');
await type('中華電'); assert.deepEqual(texts(),['2412 中華電']);
await type('宏碁資訊股份有限公司'); assert.deepEqual(texts(),['6811 宏碁資訊','2353 宏碁']);
await type('宏碁'); assert.deepEqual(texts(),['2353 宏碁','6811 宏碁資訊']);
""")


def test_header_search_exact_name_first():
    """打「南亞」第一個是南亞（1303），不是索引裡排在前面的南亞科。"""
    _run_header_search("", r"""data['X']=[{stock_id:'2408',name:'南亞科'},{stock_id:'1303',name:'南亞'}];
await listeners.focus();
await type('南亞'); assert.deepEqual(results.children.map(c=>c.textContent),['1303 南亞','2408 南亞科']);
""")


def test_header_search_fullwidth_and_code_plus_name():
    """2026-12-17 Cody：「查詢股票又跑掉了」搜不到。實測線上：全形數字「２３３０」（注音輸入法全形模式）、
    貼上結果文字「6166 凌華」都顯示找不到 → 全形轉半形、「代號＋股名」也算。"""
    _run_header_search("", r"""data['工業電腦']=[{stock_id:'6166',name:'凌華'},{stock_id:'2330',name:'台積電'}];
await listeners.focus();
const texts=()=>results.children.map(c=>c.textContent);
await type('２３３０'); assert.deepEqual(texts(),['2330 台積電']);
await type('６１'); assert.deepEqual(texts(),['6108 競國','6166 凌華']);
await type('6166 凌華'); assert.deepEqual(texts(),['6166 凌華']);
await type('6166凌'); assert.deepEqual(texts(),['6166 凌華']);
await type('２３３０　台積電'); assert.deepEqual(texts(),['2330 台積電']);
await type('6166 台積電'); assert.equal(results.children.length,0);
assert.equal(status.textContent,'找不到符合的股票或族群');
""")


def test_header_search_says_loading_before_index_arrives():
    """2026-12-17：首頁大，股票清單要幾秒才到；這段時間打字原本什麼都不顯示，看起來像壞了 → 顯示載入中。"""
    _run_header_search("", r"""let release; const gate=new Promise(r=>release=r);
const realFetch=global.fetch; global.fetch=async url=>{await gate; return realFetch(url);};
input.value='凌華'; const pending=listeners.input();
assert.equal(status.hidden,false); assert.equal(status.textContent,'股票清單載入中…');
data['工業電腦']=[{stock_id:'6166',name:'凌華'}];
release(); await pending;
assert.deepEqual(results.children.map(c=>c.textContent),['6166 凌華']); assert.equal(status.hidden,true);
""")


def test_header_search_quiet_while_ime_composing_and_after_escape():
    """2026-12-17 Debugger 🟡：注音組字中（「ㄌㄧㄥ」）就先跳「找不到」，Cody 看到的可能就是這個；
    載入中按 Esc、清單到了結果又跳出來；載入中刪光字提示還留著；「代號＋公司全名」找不到。"""
    _run_header_search("", r"""data['工業電腦']=[{stock_id:'6166',name:'凌華'},{stock_id:'2330',name:'台積電'}];
const texts=()=>results.children.map(c=>c.textContent);
// 載入中刪光字：提示收掉
let release; let gate=new Promise(r=>release=r);
const realFetch=global.fetch; global.fetch=async url=>{await gate; return realFetch(url);};
input.value='23'; const p1=listeners.input(); assert.equal(status.hidden,false);
input.value=''; const p2=listeners.input(); assert.equal(status.hidden,true);
// 載入中按 Esc：清單到了也不跳出來
input.value='2330'; const p3=listeners.input(); key('Escape'); assert.equal(status.hidden,true);
release(); await Promise.all([p1,p2,p3]);
assert.equal(results.hidden,true); assert.equal(status.hidden,true);
// 再打字就正常
await type('2330'); assert.deepEqual(texts(),['2330 台積電']);
// 組字中不顯示找不到，選完字（compositionend）才找
input.value='ㄌㄧㄥ'; await listeners.input({isComposing:true});
assert.equal(status.hidden,true); assert.equal(results.hidden,true);
input.value='凌'; await listeners.compositionend();
assert.deepEqual(texts(),['6166 凌華']);
// Android 鍵盤打數字也標組字中（Debugger 🟡）：沒有注音符號就照常找
input.value='2330'; await listeners.input({isComposing:true}); assert.deepEqual(texts(),['2330 台積電']);
input.value='凌華ˊ'; await listeners.input({isComposing:true}); assert.equal(results.hidden,true); assert.equal(status.hidden,true);
// 代號＋公司全名
await type('6166 凌華科技'); assert.deepEqual(texts(),['6166 凌華']);
await type('2330 台積電公司'); assert.deepEqual(texts(),['2330 台積電']);
await type('6166 台積電公司'); assert.equal(results.children.length,0);
""")


def test_header_search_explains_local_file_and_links_to_site():
    """2026-12-17 Cody：「首頁 打凌華 顯示找不到」→ 原來是直接開電腦裡的 file:///…/docs/index.html，
    Chrome 不讓本機檔案 fetch 股票清單。本機開檔時直接說明，並連到網站同一頁。"""
    _run_header_search("../", r"""mode='reject'; location.protocol='file:';
location.pathname='/C:/Users/Cody/Desktop/tw-sector-tracker/docs/reports/2026-12-17.html';
await listeners.focus();
assert.equal(status.hidden,false);
const link=status.children.find(c=>c && c.href);
assert.equal(link.href,'https://coody0111.github.io/tw-sector-tracker/reports/2026-12-17.html');
assert.match(status.children.join ? String(status.children[0]) : '', /電腦裡的檔案/);
""")


def test_site_url_matches_telegram_default():
    import re
    from pathlib import Path
    from export.ui_theme import SITE_URL
    src = Path("notifications/stock_lookup.py").read_text(encoding="utf-8")
    default = re.search(r'os\.environ\.get\("SITE_URL", "([^"]+)"\)', src).group(1)
    assert SITE_URL == default.rstrip("/") + "/"


def test_header_search_includes_emerging_and_survives_missing_emerging_list():
    """興櫃（2026-12-18 Cody：搜高明鐵找不到）：另讀 stocks/_emerging.json，結果標「興櫃」；
    興櫃清單讀不到、格式不對，上市櫃搜尋照常。"""
    _run_header_search("", r"""
const emergingList=[{stock_id:'4573',name:'高明鐵'},{stock_id:'6108',name:'不該蓋掉競國'}];
let emergingMode='ok';
global.fetch=async url=>{requests.push(url);
  if(url.endsWith('_emerging.json')){
    if(emergingMode==='reject')throw Error('offline');
    return {ok:emergingMode!=='404',json:async()=>emergingMode==='bad'?{x:1}:emergingList};}
  return {ok:true,json:async()=>data};};
await listeners.focus();
await type('高明'); assert.deepEqual(results.children.map(l=>l.textContent),['4573 高明鐵（興櫃）']);
key('Enter'); assert.equal(location.href,'chips.html#stock=4573');
await type('4573'); assert.equal(results.children[0].textContent,'4573 高明鐵（興櫃）');
await type('6108'); assert.deepEqual(results.children.map(l=>l.textContent),['6108 競國']);   // 上市櫃優先，不重複
""")
    for mode in ("reject", "404", "bad"):
        _run_header_search("", r"""
global.fetch=async url=>{requests.push(url);
  if(url.endsWith('_emerging.json')){ if('%s'==='reject')throw Error('offline');
    return {ok:'%s'!=='404',json:async()=>({x:1})};}
  return {ok:true,json:async()=>data};};
await listeners.focus();
await type('冠西'); assert.deepEqual(results.children.map(l=>l.textContent),['2466 冠西電']);
await type('高明'); assert.equal(results.children.length,0);
""" % (mode, mode))


def test_header_secondary_search_is_linked_without_duplicating_stock():
    _run_header_search("", """
data.PCB[0].secondary=['機器人/自動化'];
await type('機器人');
assert.equal(results.children.length,1);
assert.match(results.children[0].textContent,/6108 競國.*副族群.*機器人/);
assert.equal(results.children[0].href,'chips.html#stock=6108');
await type('6108');
assert.match(results.children[0].textContent,/副族群.*機器人/);
""")
