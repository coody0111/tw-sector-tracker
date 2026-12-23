import duckdb
import pandas as pd
import pytest
from bs4 import BeautifulSoup

from processors import performance as perf
from export import heat_section as heat


@pytest.fixture(autouse=True)
def calendar(monkeypatch):
    from scrapers import trading_calendar
    monkeypatch.setattr(trading_calendar, "calendar_status", lambda d: d.weekday() < 5)


def test_calendar_volume_complete_pairs_and_previous_returns(tmp_path):
    db = str(tmp_path / "market.db")
    dates = pd.bdate_range(end="2026-12-23", periods=26)
    uni = pd.DataFrame(dict(stock_id=list("abcd"), meta_sector=["甲", "甲", "乙", "丙"]))
    with duckdb.connect(db) as con:
        con.execute("CREATE TABLE daily_prices(stock_id VARCHAR,date DATE,close DOUBLE,volume BIGINT,change_pct DOUBLE)")
        for i, day in enumerate(dates):
            for sid in "abcd":
                if sid == "b" and i == 21:
                    continue
                volume = 0 if sid == "c" else 999 if i == 25 else 20 if i >= 22 else 10
                con.execute("INSERT INTO daily_prices VALUES (?,?,?,?,?)",
                            [sid, day, 2 if i >= 22 else 1, volume, 1 if i < 21 else -1])
    cum = perf.calc_cumulative_meta(uni, db)
    assert cum[0]["prev_cum21"] == round((1.01**21 - 1)*100, 2)
    assert cum[0]["compare_date"] == "2026-12-16"
    v = perf.calc_volume_changes(uni, dates[-1].date(), True, db)
    assert v.date == "2026-12-22"
    assert v.stocks["a"] == pytest.approx({3: 100, 5: 60, 7: 300/7})
    assert v.sectors["甲"] == pytest.approx({3: 300, 5: 180, 7: 900/7})
    assert not v.stocks.get("b") and not v.sectors.get("乙")
    assert perf.calc_volume_changes(uni, dates[-1].date(), False, db).stocks["a"][3] > 1000
    assert not perf.calc_volume_changes(uni, dates[4].date(), False, db).stocks


def test_rank_change_volume_breadth_and_patch(tmp_path):
    rows = [dict(meta_name=f"G{i}", cum21=11-i, prev_cum21=i, compare_date="2026-12-16",
                 up_count=1) for i in range(12)]
    rows[-1]["cum21"] = None
    rows[0]["prev_cum21"] = None
    volume = perf.VolumeChanges("2026-12-22", {}, {"G0": {3:32, 5:-15, 7:0}})
    returns = heat.returns_rows({"G0": 1}, rows, {"G0":4}, volume)
    payload = {"sectors":[dict(sector="G9", rank=1, score=99)], "compare_date":"2020-01-01"}
    page = tmp_path / "index.html"
    page.write_text("<title>族群總覽 2026-12-23</title>const DATA_MODE = 'close';" +
                    heat.render_section(None, returns, quote_date="2026-12-23"), encoding="utf-8")
    assert heat.patch_index(payload, str(page))
    soup = BeautifulSoup(page.read_text(encoding="utf-8"), "html.parser")
    assert len(soup.select("thead th")) == 18
    first, *_, last = soup.select("tbody tr")
    cells = first.select("td")
    assert len(cells) == 18 and cells[0].text == "1" and cells[2].text == "新進"
    assert cells[4].text == "1／4" and float(cells[4]["data-sort-value"]) == .25
    assert [x.text for x in cells[10:13]] == ["+32%", "−15%", "0%"]
    assert last.td.text == "—" and "G11" in last.text
    assert "G0" in soup.select(".hx-mv")[0].text and "G11" in soup.select(".hx-mv")[1].text
    assert "跟 12/16 比" in soup.text
    assert "量 5 日（12/22）" in heat.render_section(payload, returns, True)
    assert "--ui-accent" not in heat.HEAT_SECTION_CSS.split(".hx-score{")[1].split("}")[0]


@pytest.mark.parametrize("missing,valid", [(0, []), (5, []), (6, [3]), (10, [3, 5]), (23, [3, 5, 7])])
@pytest.mark.parametrize("unknown", [False, True])
def test_confirmed_windows(tmp_path, monkeypatch, missing, valid, unknown):
    db = str(tmp_path / "calendar.db")
    days = pd.bdate_range(end="2026-12-23", periods=30).date
    gap = days[-1-missing]
    uni = pd.DataFrame(dict(stock_id=["A"], meta_sector=["甲"]))
    with duckdb.connect(db) as con:
        con.execute("CREATE TABLE daily_prices(stock_id VARCHAR,date DATE,close DOUBLE,volume BIGINT,change_pct DOUBLE)")
        con.executemany("INSERT INTO daily_prices VALUES ('A',?,10,100,1)",
                        [(d,) for d in days if unknown or d != gap])
    if unknown:
        monkeypatch.setattr("scrapers.trading_calendar.calendar_status",
                            lambda d: None if d == gap else d.weekday() < 5)
    v = perf.calc_volume_changes(uni, days[-1], False, db)
    assert sorted(v.stocks.get("A", {})) == sorted(v.sectors.get("甲", {})) == valid
    row, = perf.calc_cumulative_meta(uni, db, as_of=days[-1])
    assert row["compare_date"] is None
    assert (heat.returns_rows({}, [row])[0]["cum21"] is not None) == (missing == 23)
    assert "進榜前 10" not in heat.render_section(None, heat.returns_rows({}, [row]))


@pytest.mark.parametrize("mode", ["intraday", "close"])
def test_patch_preserves_quote_snapshot_and_rounding(tmp_path, mode):
    from export.index_generator import generate
    uni = pd.DataFrame(dict(stock_id=["5203", "6910"], stock_name=["A", "B"],
                            meta_sector=["生物辨識"]*2, sub_sector=["A", "B"]))
    px = pd.DataFrame(dict(stock_id=["5203", "6910"], change_pct=[1.68, 1.21], close=[10, 11]))
    meta = perf.calc_universe_performance(uni, px)
    path = tmp_path / "index.html"
    generate(pd.Timestamp("2026-10-22").date(), meta, uni, {}, {}, px, {},
             cum_data=[dict(meta_name="生物辨識", cum1=1.45, cum21=3., prev_cum21=2., compare_date="2026-10-15")],
             volume_changes=perf.VolumeChanges("2026-10-21", {}, {"生物辨識":{3:15}}),
             data_mode=mode, output_path=str(path))
    def capture():
        soup = BeautifulSoup(path.read_text(encoding="utf-8"), "html.parser")
        return [x.text for x in soup.select(".hx-table td")][:13], soup.select_one(".hx-table thead").text
    before = capture()
    assert heat.patch_index({"sectors":[dict(sector="生物辨識", score=77)]}, str(path))
    assert capture() == before
    assert before[0][3:5] == ["+1.44%", "2／2"] and before[0][10] == "+15%"
    assert ("盤中，未收盤確認" in path.read_text(encoding="utf-8")) == (mode == "intraday")
    assert "77" in capture_heat(path)


def capture_heat(path):
    return BeautifulSoup(path.read_text(encoding="utf-8"), "html.parser").select_one(".hx-score").text


@pytest.mark.parametrize("header", ["", "<title>族群總覽 2026-10-22</title>", "const DATA_MODE = 'close';"])
def test_patch_unknown_context_keeps_original(tmp_path, caplog, header):
    path = tmp_path / "index.html"
    old = header + heat.render_section(None)
    path.write_text(old, encoding="utf-8")
    assert not heat.patch_index({}, str(path))
    assert path.read_text(encoding="utf-8") == old and caplog.records


def test_only_names_stick_on_horizontal_scroll():
    from pathlib import Path
    for filename, selector in [
        ("heat_section", ".hx-table :is(th,td):nth-child(2)"),
        ("index_generator", ".sector-drawer .stock-list-table tbody td:first-child"),
    ]:
        css = Path("export", filename + ".py").read_text(encoding="utf-8")
        rule = css.split(selector + "{", 1)[-1].split("}", 1)[0]
        assert "position:sticky" in rule and "background:var(--panel)" in rule
    assert "left:calc(-1 * var(--watch-space))" in rule
