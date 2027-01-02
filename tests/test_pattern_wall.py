from datetime import date
import pandas as pd
import pytest
from bs4 import BeautifulSoup

from screener import patterns as scan
from export import patterns_generator as page


@pytest.mark.parametrize("peaks", [False, True])
def test_turns_and_neckline_from_detector(peaks):
    prices = [110]*12+[97,92,90,92,94]+[98]*20+[96,92,91,93,94,95,96,99]
    if peaks:
        prices = [190-x for x in prices]
    df = pd.DataFrame(dict(close=prices, volume=[100]*44+[210],
                           date=pd.date_range('2026-01-01', periods=45)))
    result = (scan.detect_double_top if peaks else scan.detect_double_bottom)(df)
    assert result['drawing']['lines'] == [
        [['2026-01-15', prices[14]], ['2026-02-09', prices[39]]],
        [['2026-01-15', prices[17]], ['2026-02-14', prices[17]]]]
    assert not result['drawing']['warning']


def test_old_signal_cannot_change_with_future_candles():
    prices = [110]*12+[97,92,90,92,94]+[98]*20+[96,92,91,93,94,95,96,99]
    df = pd.DataFrame(dict(close=prices+[0]*90, volume=[100]*44+[210]+[0]*90,
                           date=pd.date_range('2026-01-01', periods=135)))
    assert scan.signal_drawing(df, '雙底', '2026-02-14') == scan.detect_double_bottom(df[:45])['drawing']
    assert not scan.signal_drawing(df, '箱型整理', '2026-02-14')


def test_card_selection_controls_and_missing(tmp_path):
    row = dict(stock_id='2485',stock_name='兆赫',meta_sector='網通設備',patterns=['雙底'],
               score=2,composite_score=70,change_pct=None,vol_ratio=None,close_price=None)
    out = tmp_path/'patterns.html'
    page.generate(date(2026,12,23),[row],str(out))
    html = out.read_text(encoding='utf-8')
    doc = BeautifulSoup(html,'html.parser')
    assert not any(w in doc.select_one('#tab-overview').text for w in ['進場','停損','目標','綜合分','nan%'])
    assert doc.select_one('.pattern-card a')['href']=='chips.html#stock=2485'
    assert doc.select_one('.pattern-card strong').text=='—'
    assert '沒有證據' in doc.text and '還沒回測' in doc.text
    assert 'IntersectionObserver' in html
    assert [b.text for b in doc.select('.tab-btn')] == ['Kell 進場階段', 'Kell 觀察名單', '其他形態']
    assert '收盤資料 —' in doc.select_one('#tab-ready').text
    assert '收盤資料 —' in doc.select_one('#tab-kell').text


def test_inverse_shoulders_and_projection():
    # 左、頭、右為 90、80、91。峰值 100、102 相隔十根，延伸到第 44 根為 104.8。
    knots = {0:112, 15:90, 20:100, 25:80, 30:102, 35:91, 43:103, 44:106}
    import numpy as np
    frame = pd.DataFrame(dict(close=np.interp(range(45),list(knots),list(knots.values())),
                              volume=[100]*44+[200]))
    hit = scan.detect_inverse_hs(frame)
    assert hit["drawing"]["lines"] == [[[15,90],[25,80],[35,91]],[[20,100],[30,102],[44,104.8]]]
    assert hit["anchor"] == pytest.approx(104.8)
    assert not hit["drawing"]["warning"]


def test_missing_snapshot_and_stale_highlight(tmp_path):
    candidate = dict(stock_id="1001",stock_name="甲",meta_sector="設備",score=3,composite_score=55,
                     close_price=100,vol_ratio=1.8,change_pct=3,patterns=["雙底"])
    wall = dict(ids={"1001"},stocks={"1001":dict(vol_ratio=None,inst_streak_foreign=None)},lagging=1)
    out = tmp_path / "intraday.html"
    page.generate(date(2026,12,24),[candidate,dict(candidate,stock_id="1002")],str(out),"intraday",wall=wall)
    doc = BeautifulSoup(out.read_text(encoding="utf-8"),"html.parser")
    assert doc.select_one("main")["data-intraday"]=="1"
    assert "行情落後 1 檔" in doc.text and not doc.select('[data-id="1002"]')
    assert "量比 —" in doc.select_one(".pattern-card").get_text() and candidate["vol_ratio"]==1.8


def test_limit_flat_and_label_layout():
    import subprocess
    from export.stock_chart_js import CHART_STYLE_JS
    subprocess.run(["node","-"], check=True, input=CHART_STYLE_JS + """
const assert = require("node:assert/strict");
assert(stockUp(100,100,99));
assert(!stockUp(100,100,101));
assert(stockUp(100,100,100));
assert.equal(VOLUME_BLUE,"#4a87c6");
// 3693 的 9 個月首棒在圖內，但圖表回傳的中心略小於零。
assert.equal(chartMarkX(-0.2444444444,272),0);
assert.equal(chartMarkX(-1,272),null);
assert.equal(chartMarkX(null,272),null);
assert.equal(chartMarkX(71.2,272),71.2);
const document = {createElementNS:()=>({setAttribute(){}})};
const labels=[310,319,332,336].map(x=>({x,above:false,text:"楔形突破"}));
layoutChartLabels(labels,340);
chartLabels({append(){}},labels,160);

for (const p of labels) assert(p.tx-p.w/2>=0 && p.tx+p.w/2<=340);
assert(new Set(labels.map(p=>p.ty)).size>1);
""",text=True, encoding="utf-8")

def test_kell_timeline_uses_existing_cycle_and_plain_names():
    import subprocess
    from export.stock_chart_js import CHART_STYLE_JS
    subprocess.run(["node", "-"], check=True, text=True, encoding="utf-8", input=CHART_STYLE_JS + """
const assert = require("node:assert/strict");
const k={cycle:'2026-12-02',stages:[
 ['2026-12-01','楔形回落'],['2026-12-02','反轉延伸'],['2026-12-03','楔形突破'],
 ['2026-12-04','EMA 回抽站回'],['2026-12-04','底部突破 2'],
 ['2026-12-07','衰竭延伸'],['2026-12-08','楔形回落']],candles:[['2026-12-04','內縮 K 棒']]};
const before=JSON.stringify(k);
const {recent,extra}=kellMarks(k);
assert.deepEqual(recent.map(m=>m.text),['跌太深（反轉延伸）','整理後站回均線（楔形突破）',
 '拉回再站穩（EMA 回抽站回）','整理後突破 第 2 次（底部突破）','漲太遠（衰竭延伸）','跌破均線（楔形回落）']);
assert.deepEqual(recent.map(m=>m.plain),['跌太深','整理後站回均線','拉回再站穩','整理後突破','漲太遠','跌破均線']);
assert(recent.every(m=>m.note));
assert(!recent[1].note.includes("前高"));
assert.deepEqual(extra.map(m=>m.text),['跌破均線（楔形回落）','內縮 K 棒']);
assert.equal(extra[1].plain,'內縮 K 棒');
assert.equal(JSON.stringify(k),before);
assert.deepEqual(kellMarks(null),{recent:[],extra:[]});
const document={createElementNS:()=>({setAttribute(){}})};
for(const width of [260,520]){
  const labels=Array.from({length:46},(_,i)=>({
    text:recent[i%6].plain,above:i%3===0,x:width-2-(i%5),line:true,y:160
  }));
  const original=labels.map(p=>p.text);
  const rows=layoutChartLabels(labels,width);
  assert(rows.top>1 && rows.bottom>1);
  chartLabels({append(){}},labels,400);
  assert.deepEqual(labels.map(p=>p.text),original);
  for(const [i,p] of labels.entries()){
    assert(p.tx-p.w/2>=0 && p.tx+p.w/2<=width);
    for(const q of labels.slice(i+1))
      assert(Math.abs(p.ty-q.ty)>=18 || Math.abs(p.tx-q.tx)>=(p.w+q.w)/2);
  }
}
""")



def test_stock_timeline_shows_current_round_and_hides_extra_until_requested():
    import subprocess
    from export.stock_chart_js import STOCK_CHART_JS
    from export.stock_chips_view import CHIPS_RENDER_JS, STOCK_VIEW_JS
    js = """
const window = {addEventListener(){}};
const document = {body:{classList:{contains:()=>false}}};
const location = {hash:''};
""" + CHIPS_RENDER_JS + STOCK_CHART_JS + STOCK_VIEW_JS + """
const date='2026-12-23';
const kell={date,cycle:'2026-12-15',
  stages:[['2026-11-03','反轉延伸'],['2026-12-15','反轉延伸'],['2026-12-17','楔形突破']],
  candles:[[date,'內縮 K 棒']]};
console.log(_skvCharts({name:'甲',asof:{price:date},wk:[[]],kell}));
"""
    html = subprocess.run(["node", "-"], check=True, text=True, encoding="utf-8", input=js, capture_output=True).stdout
    doc = BeautifulSoup(html, "html.parser")
    assert doc.select_one(".skv-now strong").text == "目前：整理後站回均線 · 2026-12-17"
    assert "initialMonths:3" in STOCK_VIEW_JS
    assert "lockVisibleTimeRangeOnResize: paired && !weekly" in STOCK_CHART_JS
    assert [b["data-chart-months"] for b in doc.select(".skv-day [data-chart-months]")] == ["3","6","9","12"]
    assert "checked" not in doc.select_one("[data-kell-all]").attrs
    rows = doc.select(".skv-timeline > button")
    assert [r["data-kell-day"] for r in rows] == ["2026-12-15", "2026-12-17"]
    assert [r.b.text for r in rows] == ["跌太深（反轉延伸）", "整理後站回均線（楔形突破）"]
    assert not doc.select("[data-kell-number], .skv-timeline button span")
    assert "①" not in doc.text
    assert all(r.small.text and r["aria-pressed"] == "false" for r in rows)
    hidden = doc.select_one("[data-kell-extra][hidden]")
    assert "內縮 K 棒" in hidden.text and "2026-11-03" in hidden.text


def test_shape_lines_clipped_by_trading_bar_without_moving_original_points():
    import subprocess
    from export.pattern_wall import WALL_JS

    subprocess.run(["node", "-"], check=True, text=True, encoding="utf-8", input=WALL_JS.split("(() => {")[0]+"""
const assert = require("node:assert/strict");
const dates = Array.from({length:61},(_,i)=>new Date(Date.UTC(2026,6,27+2*i)).toISOString().slice(0,10));
const clip = (line,n=60,start=1)=>visibleShapeLine(line,dates,start,n);
for(const [a,b] of [[180,120],[120,180],[120,120],[180,150]]){
  const line=[[dates[0],a],[dates[60],b]];
  const saved=JSON.stringify(line);
  assert.deepEqual(clip(line),[[0,a+(b-a)/60],[59,b]]);
  assert.deepEqual(clip(line,61,0),[[0,a],[60,b]]);
  assert.deepEqual(clip(line,60,0),[[0,a],[59,a+(b-a)*59/60]]);
  assert.deepEqual(clip(line,59,1),[[0,a+(b-a)/60],[58,a+(b-a)*59/60]]);
  assert.equal(JSON.stringify(line),saved);
}
assert.deepEqual(clip([[dates[0],10],[dates[3],16],[dates[6],10]]),[[0,12],[2,16],[5,10]]);
assert.deepEqual(clip([[dates[0],10],[dates[1],20]]),[]);
assert.deepEqual(clip([[dates[0],10],[dates[2],20]],58,3),[]);
""")


def test_card_notes_adverse_closes_as_plain_fact():
    from export.pattern_wall import card

    def html(**extra):
        return card({"stock_id": "9999", "signals": [{"pattern": "雙底", "date": "2026-12-28", "days": 2, **extra}]})
    assert "D+2 · 已 1 天跌破關鍵價</small>" in html(adverse=1, bearish=False)
    assert "D+2 · 已 1 天站上關鍵價</small>" in html(adverse=1, bearish=True)
    assert "關鍵價" not in html(adverse=0, bearish=False) and "關鍵價" not in html()


def test_card_numbers_sit_under_their_labels():
    """2026-12-31 Cody 選 A：四個數字一排，標題在上、數字在下；缺值「—」、0 日不上色。"""
    from export.pattern_wall import card
    row = dict(stock_id="2485", stock_name="兆赫", vol_ratio=2.84, inst_streak_foreign=3, inst_streak_trust=-12)
    def cells(**changes):
        spans = BeautifulSoup(card(dict(row, **changes)), "html.parser").select(".wall-data > span")
        assert all(len(s.select("b")) == 1 for s in spans)
        return [(s.contents[0].strip(), s.b.get_text()) for s in spans], [str(s.b) for s in spans]
    text, html = cells()
    assert text == [("量比", "2.8×"), ("外資", "+3 日"), ("投信", "-12 日"), ("大戶週變化", "—")]
    assert "--ui-up" in html[1] and "--ui-down" in html[2]
    text, html = cells(inst_streak_foreign=0, inst_streak_trust=None)
    assert text[1:3] == [("外資", "0 日"), ("投信", "—")]
    assert "color" not in html[1] + html[2]


def test_card_draws_only_the_newest_shape():
    """一檔好幾個形態全畫在一起看不懂（2026-12-28 Cody）。"""
    import json
    from export.pattern_wall import card
    def signal(name, day, n, lines=True):
        return dict(pattern=name, date=day, days=n, drawing=dict(lines=[[[day, 1]], [[day, 2]]], warning="") if lines else None)
    node = BeautifulSoup(card(dict(stock_id="1", signals=[signal("VCP突破", "2026-12-30", 0, False), signal("雙底", "2026-12-29", 1),
                                                          signal("頭肩底", "2026-12-20", 7)])), "html.parser")
    art = node.select_one("article")
    assert art["data-shape"] == "雙底" and json.loads(art["data-lines"]) == [[["2026-12-29", 1]], [["2026-12-29", 2]]]
    assert "圖上只畫雙底這一個" in node.text and "頭肩底" in node.text
    one = BeautifulSoup(card(dict(stock_id="1", signals=[signal("雙底", "2026-12-29", 1)])), "html.parser")
    assert "圖上只畫" not in one.text


def test_side_labels_keep_gap_and_stay_inside():
    import subprocess
    from export.pattern_wall import WALL_JS
    subprocess.run(["node", "-"], check=True, text=True, encoding="utf-8", input=WALL_JS.split("(() => {")[0] + """
const assert = require("node:assert/strict");
for(const ys of [[100,100,100,100],[190,195,196,196],[5,6,7],[20,60,150]]){
  const got=spreadLabels(ys.map(y=>({y})),12,196,14).map(p=>p.ty);
  assert(got.every((v,i)=>v>=12 && v<=196 && (!i || v-got[i-1]>=14)), JSON.stringify(got));
}
assert.deepEqual(spreadLabels([{y:60},{y:20}],12,196,14).map(p=>p.ty),[20,60]);
assert.equal(wallPrice(1200),'1200');
assert.equal(wallPrice(25.5),'25.5');
assert.equal(wallPrice(100),'100');
""")


def test_old_tab_links_still_have_a_target(tmp_path):
    out = tmp_path / "patterns.html"
    page.generate(date(2026, 12, 30), [], str(out))
    doc = BeautifulSoup(out.read_text(encoding="utf-8"), "html.parser")
    assert [d["id"] for d in doc.select("#tab-overview details.pattern-group")] == ["tab-screener", "tab-patterns", "tab-meta", "tab-avoid"]
    assert doc.select_one("#tab-kell.tab-panel") and doc.select_one("#tab-overview.tab-panel")
