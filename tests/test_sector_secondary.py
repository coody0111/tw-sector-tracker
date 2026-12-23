import json
import subprocess

import pandas as pd
import pytest
from bs4 import BeautifulSoup

from export import heat_section, index_generator, stock_chips_view
from processors import performance
from recommend.sector_heat import sector_heat
from tests.test_recommend_sector_heat import _panel, DAYS


def write_secondary(path, rows):
    path.write_text("stock_id,meta_sector,reason\n" + rows, encoding="utf-8")


@pytest.mark.parametrize("rows", [
    "1000,A,重複主族群", "1000,未知,無此族群", "9999,B,無此代號", "1000,B,",
    "1000,B,一\n1000,B,二", "1000,B,一\n1000,C,二\n1000,D,三",
])
def test_secondary_validation(tmp_path, rows):
    from export.sector_secondary import load_secondary
    path = tmp_path / "secondary.csv"
    uni = pd.DataFrame(dict(stock_id=["1000", "2000", "3000", "4000"], meta_sector=list("ABCD")))
    write_secondary(path, "1000,B,一\n1000,C,二")
    assert load_secondary(path, uni) == {"1000": ["B", "C"]}
    write_secondary(path, rows)
    with pytest.raises(ValueError):
        load_secondary(path, uni)


def test_secondary_is_display_only(tmp_path):
    path = tmp_path / "secondary.csv"
    html = tmp_path / "index.html"
    panel = _panel()
    uni = panel[["stock_id", "stock_name", "meta_sector"]].drop_duplicates().assign(sub_sector="原子群")
    px = panel.loc[panel.date == DAYS[-1]].copy()
    px["change_pct"] = 1.25
    cum = [dict(meta_name=n, cum21=i+1, cum5=i, prev_cum21=4-i, compare_date="2026-09-18")
           for i, n in enumerate(uni.meta_sector.unique())]
    vol = performance.VolumeChanges("2026-09-25", {"H0": {3: 2.5}}, {"熱族群": {3: 2.5, 5: -2.5}})
    def snapshot():
        heat = sector_heat(panel, DAYS[-1])
        meta = performance.calc_universe_performance(uni, px)
        index_generator.generate(DAYS[-1].date(), meta, uni, {}, {}, px, {}, output_path=str(html),
                                 cum_data=cum, heat=heat, volume_changes=vol, secondary_path=path)
        text = html.read_text(encoding="utf-8")
        soup = BeautifulSoup(text, "html.parser")
        obj = lambda name: json.JSONDecoder().raw_decode(text.split("const "+name+" = ", 1)[1])[0]
        return (heat, meta, obj("STOCKS"), obj("CARD_META"), str(soup.select_one(".hx-table"))), obj("RELATED")
    before, empty = snapshot()
    assert empty == {}
    write_secondary(path, "H0,冷族群,產品線")
    after, related = snapshot()
    assert before == after
    assert related == {"冷族群": [{"stock_id":"H0", "stock_name":"H0", "primary":"熱族群", "change_pct":1.25}]}
    text = html.read_text(encoding="utf-8")
    assert "不計入本族群漲幅" in text and "2026-12 起用新分類" in text
    assert "舊分類" in text and "剛轉強" in text
    assert "+3%" in after[-1] and "−3%" in after[-1]
    js = text.split("function _volumeChangeTd", 1)[1].split("function renderStockListItem", 1)[0]
    js = "function _volumeChangeTd" + js + "console.log([2.5,-2.5,0.49,-0.49,0,null].map(_volumeChangeTd).join(''));"
    result = subprocess.check_output(["node","-e",js], text=True, encoding="utf-8")
    assert [c.text for c in BeautifulSoup(result,"html.parser").select("td")] == ["+3%", "−3%", "0%", "0%", "0%", "—"]


def test_secondary_chip_link_is_safe():
    src = stock_chips_view.STOCK_VIEW_JS
    js = stock_chips_view.CHIPS_RENDER_JS + src[src.index("function _skvSecondary"):src.index("function renderStockView")]
    js += """console.log(_skvSecondary({secondary:['機器人/自動化', '<img>']}));"""
    output = subprocess.check_output(["node","-e",js], text=True, encoding="utf-8")
    soup = BeautifulSoup(output, "html.parser")
    assert "副族群" in soup.text and "機器人/自動化" in soup.text and not soup.img
    assert "index.html#meta=" in soup.a["href"] and "%2F" in soup.a["href"]

def test_retired_sector_does_not_return_with_older_heat(tmp_path):
    page = tmp_path / "index.html"
    panel = _panel()
    uni = panel[["stock_id", "stock_name", "meta_sector"]].drop_duplicates().assign(sub_sector="原子群")
    px = panel.loc[panel.date == DAYS[-1]].copy()
    px["change_pct"] = 1.25
    meta = performance.calc_universe_performance(uni, px)
    old = {"sectors": [{"sector": "已取消族群", "score": 87}]}
    index_generator.generate(DAYS[-1].date(), meta, uni, {}, {}, px, {}, output_path=str(page), heat=old)
    assert "已取消族群" not in page.read_text(encoding="utf-8")
    assert heat_section.patch_index(old, str(page))
    assert "已取消族群" not in page.read_text(encoding="utf-8")

@pytest.mark.parametrize("case,expected", [
    ("absent", None), (float("nan"), None), (0, 0), (None, None),
])
def test_secondary_missing_change_still_generates_page(tmp_path, case, expected):
    path = tmp_path / "secondary.csv"
    write_secondary(path, "3653,導線架,產品線")
    uni = pd.DataFrame(dict(stock_id=["3653", "3017", "2351"],
                            stock_name=["健策", "奇鋐", "順德"], sub_sector=["a", "b", "c"],
                            meta_sector=["散熱", "散熱", "導線架"]))
    px = pd.DataFrame(dict(stock_id=uni.stock_id, close=[10, 20, 30], change_pct=[0., 1., 2.]))
    if case == "absent":
        px = px.iloc[1:].copy()
    else:
        px.loc[0, "change_pct"] = case
    page = tmp_path / "index.html"
    meta = performance.calc_universe_performance(uni, px)
    index_generator.generate(DAYS[-1].date(), meta, uni, {}, {}, px, {},
                             output_path=str(page), secondary_path=path)
    text = page.read_text(encoding="utf-8")
    related = json.JSONDecoder().raw_decode(text.split("const RELATED = ", 1)[1])[0]
    assert related["導線架"][0]["change_pct"] == expected
    stocks = json.JSONDecoder().raw_decode(text.split("const STOCKS = ", 1)[1])[0]
    stock = next(s for s in stocks["散熱"] if s["stock_id"] == "3653")
    assert stock["change_pct"] == expected
    assert stock["no_data"] == (case == "absent")
    assert stock["close"] == (None if case == "absent" else 10)
    js = "function _dailyChange" + text.split("function _dailyChange", 1)[1].split("function _volumeChangeTd", 1)[0]
    js += "console.log(_dailyChange(" + json.dumps(expected) + ").text)"
    output = subprocess.check_output(["node", "-e", js], text=True, encoding="utf-8")
    assert output.strip() == ("—" if expected is None else "─ +0.00%")
