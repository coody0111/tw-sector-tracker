"""個股頁「條件核對」「風險試算」：用 node 跑實際的 JS。"""
import json
import re
import shutil
import subprocess

import pytest

import export.stock_chips_view as v
from export.kell_plan_view import KELL_PLAN_JS
from export.macd_js import MACD_JS
from export.recommend_generator import CAPITAL_KEY, PAGE_JS
from export.stock_chart_js import CHART_STYLE_JS
from processors.kell_plan import PLAIN

PLAN = {"items": [[n, "符合", "x"] for n in ("大盤", "領導股", "階段", "延伸", "型態與關鍵價", "停損距離")], "block": [],
        "pivot": {"day": "2026-12-23", "key": 100.0, "stop": 95.0, "price": 100.0, "state": "wait"}, "cap": 15, "total_cap": 100,
        "range20": .04, "ma30": [True, False], "market_ma30": None}
FORM = dict(capital=1_000_000, risk=1, price=100, cash=1_000_000, holdings=0, stops=0, same=0)


def run(expr, *args):
    node = shutil.which("node")
    if not node:
        pytest.skip("沒有 node")
    code = (v.CHIPS_RENDER_JS + MACD_JS + KELL_PLAN_JS
            + f"\nconst a=JSON.parse(process.argv[1]);process.stdout.write(JSON.stringify({expr}));")
    r = subprocess.run([node, "-e", code, json.dumps(args)], capture_output=True, text=True, encoding="utf-8", check=True)
    return json.loads(r.stdout)


def shares(plan=None, **form):
    return run("kellShares(a[0],a[1])", {**PLAN, **(plan or {})}, {**FORM, **form})


@pytest.mark.parametrize("form,plan,want,limit", [
    ({"risk": .25}, {}, 500, "看錯最多虧的額度"),
    ({"stops": 28_000}, {}, 400, "全部停損合計上限 3%"),
    ({"same": 100_000, "holdings": 100_000}, {}, 500, "單一股票上限 15%"),
    ({"holdings": 270_000}, {"total_cap": 30}, 300, "大盤紅燈，總持股上限 30%"),
    ({"cash": 25_050}, {}, 250, "可用現金"),
])
def test_each_limit_can_be_the_smallest(form, plan, want, limit):
    r = shares(plan, **form)
    assert r["shares"] == want and limit in r["note"] and "跳空或跌停可能虧更多" in r["note"]


@pytest.mark.parametrize("form,plan,limit", [({"cash": 0}, {}, "可用現金"),
                                             ({"holdings": 310_000}, {"total_cap": 30}, "大盤紅燈"),
                                             ({"stops": 30_000}, {}, "全部停損合計")])
def test_zero_shares(form, plan, limit):
    r = shares(plan, **form)
    assert r["shares"] == 0 and r["text"] == "試算 0 股：先不要增加持股" and limit in r["note"]


@pytest.mark.parametrize("form,plan,text", [
    ({"cash": None}, {}, "請先填可用現金，沒有就填 0"), ({"holdings": None}, {}, "現有持股市值"),
    ({"stops": None}, {}, "跌到停損的虧損"), ({"same": None}, {}, "這檔的市值"), ({"capital": None}, {}, "請先填總資金"),
    ({"price": 95}, {}, "要高於停損 95"), ({"price": 90}, {}, "要高於停損"), ({"capital": 0}, {}, "請檢查總資金"),
    ({"stops": 30_001}, {}, "已超過總資金 3%"), ({"same": 5}, {}, "不能大於"),
    ({}, {"block": ["階段不符合"]}, "不試算：階段不符合"), ({}, {"total_cap": None}, "缺加權資料"), ({}, {"cap": None}, "波幅資料不足"),
])
def test_no_trial(form, plan, text):
    r = shares(plan, **form)
    assert r["shares"] is None and text in r["text"]


def _pivot(**kw):
    return {"pivot": {**PLAN["pivot"], **kw}}


@pytest.mark.parametrize("price,stop,text", [
    (100, 92, None), (100, 91.9, "停損距離 8.1%，超過 8%，太寬，先等"),
    (104.9, 97, None), (105, 97, "預計成交價比關鍵價 100 高 5.0%，不追"),
    (104, 95.5, "停損距離 8.2%"),                                     # 關鍵價算 4.5%，改價後才超過
    (110, 95, "停損距離 13.6%，超過 8%，太寬，先等、預計成交價比關鍵價 100 高 10.0%")])
def test_edited_price_is_checked_again(price, stop, text):
    r = shares(_pivot(stop=stop), price=price)
    if text is None:
        assert r["shares"] > 0
    else:
        assert r["shares"] is None and r["text"].startswith("不試算：") and text in r["text"]


def test_broken_uses_latest_close_so_loss_stays_in_budget():
    plan = {**_pivot(key=48.6, stop=48.15, price=50.3, state="broken")}
    r = shares(plan, risk=.25, price=50.3)
    assert r["shares"] == 1162 and "約虧 2,498 元" in r["note"]


@pytest.mark.parametrize("price", [48.6, 50.3])
def test_form_defaults_to_plan_price(price):
    got = run("""(() => {
      const mk = key => ({dataset: {kp: key}, value: '', addEventListener() {}}), els = KP_FIELDS.map(f => mk(f[0]));
      const el = () => ({textContent: '', className: ''}), out = el(), other = el();
      _skvBindPlan({querySelector: s => s === '[data-kp-out]' ? out : other, querySelectorAll: () => els}, {kell: {plan: a[0]}});
      return els.find(e => e.dataset.kp === 'price').value;
    })()""", {**PLAN, **_pivot(key=48.6, stop=48.15, price=price)})
    assert got == str(price)


def test_blank_is_not_zero_and_bad_text_is_rejected():
    assert run("['',' ','0','1,234','0.25','12a','-5','1e9'].map(kpNumber)") == [None, None, 0, 1234, .25, None, None, None]
    assert run("[Number.isNaN(kpNumber('12a')),kpNumber('')===null]") == [True, True]


def test_comma_must_be_real_thousands():
    got = run("['0,25','49,5','1,23,456',',5','1 000','1,000,000','1,234.5','.5'].map(x=>String(kpNumber(x)))")
    assert got == ["NaN"] * 5 + ["1000000", "1234.5", "0.5"]
    assert "格式" in run("kellShares(a[0],{...a[1],risk:NaN})", PLAN, FORM)["text"]


def test_loss_says_fees_are_not_included():
    assert "未含手續費與交易稅" in shares()["note"]


def page(plan, date="2026-12-23"):
    return run("_skvPlan(a[0])", {"asof": {"price": "2026-12-23"}, "kell": {"date": date, "plan": plan}})


def test_section_order_and_no_verdict():
    html = page(PLAN)
    assert re.findall(r"<li[^>]*><b>(.*?)</b>", html) == ["大盤", "領導股", "階段", "延伸", "型態與關鍵價", "停損距離", "部位"]
    assert html.count("還沒回測") == 2 and html.count("<input") == 7
    for word in ("買進", "可買", "建議買", "條件都符合"):
        assert word not in html and word not in KELL_PLAN_JS


def test_blocked_or_missing_shows_reason_without_inputs():
    html = page({**PLAN, "block": ["階段不符合"]})
    assert "<input" not in html and "不試算：階段不符合" in html
    for html in (page(None), page(PLAN, date="2026-12-22")):              # 舊 json、停牌
        assert html.count('<span class="na">—</span>') == 7 and "<input" not in html


def test_emerging_only_lists_average_position():
    rows = [["2026-12-01", 11, 9 + i / 100, 10 + i / 10, 5] for i in range(30)]
    html = run("_skvEmergingPlan(a[0])", {"avg": rows})
    assert "沒有漲跌停限制" in html and "在 10 日 EMA 上" in html and "近 20 個交易日最低 9.1" in html
    assert "符合</span>" not in html
    assert "10 日 EMA —" in run("_skvEmergingPlan(a[0])", {"avg": []})


def test_shares_recommend_capital_key_and_stage_names():
    assert f'"{CAPITAL_KEY}"' in KELL_PLAN_JS and "%KEY%" in PAGE_JS and "%CAPITAL" not in KELL_PLAN_JS
    for label, plain in PLAIN.items():
        assert f"'{label}':['{plain}'" in CHART_STYLE_JS
