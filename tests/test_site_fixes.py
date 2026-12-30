"""12-19 Q37～Q43。檢查實際產生的頁面及存檔。"""
from datetime import date
import json
import re
import subprocess

from bs4 import BeautifulSoup
import pytest

from export import patterns_generator as patterns

DAY = date(2026, 12, 17)
ROW = dict(stock_id="2464", stock_name="盟立", exchange="TWSE", meta_sector="設備",
           close_price=198.5, change_pct=2.1, vol_ratio=2.3, score=2, composite_score=51,
           patterns=["雙底"], inst_streak_foreign=2, inst_streak_trust=-1)


def pattern_page(tmp_path, rows=None, mode="close"):
    path = tmp_path / "patterns.html"
    patterns.generate(DAY, rows if rows is not None else [ROW], str(path), data_mode=mode)
    return BeautifulSoup(path.read_text(encoding="utf-8"), "html.parser")


@pytest.mark.parametrize("mode", ["intraday", "close"])
def test_meta_expands_inside_each_panel(tmp_path, mode):
    soup = pattern_page(tmp_path, mode=mode)
    ids = [node["id"] for node in soup.select("[id]")]
    assert len(ids) == len(set(ids))
    for panel in ("tab-overview", "tab-meta"):
        root = soup.find(id=panel)
        button = root.select_one("button[aria-controls]")
        assert button and button["aria-expanded"] == "false"
        target = root.find(id=button["aria-controls"])
        assert target and "2464" in target.text and target.has_attr("hidden")


def test_patterns_meta_filter_covers_both_bodies_and_labels_global_totals(tmp_path):
    rows = [ROW, dict(ROW, stock_id="8076", exchange="TPEx")]
    soup = pattern_page(tmp_path, rows)
    assert "網站股票池" in soup.select_one(".ui-page-summary").text
    for panel in ("tab-overview", "tab-meta"):
        body = soup.find(id=panel).find(id=re.compile("^mh-"))
        assert [r["data-exchange"] for r in body.select("tbody tr")] == ["TWSE", "TPEx"]


@pytest.mark.parametrize("fields,expected", [
    ({}, "—"), ({"gap_direction": None, "gap_pct": None}, "0"),
    ({"gap_direction": "up", "gap_pct": 3.25}, "1"),
])
def test_gap_summary_distinguishes_unwired_and_empty(tmp_path, fields, expected):
    summary = pattern_page(tmp_path, [dict(ROW, **fields)]).select(".ui-summary-item")[2]
    assert summary.select_one(".ui-summary-value").text == expected
    assert ("接入資料後顯示" in summary.text) == (expected == "—")


def test_prices_match_on_cards_meta_and_tables(tmp_path):
    from export import chips_generator as chips, recommend_generator as rec

    for price, expected in [(198.5, "198.5"), (19.25, "19.25"), (1000.125, "1,000.125"), (100.0, "100")]:
        soup = pattern_page(tmp_path, [dict(ROW, close_price=price)])
        assert soup.select_one("#tab-meta tbody td:nth-child(3)").text == expected
        assert soup.select_one(".pattern-card strong").text == expected
        assert BeautifulSoup(chips._price_cell(price, None), "html.parser").text == expected
        assert rec._price(price) == expected


def test_client_prices_preserve_decimals():
    from export.formatting import PRICE_JS
    code = PRICE_JS + "console.log(JSON.stringify([198.50, 19.25, 1234.125, 0, null, NaN].map(fmtPrice)))"
    assert json.loads(subprocess.check_output(["node", "-e", code])) == [
        "198.5", "19.25", "1,234.125", "0", "—", "—"]


def test_holder_filter_counts_cards_and_distinct_stocks(tmp_path):
    from export.chips_generator import generate
    path = tmp_path / "chips.html"
    generate(DAY, {}, {"chips_date": "2026-12-17"}, output_path=str(path))
    js = path.read_text(encoding="utf-8").split("function applyFilters(){")[-1].split(
        "document.querySelectorAll('.exch-btn')")[0]
    harness = """
    const EXCH={a:'TWSE',b:'TPEx'}, mobileMedia={matches:true}, result={};
    const cards=['a','b','a'].map(id=>({querySelector:()=>({textContent:id})}));
    const list=selector=>selector==='.holder-card'?cards:[];
    const panel={id:'tab-holder',querySelectorAll:list};
    const document={querySelectorAll:list,querySelector:()=>panel,getElementById:()=>result};
    for(const activeExchange of ['','TPEx','TWSE']){
      function applyFilters(){
    """ + js + """
      applyFilters();
      console.log(JSON.stringify([cards.map(c=>!!c.hidden),result.textContent]));
    }
    """
    states = [json.loads(x) for x in subprocess.check_output(["node", "-e", harness]).splitlines()]
    for (hidden, label), mask, n, unique in zip(states, [[False]*3,[True,False,True],[False,True,False]],
                                                [3,1,2], [2,1,1]):
        assert hidden == mask
        assert f"{n} 張卡片" in label and f"{unique} 檔" in label


def test_margin_actual_cutoffs_survive_query_to_table(tmp_path):
    import duckdb
    import pandas as pd
    from processors.performance import get_margin_divergence, get_stock_chips_ranking
    from export.chips_generator import generate
    db = str(tmp_path / "m.db")
    with duckdb.connect(db) as c:
        c.execute("create table institutional (stock_id varchar,date date,foreign_net int,trust_net int)")
        c.execute("insert into institutional values ('2464','2026-12-17',1000,2000)")
        c.execute("create table margin (stock_id varchar,date date,margin_balance int,margin_change int)")
        c.execute("insert into margin values ('2464','2026-12-15',2000,0), ('2464','2026-12-16',2300,300)")
        c.execute("create table daily_prices (stock_id varchar,date date,close double,change_pct double,volume int)")
        c.execute("insert into daily_prices values ('2464','2026-12-15',220,0,5000),"
                  " ('2464','2026-12-16',198.5,-9.77,5000), ('2464','2026-12-17',201,1.26,5000)")
    u = pd.DataFrame([ROW])
    ranks = get_stock_chips_ranking(u, db_path=db)
    div = get_margin_divergence(u, db_path=db)
    assert ranks["margin_alerts"][0]["close"] == 201
    assert div["bearish"][0]["close"] == 198.5
    path = tmp_path / "chips.html"
    generate(DAY, {}, ranks, margin_divergence=div, output_path=str(path))
    tables = BeautifulSoup(path.read_text(encoding="utf-8"), "html.parser").select("#tab-margin table")
    assert len(tables) == 2
    for table, p in zip(tables, ["12/16", "12/17"]):
        assert "行情日 " + p in table.caption.text and "融資日 12/16" in table.caption.text


def test_watchlist_displays_last_valid_quote_before_missing_day_returns(tmp_path, monkeypatch):
    import duckdb
    import pandas as pd
    from screener import database
    from export import watchlist_generator as watch

    path = tmp_path / "input.db"
    with duckdb.connect(str(path)) as c:
        c.execute("CREATE TABLE daily_prices AS SELECT '5371' stock_id, "
                  "date '2026-08-16' + i::int AS date, 100+i AS close FROM range(6) AS t(i)")
    monkeypatch.setattr(database, "get_conn", lambda: duckdb.connect(str(path), read_only=True))
    rolling = database.get_rolling_returns()
    out = tmp_path / "watchlist.html"
    watch.generate(DAY, pd.DataFrame([dict(ROW, stock_id="5371")]), pd.DataFrame(),
                   rolling_returns=rolling, output_path=str(out))
    html = out.read_text(encoding="utf-8")
    row = json.loads(re.search(r"const MARKET_DATA = (.*);", html)[1])["5371"]
    assert row["data_status"] == "no-data" and row["roll5"] == 5
    assert row["last_price_date"] == "2026-08-21"
    assert html.index("最後行情日") < html.index("metric('近5日'")


def test_row_keyboard_only_opens_from_row_and_modal_returns_focus(tmp_path):
    from tests.test_visual_rules import homepage
    html = homepage.__wrapped__(tmp_path)
    row = html.split('function renderStockListItem(s)')[1].split('function ')[0]
    handler = re.search(r'onkeydown="([^"]+)"', row)[1].replace("${sid}", "2330")
    program = """
    let opened=[], prevented=0;
    function openStockCard(sid) {opened.push(sid)}
    const onkey = function(event) {""" + handler + """};
    const tr={};
    for (const target of [{},tr]){
      for(const key of ['Enter',' '])onkey.call(tr,{target,currentTarget:tr,key,preventDefault(){prevented++}});
      console.log(JSON.stringify([opened,prevented]));
    }
    """
    out = subprocess.check_output(["node", "-e", program]).splitlines()
    assert [json.loads(s) for s in out] == [[[],0],[["2330","2330"],2]]
    dialog = html.split("function openStockCard(")[1].split("let _panelStocks")[0]
    assert ".showModal()" in dialog and ".close()" in dialog and ".focus(" in dialog
    assert "returnFocus.focus(" in dialog and "e.shiftKey?last:first" in dialog


def test_mobile_sticky_stock_identity_in_live_and_refreshed_styles(tmp_path):
    from export import chips_generator, report_styles
    path = tmp_path / "chips.html"
    chips_generator.generate(DAY, {}, {"chips_date":"2026-12-17"}, output_path=str(path))
    for css, selector in [(path.read_text(encoding="utf-8"), ".ct-stock"), (report_styles.PAGE_CSS, ".rp")]:
        assert re.search(re.escape(selector) + r" [^{}]+\{[^}]*position:sticky;left:0", css)


def test_pattern_scores_and_fixed_assumptions(tmp_path):
    page = pattern_page(tmp_path, [ROW, dict(ROW, stock_id='2345', score=1, composite_score=55)])
    assert len(page.select("#tab-screener .pattern-card")) == 2
    assert not page.select(".pattern-score")
    assert not any(w in page.get_text() for w in ("綜合分", "R:", "進場", "停損", "目標", "2R"))
    for s in ["沒有證據", "還沒回測", "2026H1", "未分級"]:
        assert s in page.get_text()


def test_chips_audits_describe_original_sample(tmp_path):
    from export import chips_generator
    out = tmp_path / 'chips.html'
    chips_generator.generate(DAY, {'測試':{'foreign_net_today':1}}, {}, output_path=str(out))
    soup = BeautifulSoup(out.read_text(encoding='utf-8'), 'html.parser')
    for tab in soup.select('[id^="tab-btn-"]'):
        panel = soup.find(id=tab['aria-controls']).get_text()
        assert '未分級' in panel and '2026' in panel
    assert '2026 年 5～7 月' in soup.find(id="tab-insider").get_text()
    assert '未分級' in soup.find(id='tab-btn-margin').get_text()


def test_comparisons_keep_numbers_and_disclose_grades():
    from export import recommend_generator as rec, momentum_generator as mom
    for s in [rec._streak_section([]), rec._leaders_section({}), mom._positions_html({}, {}, {})]:
        assert "未分級" in s and ("20 日" in s or "60 天" in s)



def test_financing_units_and_sort_key(tmp_path):
    from export import chips_generator as chips
    rows = [dict(ROW, foreign_streak=2, trust_streak=2, foreign_net=806, trust_net=-990, total_net=1010)]
    soup = BeautifulSoup(chips._inst_strong_table(rows), "html.parser")
    for value in ["三大合計", "外資＋投信占量", "+806 股", "-990 股", "+1張"]:
        assert value in soup.text
    out = tmp_path / "chips.html"
    chips.generate(DAY, {}, {"chips_date":"2026-12-17"}, output_path=str(out))
    js = re.search(r"function sortValue\(text\).*?return value;\s*}", out.read_text(encoding="utf-8"), re.S)[0]
    keys = subprocess.check_output(["node", "-e", js + """
    console.log(JSON.stringify(['+806 股','+1張','-990 股','+1.2萬張'].map(sortValue)))"""])
    assert json.loads(keys) == [.806, 1, -.99, 12000]


def test_daily_size_frozen_while_recommendation_is_live():
    from tests.test_daily_report import _card, _payload, CHIPS, build_report, render, render_recommend
    r = build_report(_payload(new=[{"cards":[dict(_card(), close=151.5)]}]), CHIPS)
    html = render(r, [r["date"]])
    assert '當日試算（本金 1,000,000 元、停損 6%）' in html and '9%' in html
    assert 'tw-recommend-capital-v1' not in html and 'class="r shares">733<' in html
    assert 'tw-recommend-capital-v1' in render_recommend(_payload())


@pytest.mark.parametrize("has_inputs,variant,keep", [
    (True, "original", True), (False, "original", False),
    (False, "no_script", False), (True, "no_script", False),
    (True, "spaced", True), (False, "spaced", False), (True, "wrong_rate", False),
    (True, "space_chain", True), (True, "line_chain", True),
    (False, "line_chain", False), (True, "split_calls", True),
])
def test_old_reports_freeze_once_even_with_current_header(tmp_path, has_inputs, variant, keep):
    from export import page_shell
    from tests.test_daily_report import _payload, CHIPS, build_report, render
    report = build_report(_payload(), CHIPS)
    html = render(report, [report["date"]], base="../")
    old = """<div class="tw"><table><tr data-close="151.5"><th scope="row">3029</th><td class="r shares">1,100</td></tr></table></div>"""
    if has_inputs:
        old += '<p class="note">股數用你在個股推薦頁輸入的總資金計算（未輸入時用 1,000,000 元），以收盤價估算。停損請用實際買進價 × 0.94。</p>'
    js = """var cap=null;try{cap=parseFloat(String(localStorage.getItem("tw-recommend-capital-v1")).replace(/,/g,''))}catch(e){}
if(cap>0)document.querySelectorAll('tr[data-close]').forEach(function(tr){var s=Math.floor(cap*0.01/(parseFloat(tr.dataset.close)*0.06));tr.querySelector('.shares').textContent=s.toLocaleString()});"""
    if variant == "no_script":
        js = ""
    elif variant == "spaced":
        js = js.replace("if(cap>0)document", "if (cap>0) document")
    elif variant == "space_chain":
        js = js.replace(").forEach", ") .forEach")
    elif variant == "line_chain":
        js = js.replace(").forEach", ")\n  .forEach")
    elif variant == "split_calls":
        js = js.replace("localStorage.getItem(", "localStorage\n  .getItem (")
        js = js.replace("document.querySelectorAll(", "document\n  .querySelectorAll (")
        js = js.replace(".forEach(", ".forEach (")
    elif variant == "wrong_rate":
        js = js.replace("*0.06", "*0.08")
    old += '<h3>有效中</h3>'
    folder = tmp_path / 'reports'
    folder.mkdir()
    path = folder / '2026-10-30.html'
    path.write_text(html.replace("</main>",old+"</main>").replace("})();\n</script>",js+"\n})();\n</script>"), encoding="utf-8")
    assert page_shell.refresh_pages(tmp_path) == ([path], [])
    fixed = path.read_text(encoding="utf-8")
    assert 'tw-recommend-capital-v1' not in fixed
    assert 'if(cap>0)' not in fixed and 'cap*0.01' not in fixed
    assert 'reports/index.json' in fixed and '<base href="../">' in fixed
    if keep:
        assert '當日試算（本金 1,000,000 元、停損 6%）' in fixed and '>1,100</td>' in fixed
    else:
        assert '無法還原' in fixed and '>1,100</td>' not in fixed
        assert fixed.index("無法還原") < fixed.index("<h3>有效中</h3>")
    assert page_shell.refresh_pages(tmp_path) == ([], [])
    assert path.read_text(encoding="utf-8") == fixed


def test_dates_for_report_recommend_weekly_and_price_source(tmp_path):
    from tests.test_daily_report import _payload, CHIPS, build_report, render, render_recommend
    from export.weekly_chips_generator import legacy_section
    from tests.test_visual_rules import homepage
    for day, today, opening in [('2026-12-17', '12/17', '明天（12/18）'), ('2026-12-18','12/18','次一交易日（12/21）')]:
        p = _payload(trade_date=day)
        daily = render(build_report(p, CHIPS), [day])
        rec = render_recommend(p)
        assert f"今日（{today}）新訊號" in rec and opening+"開盤" in rec
        assert f"今天（{today}）沒有新訊號" in daily and opening[-7:] in daily
        assert day in BeautifulSoup(legacy_section(day),'html.parser').h2.text
    html = homepage.__wrapped__(tmp_path)
    assert "還原價截至" in html and "原始價截至" not in html   # 12/30 起近 N 日漲跌用還原收盤
    assert 'id="drawerTableDates">漲幅 12/04・量能算到 —（近 N 日漲幅用還原價）' in html


def test_heat_uses_quote_date_independent_of_heat_and_patch(tmp_path):
    from export import heat_section as hx
    heat = {"date":"2026-12-16","sectors":[{"sector":"設備","score":38}]}
    path = tmp_path / 'index.html'
    for intraday in (False, True):
        html = hx.render_section(heat, is_intraday=intraday, quote_date=DAY.isoformat())
        assert "漲幅 12/17・量能算到 —" in html and "熱度 12/16" in html
    path.write_text('<title>族群總覽 2026-12-17</title>'+ "const DATA_MODE = 'intraday';" + html, encoding='utf-8')
    assert hx.patch_index(heat, str(path))
    assert "漲幅 12/17・量能算到 —" in path.read_text(encoding='utf-8')


def test_missing_or_older_quote_does_not_claim_current_price(tmp_path):
    import pandas as pd
    from export import watchlist_generator as watch
    universe = pd.DataFrame([ROW])
    for price in [dict(date="2026-12-17", close=float('nan')), dict(date="2026-12-16", close=198.5)]:
        out = tmp_path / "watch.html"
        watch.generate(DAY, universe, pd.DataFrame([dict(stock_id='2464',**price)]),
                       rolling_returns={'2464':{10:1.3,'last_price_date':'2026-12-16'}}, output_path=str(out))
        row = json.loads(re.search("const MARKET_DATA = (.*);",out.read_text(encoding='utf-8'))[1])['2464']
        assert row['data_status'] == 'no-data' and row['close'] is None
        assert row['roll10'] == 1.3 and row['last_price_date'] == '2026-12-16'


def test_price_basis_and_date_are_visible_by_the_numbers(tmp_path):
    from export import recommend_generator, chips_generator
    from tests.test_visual_rules import homepage
    assert '今日（12/17）族群型態熱區' in pattern_page(tmp_path).text
    assert '今日（12/04）漲跌' in homepage.__wrapped__(tmp_path)
    assert '還原價' in recommend_generator._leaders_section({})
    divergence = chips_generator._margin_divergence_table([dict(ROW, margin_pct=4,price_pct=-8,days=10)], "bearish")
    assert '漲跌幅用還原價' in divergence and '原始價' not in divergence


def test_shareholder_table_labels_returns_as_adjusted():
    """近 N 日漲跌 2026-12-30 起由 get_rolling_returns 用還原收盤算，欄名不可再寫原始價。"""
    import inspect
    from export import chips_generator
    source = inspect.getsource(chips_generator)
    for n in (5, 7, 10, 14):
        assert f"近{n}日（還原價）" in source and f"近{n}日（原始價）" not in source
