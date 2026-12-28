"""我的研究「持股檢查」（規格 §13）：用 node 跑實際的 JS。持股全是假的。"""
import json
import shutil
import subprocess

import pytest

import export.stock_chips_view as v
from export.kell_holdings_view import HOLDINGS_HTML, HOLDINGS_PAGE_JS
from export.kell_plan_view import KELL_PLAN_JS
from export.macd_js import MACD_JS
from recommend.ticks import round_tick, tick_down

DAYS = ["2026-12-%02d" % d for d in (14, 15, 16, 17, 18, 21, 22, 23)]
LATEST = {"tw": "2026-12-23", "esb": "2026-12-23"}


def run(body, *args):
    node = shutil.which("node")
    if not node:
        pytest.skip("沒有 node")
    code = (v.CHIPS_RENDER_JS + MACD_JS + KELL_PLAN_JS + "\nconst a=JSON.parse(process.argv[1]);"
            + "(async()=>{" + body + "})().then(x=>process.stdout.write(JSON.stringify(x)));")
    r = subprocess.run([node, "-e", code, json.dumps(args)], capture_output=True, text=True, encoding="utf-8")
    assert r.returncode == 0, r.stderr[-1500:]
    return json.loads(r.stdout)


def stock(lows=None, close=100., ema=(98, 96), events=(), cap=15, total_cap=100, ext="符合", **kw):
    lows = lows or [99.] * 8
    bars = [[d, 100, 101, low, close, 10] for d, low in zip(DAYS, lows)]
    return {"stock_id": "9001", "name": "假甲", "close": close, "asof": {"price": DAYS[-1]}, "ohlcv": bars, "events": list(events),
            "kell": {"date": DAYS[-1], "ema": [list(ema)], "plan": {"cap": cap, "total_cap": total_cap, "items": [["延伸", ext, "測試"]]}}, **kw}


def row(**kw):
    return {"id": "9001", "cost": 90, "shares": 100, "stop": 95, "stopDay": DAYS[3], "asof": DAYS[3], **kw}


def ev(r, p, latest=LATEST):
    return run("return khEval(...a)", r, p, latest)


# --- 停損 ---
def test_set_day_low_is_ignored_next_day_counts_and_equal_is_a_touch():
    assert ev(row(), stock([99, 99, 99, 90, 99, 99, 99, 99]))["hit"] is None
    assert ev(row(), stock([99, 99, 99, 99, 95, 99, 99, 99]))["hit"] == DAYS[4]      # 等於停損就算，漲回仍保留
    assert ev(row(), stock([99, 99, 99, 99, 95.1, 99, 99, 99]))["hit"] is None


def test_handled_clears_until_next_touch():
    p = stock([99, 99, 99, 99, 94, 99, 99, 99])
    assert ev(row(handled=DAYS[-1]), p)["hit"] is None
    e = ev(row(handled=DAYS[-1]), stock(close=94.))                                  # 現價還在停損下，按過也不放行
    assert (e["hit"], e["under"]) == (DAYS[-1], True)
    assert ev(row(handled=DAYS[-1]), stock(close=95.))["under"]                      # 剛好等於停損也算
    assert not ev(row(handled=DAYS[-1]), stock(close=95.1))["under"]
    assert ev(row(handled=DAYS[-2]), stock([99] * 7 + [94]))["hit"] == DAYS[-1]
    assert ev(row(hit=DAYS[4]), stock())["hit"] == DAYS[4]                           # 存過的不會因漲回消失


def test_stop_above_price_and_above_cost():
    e = ev(row(stop=105, stopDay=DAYS[-1], asof=DAYS[-1]), stock())
    assert e["hit"] == DAYS[-1] and e["risk"] == 0
    e = ev(row(stop=95, cost=90), stock())
    assert e["result"] == 500 and e["risk"] == 500 and e["distance"] == pytest.approx(.05)
    assert ev(row(stop=95, cost=97, shares=1), stock())["result"] == -2


# --- 除權息 ---
EX = [DAYS[5], "除", "除權息", 100, 90, 90]


def test_event_stops_judging_until_confirmed():
    p = stock([99, 99, 99, 99, 99, 86, 87, 88], close=89., events=[EX])
    e = ev(row(), p)
    assert e["hit"] is None and e["value"] is None and e["risk"] is None and e["suggest"] == 85.5 and "確認" in e["why"]
    assert ev(row(asof=DAYS[5], stopDay=DAYS[5], stop=85.5), p)["suggest"] is None   # 確認過
    assert ev(row(), stock([99, 99, 99, 99, 95, 86, 87, 88], close=89., events=[EX]))["hit"] == DAYS[4]   # 除息前就碰到
    assert ev(row(), stock(events=[[DAYS[3], *EX[1:]]]))["why"] == ""                # 設定日當天的事件不算
    assert ev(row(), stock(events=[[DAYS[5], "減", "減資", None, 110, None]]))["suggest"] == 104.5         # 前收缺：用前一根收盤
    assert ev(row(), stock(adj_missing=True))["value"] is None


def test_confirm_keeps_touch_found_after_the_event():
    p = stock([99, 99, 99, 99, 99, 85.5, 87, 88], close=89., events=[EX])
    r = run("return khApply(a[0],{cost:81,shares:100,stop:85.5},khEval(a[0],a[1],a[2]),a[1])", row(), p, LATEST)
    assert r["hit"] == DAYS[5] and r["asof"] == r["stopDay"] == DAYS[-1]
    r = run("return khApply(a[0],{cost:81,shares:100,stop:84},khEval(a[0],a[1],a[2]),a[1])", row(), p, LATEST)
    assert r["hit"] is None and r["stop"] == 84                                      # 改成別的停損，從今天重算


def test_apply_keeps_stop_day_when_only_shares_change():
    r = run("return khApply(a[0],{cost:90,shares:50,stop:95},khEval(a[0],a[1],a[2]),a[1])", row(hit=DAYS[4]), stock(), LATEST)
    assert (r["stopDay"], r["hit"], r["shares"]) == (DAYS[3], DAYS[4], 50)
    r = run("return khApply(a[0],{cost:90,shares:50,stop:95},khEval(a[0],null,a[1]),null)", row(), LATEST)
    assert r["asof"] == DAYS[3]                                                      # 讀不到資料時不能把除權息當成看過


def test_ticks_match_python():
    prices = [9.99, 10, 10.02, 49.95, 50, 50.1, 99.9, 100, 100.3, 499.5, 500, 501, 999, 1000, 1005, 1234, .01, 37.43]
    assert run("return a[0].map(khTickDown)", prices) == [tick_down(p) for p in prices]
    assert run("return a[0].map(khTickFloor)", prices) == [round_tick(p, False) for p in prices]


# --- 狀態與參考價 ---
def flags(r, p, total=None):
    return run("const e=khEval(a[0],a[1],a[2]);return khFlags(e,a[3])", r, p, LATEST, total)


def test_flag_order():
    p = stock([99] * 7 + [80], close=85., ext="不符合")
    assert [f[0] for f in flags(row(), p, 10_000)] == ["已碰停損", "跌破均線", "太重", "漲太遠"]
    assert [f[0] for f in flags(row(stop=None), p, 10_000)] == ["還沒設停損", "跌破均線", "太重", "漲太遠"]
    heavy = next(f for f in flags(row(), stock(), 20_000) if f[0] == "太重")
    assert "50.0%" in heavy[1] and "減 70 股" in heavy[1]                            # 20,000×15%÷100＝30 股
    assert [f[0] for f in flags(row(), stock(), 100_000)] == []
    assert [f[0] for f in flags(row(), stock(), None)] == []                         # 沒現金不判斷太重
    assert flags(row(), stock(kell=None), 100_000)[0][0] == "資料不足"


def test_reference_stops_are_one_tick_down_and_below_price():
    p = stock([90, 91, 92, 93, 94, 95, 96, 99.5], ema=(99.5, 101))
    p["ohlcv"] = [["2026-11-%02d" % (i + 1), 1, 1, 80, 100, 1] for i in range(12)] + p["ohlcv"]
    refs = run("return khRefs(khEval(a[0],a[1],a[2]),a[1])", row(stop=None), p, LATEST)
    assert [(r["name"], r["stop"]) for r in refs] == [("10 日 EMA", 99.4), ("近 5 日低點", 92.9), ("近 20 日低點", 79.9)]
    assert refs[0]["near"] and not refs[1]["near"] and refs[1]["risk"] == pytest.approx(710)


def test_reference_low_is_converted_across_event():
    p = stock([99, 99, 99, 95, 99, 89, 89, 89], close=90., events=[EX])
    refs = run("return khRefs(khEval(a[0],a[1],a[2]),a[1])", row(stop=None, stopDay=None, asof=DAYS[-1]), p, LATEST)
    assert next(r for r in refs if r["name"] == "近 5 日低點")["stop"] == 85.4           # 95×0.9＝85.5 再往下一檔


def test_emerging_uses_average_and_low_only():
    p = {"name": "假興", "market": "emerging", "close": 20., "asof": {"price": DAYS[-1]}, "avg": [[d, 21, 19, 20, 5] for d in DAYS]}
    e = ev(row(stop=19, cost=18), p)
    assert e["hit"] == DAYS[4] and e["price"] == 20
    got = flags(row(stop=15, cost=18), p, 1e6)
    assert [f[0] for f in got] == ["興櫃"] and "沒有漲跌停限制" in got[0][1]


# --- 缺資料與合計 ---
def totals(rows, payloads, cash="100000"):
    return run("return khTotals(a[0].map((r,i)=>khEval(r,a[1][i],a[3])),a[2])", rows, payloads, {"cash": cash}, LATEST)


def test_totals():
    t = totals([row(), row(id="9002", stop=80)], [stock(total_cap=30), stock(total_cap=30)])
    assert (t["value"], t["total"], t["risk"], t["totalCap"]) == (20_000, 120_000, 2_500, 30) and t["block"] == ""


@pytest.mark.parametrize("r,p,word", [
    (row(id="9002", stop=None), stock(), "9002"), (row(id="9002"), None, "9002"),
    (row(id="9002"), stock(asof={"price": DAYS[-2]}), "9002")])
def test_one_missing_makes_total_dash(r, p, word):
    t = totals([row(), r], [stock(), p])
    assert t["risk"] is None and t["block"] and word in t["riskWhy"]
    if r["stop"]:
        assert t["value"] is None and t["total"] is None


@pytest.mark.parametrize("cash", ["", "0,25", "abc"])
def test_blank_or_bad_cash_is_not_zero(cash):
    t = totals([row()], [stock()], cash)
    assert t["total"] is None and t["value"] == 10_000 and t["block"]
    assert totals([row()], [stock()], "0")["total"] == 10_000


def test_touched_position_counts_zero_and_blocks():
    t = totals([row(stop=105)], [stock()])
    assert t["risk"] == 0 and t["hits"] == ["9001"] and "先處理手上的持股" in t["block"]


def test_manual_price_at_or_under_stop_is_a_touch_and_expires():
    for price, touched in ((90, True), (95, True), (95.1, False)):                   # Cody 2026-12-28：手填價也比照 R1
        for handled in (None, DAYS[-1]):
            e = ev(row(price=price, priceDay=DAYS[-1], handled=handled), None)
            assert e["manual"] and e["value"] == price * 100 and (e["under"], e["hit"]) == (touched, DAYS[-1] if touched else None)
    assert ev(row(price=99, priceDay=DAYS[-1], hit=DAYS[4]), None)["hit"] == DAYS[4]  # 漲回仍保留，等「已處理」
    assert ev(row(stop=None, price=90, priceDay=DAYS[-1]), None)["hit"] is None
    got = flags(row(price=90, priceDay=DAYS[-1]), None)
    assert [f[0] for f in got] == ["已碰停損", "手填"] and "看不到盤中最低價" in got[1][1]
    r = n1([row(id="0050", cost=100, shares=1000, price=90, priceDay=DAYS[-1])], cash="7,654,321")
    assert "0050 已碰停損" in r["out"] and "風險試算" not in r["out"]
    assert ev(row(price=90, priceDay=DAYS[-2]), None)["value"] is None
    assert ev(row(price=90, priceDay=DAYS[-1]), stock())["price"] == 100             # 有資料就不用手填


# --- 儲存 ---
def test_parse_rejects_broken_or_other_versions():
    ok = {"v": 1, "cash": "1,000", "rows": [row()], "sold": [{"d": DAYS[0], "pnl": -5}]}
    bad = [{**ok, "v": 2}, {**ok, "rows": [row(), row()]}, {**ok, "rows": [row(shares=0)]}, {**ok, "rows": [row(shares=1.5)]},
           {**ok, "rows": [row(cost="90")]}, {**ok, "rows": [row(id="<b>")]}, {**ok, "rows": [row(stopDay=None)]}, {**ok, "sold": None},
           {**ok, "rows": [row(stopDay="昨天")]}, {**ok, "cash": 5}, [], None]
    got = run("return a[0].map(x=>khParse(JSON.stringify(x))).concat([khParse('{壞'),khParse('')])", [ok, *bad])
    assert got[0]["rows"][0]["stop"] == 95 and got[1:] == [None] * (len(bad) + 2)


@pytest.mark.parametrize("sold,want", [([-1] * 5, True), ([-1] * 4, False), ([-1, -1, 0, -1, -1], False), ([5] + [-1] * 5, True), ([-1] * 5 + [3], False)])
def test_five_losses_in_a_row(sold, want):
    assert run("return khStreak(a[0])", {"sold": [{"d": DAYS[0], "pnl": x} for x in sold]}) is want


# --- 接回 N1 ---
PLAN = {"items": [], "block": [], "pivot": {"day": DAYS[-1], "key": 100., "stop": 95., "price": 100., "state": "wait"},
        "cap": 15, "total_cap": 100, "range20": .04, "ma30": None, "market_ma30": None}
FORM = """
const mem=a[0], calls=[];
globalThis.localStorage={getItem:k=>k in mem?mem[k]:null,setItem:(k,x)=>{mem[k]=String(x)}};
globalThis.fetch=async u=>{calls.push(u);const id=u.replace(/^stocks\\/|\\.json$/g,'');const x=a[1][id];return {ok:!!x,json:async()=>x}};
const mk=k=>({dataset:{kp:k},value:'',addEventListener(_,f){this.f=f}}),els=KP_FIELDS.map(f=>mk(f[0])),el=()=>({textContent:'',className:'',hidden:true});
const out=el(),note=el(),size=el(),from={};
const root={querySelector:s=>s==='[data-kp-out]'?out:s==='[data-kp-note]'?note:s.startsWith('[data-kp-from')?(from[s.match(/="(.*)"/)[1]]??=el()):size,querySelectorAll:()=>els};
const val=()=>Object.fromEntries(els.map(e=>[e.dataset.kp,e.value])), type=(k,x)=>{const e=els.find(e=>e.dataset.kp===k);e.value=x;e.f()};
const done=_skvBindPlan(root,a[2]);const first=out.textContent;
"""


def n1(rows, stocks=None, after="", cash="100000", sold=(), mem=None, sid="9001"):
    mem = mem if mem is not None else {"tw-kell-holdings-v1": json.dumps({"v": 1, "cash": cash, "rows": rows, "sold": list(sold)})}
    meta = {"_meta": {"key": {"price": DAYS[-1] + ":3"}}, "_emerging_meta": {"key": {"price": DAYS[-1] + ":3:9"}}}
    page = stock(stock_id=sid)
    page["kell"]["plan"] = PLAN
    return run(FORM + "await done;" + after + "return {first,out:out.textContent,note:note.textContent,val:val(),mem,calls,"
               "from:Object.keys(from).filter(k=>!from[k].hidden)}", mem, {**meta, **(stocks or {})}, page)


def test_n1_fills_the_same_numbers_as_holdings_page():
    rows = [row(), row(id="9002", stop=80)]
    r = n1(rows, {"9002": stock()})
    t = totals(rows, [stock(), stock()])
    got = {k: float(x.replace(",", "")) for k, x in r["val"].items()}
    assert (got["capital"], got["cash"], got["holdings"], got["stops"], got["same"]) == (t["total"], 100_000, t["value"], t["risk"], 10_000)
    assert "讀取持股檢查中" in r["first"] and r["out"].startswith("風險試算：") and len(r["from"]) == 5
    assert set(r["mem"]) == {"tw-kell-holdings-v1"}                                  # 不寫回推薦頁的總資金
    assert all("100" not in u and "?" not in u for u in r["calls"])


def test_n1_manual_edit_wins_even_before_loading_finishes():
    r = n1([row()], after="", mem=None)
    assert r["val"]["cash"] == "100,000"
    body = FORM + "type('cash','7');await done;return {val:val(),out:out.textContent,mem}"
    mem = {"tw-kell-holdings-v1": json.dumps({"v": 1, "cash": "100000", "rows": [row()], "sold": []})}
    page = stock()
    page["kell"]["plan"] = PLAN
    got = run(body, mem, {"_meta": {"key": {"price": DAYS[-1] + ":3"}}}, page)
    assert got["val"]["cash"] == "7" and got["val"]["holdings"] == "10,000" and set(got["mem"]) == {"tw-kell-holdings-v1"}


def test_n1_blocks_until_touch_is_handled():
    hit = row(id="9002", stop=105)
    r = n1([hit], {"9002": stock()}, after="type('cash','5000000');")
    assert "先處理手上的持股" in r["out"] and "風險試算" not in r["out"]
    assert "已碰停損" in n1([{**hit, "handled": DAYS[-1]}], {"9002": stock()})["out"]   # 現價還在停損下，按過也不放行
    touched, back = row(id="9002"), {"9002": stock([99] * 4 + [94, 99, 99, 99])}      # 碰過停損、已漲回
    assert "已碰停損" in n1([touched], back)["out"]
    assert n1([{**touched, "handled": DAYS[-1]}], back)["out"].startswith("風險試算：")


def test_flag_under_stop_asks_to_sell_or_reset():
    flags = run("return khFlags(khEval(...a), null)", row(handled=DAYS[-1]), stock(close=94.), LATEST)
    assert flags[0][0] == "已碰停損" and "現價仍在停損下" in flags[0][1]
    assert "e.hit && !e.under ? b('handled'" in HOLDINGS_PAGE_JS
    assert "先處理手上的持股" in n1([row(stop=None)])["out"]
    assert "先處理手上的持股" in n1([row(id="9002")])["out"]                              # 讀不到
    assert "先處理手上的持股" in n1([row()], cash="")["out"]


def test_n1_without_holdings_is_unchanged():
    saved = {"tw-kell-plan-v1": json.dumps({"cash": "50000", "holdings": "0", "stops": "0"}), "tw-recommend-capital-v1": "200,000"}
    base = n1([], mem=dict(saved), after="type('same','0');")
    empty = n1([], mem={**saved, "tw-kell-holdings-v1": json.dumps({"v": 1, "cash": "9", "rows": [], "sold": []})}, after="type('same','0');")
    assert base["calls"] == empty["calls"] == [] and base["val"] == empty["val"] and base["out"] == empty["out"]
    assert base["val"]["capital"] == "200,000" and base["val"]["cash"] == "50000" and base["from"] == []


def test_n1_streak_warns_but_does_not_block_and_corrupt_data_blocks():
    r = n1([row()], sold=[{"d": DAYS[0], "pnl": -1}] * 5)
    assert r["out"].startswith("風險試算：") and "連續 5 筆虧損，先停手檢討" in r["note"]
    r = n1([], mem={"tw-kell-holdings-v1": "{壞"})
    assert "先處理手上的持股" in r["out"] and r["mem"] == {"tw-kell-holdings-v1": "{壞"}


def test_page_text():
    assert "還沒回測" in HOLDINGS_HTML and "未含手續費與交易稅" in HOLDINGS_HTML
    for word in ("買進", "可買", "建議買", "建議賣", "請賣出"):
        assert word not in HOLDINGS_HTML + HOLDINGS_PAGE_JS + KELL_PLAN_JS
    for api in ("XMLHttpRequest", "sendBeacon", "console.", "location.href", "history."):
        assert api not in HOLDINGS_PAGE_JS


# --- Debugger 2026-12-28 🟡1～3、5 ---
def test_manual_price_only_offered_when_stock_has_no_data():
    old, none = stock(asof={"price": DAYS[-2]}), None
    assert [ev(row(), p)["missing"] for p in (old, stock(adj_missing=True), stock(), none)] == [False, False, False, True]
    assert ev(row(price=99, priceDay=DAYS[-1]), None)["missing"]                      # 手填過仍可更新
    assert "e.missing ? ask('manual'" in HOLDINGS_PAGE_JS


def test_backup_with_numeric_code_is_rejected():
    ok = {"v": 1, "cash": "", "sold": []}
    got = run("return a[0].map(x=>khParse(JSON.stringify(x)))", [{**ok, "rows": [row(id=9001)]}, {**ok, "rows": [row(), row(id=9001)]}])
    assert got == [None, None]


def test_reference_exactly_one_percent_is_not_near():
    refs = run("return khRefs(khEval(a[0],a[1],a[2]),a[1])", row(stop=None), stock(close=70., ema=(69.4, 60)), LATEST)
    assert refs[0]["stop"] == 69.3 and not refs[0]["near"]


@pytest.mark.parametrize("before", [[], [row()]])
def test_n1_stops_when_holdings_change_in_another_tab(before):
    listen = "globalThis.addEventListener=(n,f)=>{if(n==='storage')globalThis.fire=f};"
    mem = {"tw-kell-holdings-v1": json.dumps({"v": 1, "cash": "100000", "rows": before, "sold": []})}
    page = stock()
    page["kell"]["plan"] = PLAN
    body = listen + FORM + ("out.isConnected=true;await done;const ok=out.textContent;fire({key:'other'});const same=out.textContent;"
                            "fire({key:KH_KEY});type('price','99');return [ok,same,out.textContent]")
    ok, same, after = run(body, mem, {"_meta": {"key": {"price": DAYS[-1] + ":3"}}}, page)
    assert ok == same and "重新整理" in after and "風險試算" not in after
    early = run(listen + FORM + "out.isConnected=true;fire({key:KH_KEY});await done;return out.textContent",
                mem, {"_meta": {"key": {"price": DAYS[-1] + ":3"}}}, page)
    assert "重新整理" in early                                                         # 載入中就變動，晚到的結果不能蓋掉
