from datetime import date, timedelta

import pandas as pd
import pytest

from processors.kell_scan import scan, market_change


DAY = date(2026, 12, 23)
CAL = list(pd.bdate_range(end=DAY, periods=270).date)


def history():
    return [[d, 100, 100, 100, 100, 501] for d in CAL]


def run(rows, refs=None, market=-1, inside=False, ema=100, week=None, fast=100):
    df = pd.DataFrame(rows, columns="date open high low close volume".split())
    df.date = pd.to_datetime(df.date)
    return scan(rows, df, pd.Series([fast]*len(df)), pd.Series([ema]*len(df)), pd.Series([inside]*len(df)),
                week, CAL, refs or {}, market)


@pytest.mark.parametrize("volume,opening,expected", [
    (1504, 103, ["爆量", "跳空", "強勢", "52 週新高"]),
    (1503, 102.99, ["強勢", "52 週新高"]),
    (None, 110, ["跳空", "強勢", "52 週新高"]),
])
def test_rules(volume, opening, expected):
    rows = history()
    rows[-1] = [DAY, opening, 110, opening, 110, volume]
    assert run(rows)["patterns"] == expected


def test_common_and_missing():
    rows = history()
    rows[-1][4] = 20
    assert run(rows) is None
    rows[-1][4] = 20.01
    assert run(rows)
    for volume in (481, 480, None):
        rows[-2][5] = volume
        assert run(rows) is None
    assert run(history()[:-1]) is None


def test_event_reference_and_market():
    rows = history()
    rows[-1] = [DAY, 51.5, 51.5, 51.5, 51.5, 500]
    assert run(rows) is None
    assert run(rows, {DAY: (50, 50)})["patterns"] == ["跳空", "強勢"]
    for market in (None, 0, 1):
        assert run(rows, {DAY: (50, 50)}, market)["patterns"] == ["跳空"]
    assert market_change({"date": DAY-timedelta(days=1), "change_pct": -1}, DAY) is None
    assert market_change(None, DAY) is None


def test_year_end_and_high():
    rows = history()
    i = CAL.index(date(2025, 12, 31))
    rows[i][4] = 50
    assert run(rows)["patterns"] == ["52 週新高"]
    rows[i][4] = 49.99
    rows[-2][2] = 100.01
    assert run(rows)["patterns"] == ["翻倍"]
    assert run(rows[:i]+rows[i+1:]) is None
    rows[-1][1] = 103
    assert run(rows[i+1:])["notes"] == ["資料未滿 52 週"]
    assert run(rows[CAL.index(DAY-timedelta(weeks=52)):])["notes"] == []


def test_wait_window_and_contraction():
    rows = history()
    rows[-41][1] = 103
    assert run(rows)["trigger"] is None
    rows[-40][1] = 103
    assert run(rows)["trigger"][1] == 39
    assert not run(rows, inside=True)["quiet"]
    rows[-1][5] = 499
    assert not run(rows)["quiet"]
    assert not run(rows, inside=True, ema=100.01)["quiet"]
    assert run(rows, inside=True, week=dict(below=False, count=0, distance=0))["weekly_ok"]
    assert run(rows, inside=True)["quiet"]


def test_flat_and_equal_high():
    rows = history()
    rows[-1][5] = 1504
    assert run(rows)["patterns"] == ["52 週新高"]
    rows[-1][2] = 99.99
    assert run(rows) is None


def test_panel_status_and_filters():
    from bs4 import BeautifulSoup
    from export.kell_panel import panel

    for market, status in [(None, "強勢 —"), (1, "今天大盤上漲，不跑強勢篩選")]:
        html = panel(dict(date=str(DAY), market=market, rows=[]))
        soup = BeautifulSoup(html, "html.parser")
        assert status in soup.text
        assert soup.select_one('[aria-pressed="true"]').text == "等整理"
        assert len(soup.select("button")) == 11


WEEK = dict(below=False, count=0, distance=0.0)


def test_trigger_uses_strict_thresholds_and_latest_day():
    rows = history()
    rows[-2][4:] = [101, 1503]
    assert run(rows)["trigger"] is None
    rows[-2][5] += 1
    assert run(rows)["trigger"][1:] == [1, "爆量"]
    rows[-1][1] = 105
    rows[-1][5] = 300
    r = run(rows, week=WEEK, inside=True)
    assert r["trigger"][1:] == [0, "跳空"]
    assert not r["quiet"] and not r["settling"]
    rows = history()
    rows[-22][5] = 481
    rows[-2][1] = 103
    assert run(rows)["trigger"] is None


@pytest.mark.parametrize("fast,expected", [
    (100 / 1.05, True), (100 / 1.05001, False),
    (100 / .95, True), (100 / .94999, False),
])
def test_settling_distance(fast, expected):
    rows = history()
    rows[-2][1] = 103
    rows[-1][5] = 500
    r = run(rows, fast=fast, week=WEEK)
    assert r["settling"] is expected
    assert not r["quiet"]


def test_contraction_boundaries_and_missing():
    rows = history()
    rows[-2][1] = 103
    for row in rows[-21:]:
        row[2:4] = [103, 97]
    rows[-1][5] = 500
    assert run(rows, week=WEEK)["settling"]
    for week in (None, dict(WEEK, below=True), dict(WEEK, count=1), dict(WEEK, distance=None)):
        assert not run(rows, week=week)["settling"]
    rows[-1][2] += .01
    assert not run(rows, week=WEEK)["settling"]
    rows[-1][2] = 103
    rows[-10][2] = float("nan")
    assert not run(rows, week=WEEK)["settling"]
    rows[-10][2] = 103
    for kwargs in (dict(ema=100.01), dict(fast=float("nan")), dict(refs={DAY: (None, None)})):
        r = run(rows, inside=True, week=WEEK, **kwargs)
        assert not r["quiet"] and not r["settling"]
    for volume in (501, None):
        rows[-1][5] = volume
        r = run(rows, inside=True, week=WEEK)
        assert not r["quiet"] and not r["settling"]


def test_true_range_includes_gap_and_normalizes_by_each_previous_close():
    from processors.kell_scan import range_contracting
    df = pd.DataFrame(dict(high=[105]*21+[95], low=[95.0]*21+[90], close=[100]*21+[90]))
    assert range_contracting(df)
    df.loc[21, "low"] = 89.99
    assert not range_contracting(df)
    assert not range_contracting(df.iloc[1:])
    df.iloc[:21] *= 2
    df.loc[21] = [190, 179, 180]
    assert not range_contracting(df)


def test_3661_dec23_limit_down_excluded_even_if_other_checks_pass():
    # 世芯 12/22、12/23 實際行情。刻意放寬前段波幅與均線，隔離跌停條件。
    rows = [[d, 4665, 5100, 4200, 4665, 4000] for d in CAL]
    rows[-4][1] = 4850
    rows[-2][1:] = [4625, 4795, 4575, 4665, 3202]
    rows[-1][1:] = [4630, 4675, 4200, 4200, 2856]
    args = dict(week=WEEK, inside=True, fast=4200, ema=4200)
    r = run(rows, **args)
    assert r["trigger"][1] == 3 and not r["quiet"] and not r["settling"]
    rows[-1][4] = 4205
    r = run(rows, **args)
    assert r["quiet"] and r["settling"]


@pytest.mark.parametrize("value,label", [(2.96, "2.96×"), (3.04, "3.04×"), (3, "3.0×"),
                                         (.96, "0.96×"), (2.736, "2.7×"), (None, "—")])
def test_volume_label(value, label):
    from export.pattern_wall import volume_label
    assert volume_label(value) == label


def test_card_first_day_and_raw_ratio():
    from bs4 import BeautifulSoup
    from export.kell_panel import panel
    rows = history()
    rows[-1] = [DAY, 103, 105, 100, 104, 1483]
    row = dict(run(rows), stock_id="0001", stock_name="測試")
    html = panel(dict(date=str(DAY), market=-1, rows=[row]))
    doc = BeautifulSoup(html, "html.parser")
    card = doc.select_one("article")
    assert "今天剛跳空，先觀察" in card.text and "等整理" not in card.text
    assert "2.96×" in card.text and float(card["data-volume"]) == 1483 / 501
    assert card["data-groups"].split() == ["2", "3", "5", "6", "all"]
    assert doc.select_one('#kell-layers [aria-pressed="true"]').text == "今日縮量整理"
    assert card.select_one(".wall-name + .wall-week") is not None
    assert "Kell 提過的選配" in doc.text and "本專案定義" in doc.text


def test_elapsed_trading_days_only_on_kell_cards():
    from bs4 import BeautifulSoup
    from export.kell_panel import panel
    from export.pattern_wall import card

    rows = history()
    rows[-4][1] = 103
    row = dict(run(rows), stock_id="0001")
    text = BeautifulSoup(panel(dict(date=str(DAY), market=-1, rows=[row])), "html.parser").text
    assert "跳空 3 個交易日前" in text and "D+" not in text
    signal = dict(pattern="雙底", days=3, date=CAL[-4].isoformat())
    assert "D+3" in card(dict(stock_id="0001", signals=[signal]))


def test_kell_tab_temporarily_selects_kell_mode():
    import subprocess
    from export.patterns_generator import _TAB_JS

    js = _TAB_JS.split("<script>")[1].split("const _tabs=")[0]
    subprocess.run(["node", "-"], input="""
const assert = require('node:assert/strict');
let mode='shape';
const buttons=Object.fromEntries(['shape','kell'].map(key=>[key,{click(){mode=key}}]));
const bar={querySelector:q=>q.includes('aria-pressed')?buttons[mode]:buttons.kell};
const document={querySelector:q=>q.includes('mode')?bar:{addEventListener(){}}};
""" + js + """
for(const original of ['shape','kell']){
  mode=original;
  selectTabMode('tab-kell');
  assert.equal(mode,'kell');
  buttons.shape.click();
  selectTabMode('tab-kell');
  assert.equal(mode,'shape');
  selectTabMode('tab-patterns');
  assert.equal(mode,original);
}
""", check=True, text=True, encoding="utf-8")


def test_3234_ref_is_only_for_gap_and_base_controls_direction():
    rows = history()
    rows[-1] = [DAY, 180, 181, 178, 180.5, 2000]
    result = run(rows, {DAY: (173.9, 182.5)})
    assert result["change_pct"] == -1.10
    assert result["trigger"][2] == "跳空"
    assert "強勢" not in result["patterns"] and "爆量" not in result["patterns"]
    rows[-1][1] = 175
    assert run(rows, {DAY: (173.9, 182.5)})["trigger"] is None
    rows[-2][1:] = rows[-1][1:]
    rows[-1][1:] = [180, 181, 178, 180.5, 600]
    assert run(rows, {CAL[-2]: (173.9, 182.5)})["trigger"] is None
    assert run(rows, {CAL[-2]: (173.9, 173.9)})["trigger"][1:] == [1, "爆量"]


def test_event_limit_uses_base_even_when_ref_is_lower():
    rows = [[day, 182.5, 200, 160, 182.5, 800] for day in CAL]
    rows[-4][1] = 190
    rows[-1][1:] = [164.5, 164.5, 164.5, 164.5, 300]
    args = dict(week=WEEK, inside=True, ema=160, fast=165)
    result = run(rows, {DAY: (173.9, 182.5)}, **args)
    assert not result["quiet"] and not result["settling"]
    rows[-1][1:5] = [165]*4
    result = run(rows, {DAY: (173.9, 182.5)}, **args)
    assert result["quiet"] and result["settling"]


def test_continuous_extension_below_slow_ema():
    from processors.kell_stages import weekly, combined
    week = weekly([200]*30+[100]*10, [[0,0,0,0,c] for c in [130,131]])
    assert week["distance"] == pytest.approx(9.9932, abs=.0001)
    assert week["count"] == 1
    assert combined(week, "", False, False).startswith("週線第 1 次延伸")
    rows = history()
    rows[-2][1] = 103
    rows[-1][5] = 300
    result = run(rows, week=week, inside=True)
    assert result["quiet"] and not result["weekly_ok"] and not result["settling"]


def test_rule_descriptions_follow_rule_when_reordered(monkeypatch):
    from bs4 import BeautifulSoup
    from export import kell_panel
    monkeypatch.setattr(kell_panel, "RULES", tuple(reversed(kell_panel.RULES)))
    doc = BeautifulSoup(kell_panel.panel(dict(date=str(DAY), market=-1, rows=[])), "html.parser")
    button = doc.select('#kell-rules button')[1]
    assert button.text == '52 週新高' and '52 週新高' in button["data-description"]


def ready_row(**kw):
    pivot = dict(kind="base", state="broken", key=30.4, stop=28.95, distance=.04, raised=False, break_day="2026-12-23", stop_day=None)
    pivot.update(kw.pop("pivot", {}))
    return dict(dict(stock_id="0001", stock_name="甲", exchange="TWSE", meta_sector="設備", stage="楔形突破", stage_day="2026-12-23",
                     pivot=pivot, items={"延伸": "符合", "型態與關鍵價": "符合"}, close_price=30.9, change_pct=1.,
                     below=False, liquid=True), **kw)


def ready_doc(*rows):
    from bs4 import BeautifulSoup
    from export.kell_panel import ready_panel
    snap = dict(date=str(DAY), ready=list(rows), market_item=["大盤", "不符合", "紅燈：總持股最多 30%"])
    return BeautifulSoup(ready_panel(snap), "html.parser")


def test_ready_names_only_from_stage_row():
    """名單就是「階段」列符合的股票，頁面不另寫判斷。"""
    from processors.kell_scan import add_stock
    snap = dict(date=str(DAY), rows=[], ready=[])
    for sid, status in (("1", "符合"), ("2", "不符合"), ("3", "—")):
        kell = dict(stages=[["2026-12-01", "楔形回落"], ["2026-12-22", "楔形突破"]], week=None, liquid=None,
                    plan=dict(items=[["大盤", "—", ""], ["階段", status, ""]], pivot=None))
        add_stock(snap, dict(stock_id=sid, name="甲", exchange="TWSE", sector="設備", asof={}, close=10., change_pct=1., kell=kell), None)
    add_stock(snap, dict(stock_id="4", name="乙", exchange="TWSE", sector="", asof={}, kell={}), None)
    assert [(r["stock_id"], r["stage"], r["stage_day"]) for r in snap["ready"]] == [("1", "楔形突破", "2026-12-22")]
    assert "成交量資料 —" in ready_doc(*snap["ready"]).select_one(".wall-warn").text


def test_ready_card_says_key_stop_and_warnings():
    doc = ready_doc(ready_row())
    assert "紅燈" in doc.select_one(".wall-market").text and "不是買進名單" in doc.text and "還沒回測" in doc.text
    assert not any(w in doc.text for w in ("可買", "建議買", "買點"))
    card = doc.select_one("article")
    assert card["data-ready"].split() == ["wedge", "key"] and card.select_one(".wall-stage b").text == "整理後站回均線"
    assert "關鍵價是整理區最高價 30.4，12/23 收盤已突破。跌到 28.95 就是看錯了。" in card.text and not card.select(".wall-warn span")

    def warn(**kw):
        return [s.text for s in ready_doc(ready_row(**kw)).select(".wall-warn span")]
    assert warn(pivot=dict(distance=.05)) == [] and warn(pivot=dict(distance=.051)) == ["停損比 Kell 常用的寬"]
    assert warn(pivot=dict(distance=.08)) == ["停損比 Kell 常用的寬"] and warn(pivot=dict(distance=.081)) == ["停損太寬，先等"]
    assert warn(items={"延伸": "不符合", "型態與關鍵價": "不符合"}, below=True, liquid=False) == ["漲太遠", "已離開關鍵價，不追", "還在 10 週線下", "成交少"]
    assert warn(pivot=dict(state="stopped", stop_day="2026-12-23")) == ["已碰停損"]
    assert "突破當天低點" in ready_doc(ready_row(pivot=dict(kind="inside", raised=True))).text
    assert "又跌回它下面" in ready_doc(ready_row(close_price=30.35)).text and "又跌回" not in ready_doc(ready_row(close_price=30.4)).text
    assert "還沒有關鍵價" in ready_doc(dict(ready_row(), pivot=None)).text
    assert "算不出風險" in ready_doc(ready_row(pivot=dict(distance=0))).text


def test_ready_order_liquid_then_key_then_fewer_warnings():
    rows = [ready_row(stock_id="a", liquid=False), dict(ready_row(stock_id="b"), pivot=None), ready_row(stock_id="c", below=True),
            ready_row(stock_id="d", change_pct=1.), ready_row(stock_id="e", change_pct=5.)]
    assert [c["data-id"] for c in ready_doc(*rows).select("article")] == ["e", "d", "c", "b", "a"]
    assert "今天沒有" in ready_doc().text


def test_old_snapshot_version_is_not_shown(tmp_path, monkeypatch):
    import json
    from export import stock_chips_data as scd
    monkeypatch.setattr(scd, "OUT_DIR", tmp_path)
    for version, shown in ((2, False), (scd.SCAN_VERSION, True)):
        (tmp_path / "_kell.json").write_text(json.dumps(dict(version=version, date=str(DAY), ready=[])), encoding="utf-8")
        assert bool(scd.read_scan(DAY, False)) is shown
