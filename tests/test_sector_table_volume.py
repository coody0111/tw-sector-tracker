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
    assert "量能算到 12/22" in heat.render_section(payload, returns, True)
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
                            meta_sector=["軟體"]*2, sub_sector=["A", "B"]))
    px = pd.DataFrame(dict(stock_id=["5203", "6910"], change_pct=[1.68, 1.21], close=[10, 11]))
    meta = perf.calc_universe_performance(uni, px)
    path = tmp_path / "index.html"
    generate(pd.Timestamp("2026-10-22").date(), meta, uni, {}, {}, px, {},
             cum_data=[dict(meta_name="軟體", cum1=1.45, cum21=3., prev_cum21=2., compare_date="2026-10-15")],
             volume_changes=perf.VolumeChanges("2026-10-21", {}, {"軟體":{3:15}}),
             data_mode=mode, output_path=str(path))
    def capture():
        soup = BeautifulSoup(path.read_text(encoding="utf-8"), "html.parser")
        return [x.text for x in soup.select(".hx-table td")][:13], soup.select_one(".hx-table thead").text
    before = capture()
    assert heat.patch_index({"sectors":[dict(sector="軟體", score=77)]}, str(path))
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


@pytest.mark.parametrize("mode,volume_day,label", [
    ("close", "2026-10-22", "10/22"),
    ("intraday", "2026-10-21", "10/21"),
    ("close", None, "—"),
])
def test_drawer_matches_table_before_and_after_heat_patch(tmp_path, mode, volume_day, label):
    import json
    from export.index_generator import generate

    names = ["甲", "乙", "丙"]
    ids = ["1001", "1002", "1003"]
    uni = pd.DataFrame(dict(stock_id=ids, stock_name=names, meta_sector=names, sub_sector=names))
    px = pd.DataFrame(dict(stock_id=ids, change_pct=[-2, 0, 4], close=[10, 11, 12]))
    meta = perf.calc_universe_performance(uni, px)
    path = tmp_path / "index.html"
    cum = [dict(meta_name=n, cum21=v, prev_cum21=p, compare_date="2026-10-15")
           for n, v, p in zip(names, [5, 2, None], [1, 3, 2])]
    generate(pd.Timestamp("2026-10-22").date(), meta, uni, {}, {}, px, {}, cum_data=cum,
             volume_changes=perf.VolumeChanges(volume_day, {}, {}), data_mode=mode, output_path=str(path))
    for patch in (False, True):
        if patch:
            assert heat.patch_index({"date": "2026-10-20", "sectors": [{"sector": "丙", "score": 99}]}, str(path))
        html = path.read_text(encoding="utf-8")
        soup = BeautifulSoup(html, "html.parser")
        headers = [th.text for th in soup.select(".hx-table th")]
        assert headers[3] == "今日" and headers[10:13] == ["量 3 日", "量 5 日", "量 7 日"]
        assert html.count(f"漲幅 10/22・量能算到 {label}") == 2
        drawer = html.split('class="stock-list-table"')[1].split("</thead>")[0]
        assert all(f">{col}</button>" in drawer for col in headers[10:13] + ["今日"])
        assert "10/2" not in drawer
        cards = json.JSONDecoder().raw_decode(html.split("const CARD_META = ", 1)[1])[0]
        assert cards["甲"]["rank"] == 3
        assert "<b>21 日排名</b>" in html and "escHtml(meta.rank21_label)" in html
        assert cards["甲"]["rank21_label"] == "#1 ▲2"
        for row in soup.select(".hx-table tbody tr"):
            name = row.select_one(".hx-name")["data-meta-name"]
            rank, _, change = [cell.text for cell in row.select("td")[:3]]
            assert cards[name]["rank21_label"] == ("—" if rank == "—" else f"#{rank} {change}")


def test_drawer_ties_and_missing_comparison():
    rows = [
        dict(meta_name=name, cum21=3, prev_cum21=prev, compare_date="2026-10-15")
        for name, prev in [("C", None), ("B", 2), ("A", 4)]
    ]
    for order in (rows, rows[::-1]):
        assert heat.drawer_rank_labels(order) == {"A": "#1 持平", "B": "#2 持平", "C": "#3 新進"}
    assert heat.drawer_rank_labels([dict(meta_name="C", cum21=3)]) == {"C": "#1 —"}


@pytest.mark.parametrize("mode", ["intraday", "close"])
def test_absent_today_cannot_supply_yesterday_as_today(tmp_path, mode):
    from export.index_generator import generate
    db = str(tmp_path / "missing.db")
    with duckdb.connect(db) as con:
        con.execute("""CREATE TABLE daily_prices AS
            SELECT '1001' AS stock_id, d::date AS date, 1.0 AS change_pct
            FROM generate_series(DATE '2026-12-18', DATE '2026-12-22', INTERVAL 1 DAY) t(d)
            WHERE isodow(d) <= 5""")
    uni = pd.DataFrame(dict(stock_id=["1001", "1002"], stock_name=["A", "B"],
                            meta_sector=["缺行情", "有報價"], sub_sector=["甲", "乙"]))
    day = pd.Timestamp("2026-12-23").date()
    px = pd.DataFrame(dict(stock_id=["1002"], change_pct=[2.0], close=[10]))
    cum = perf.calc_cumulative_meta(uni, db, as_of=day)
    assert cum[0]["cum1"] == 1  # 保留原序列，僅主表須檢查日期。
    path = tmp_path / "index.html"
    generate(day, perf.calc_universe_performance(uni, px), uni, {}, {}, px, {},
             cum_data=cum, data_mode=mode, output_path=str(path))
    for patch in (False, True):
        if patch:
            assert heat.patch_index({"sectors": [{"sector": "缺行情", "score": 45}]}, str(path))
        soup = BeautifulSoup(path.read_text(encoding="utf-8"), "html.parser")
        rows = {tr.select_one(".hx-name")["data-meta-name"]: [c.text for c in tr.select("td")[3:5]]
                for tr in soup.select(".hx-table tbody tr")}
        assert rows == {"有報價": ["+2.00%", "1／1"], "缺行情": ["—", "—"]}


def test_unreadable_cumulative_market_is_logged(tmp_path, caplog):
    assert perf.calc_cumulative_meta(pd.DataFrame(), tmp_path / "absent.db") == []
    assert "累積漲幅" in caplog.text

@pytest.mark.parametrize("n", [3, 5, 7])
def test_raw_volume_to_table_drawer_and_patch(tmp_path, n):
    import json
    import subprocess
    from export.index_generator import generate

    days = pd.bdate_range(end="2026-12-23", periods=2*n)
    cases = [(200, 229, "+15%"), (200, 171, "−15%"),
             (1000000, 1144999, "+14%"), (1000000, 855001, "−14%"),
             (10000, 9951, "0%"), (10000, 10049, "0%"), (10000, 10000, "0%"),
             (1000000000, 1000000001, "0%")]
    ids = [str(5000+i) for i in range(len(cases))]
    uni = pd.DataFrame(dict(stock_id=ids, stock_name=ids, meta_sector=ids, sub_sector=ids))
    px = pd.DataFrame([(sid, day.date(), 10.11, a if j < n else b, 1.25)
                       for sid, (a, b, _) in zip(ids, cases) for j, day in enumerate(days)],
                      columns=["stock_id", "date", "close", "volume", "change_pct"])
    db = str(tmp_path / "vol.db")
    with duckdb.connect(db) as con:
        con.execute("CREATE TABLE daily_prices AS SELECT * FROM px")
    day = days[-1].date()
    volume = perf.calc_volume_changes(uni, day, db_path=db)
    today = px[px.date == day]
    page = tmp_path / "index.html"
    generate(day, perf.calc_universe_performance(uni, today), uni, {}, {}, today, {},
             volume_changes=volume, output_path=str(page))
    for patch in (False, True):
        if patch:
            assert heat.patch_index({}, str(page))
        text = page.read_text(encoding="utf-8")
        soup = BeautifulSoup(text, "html.parser")
        cells = {r.select_one(".hx-name")["data-meta-name"]: r.select("td")[10 + (n-3)//2]
                 for r in soup.select(".hx-table tbody tr")}
        assert [cells[sid].text for sid in ids] == [c[2] for c in cases]
        assert all("e" not in td["data-sort-value"].lower() for td in cells.values())
        assert [float(cells[sid]["data-sort-value"]) for sid in ids] == pytest.approx(
            [(b-a)*100/a for a, b, _ in cases])
    stocks = json.JSONDecoder().raw_decode(text.split("const STOCKS = ", 1)[1])[0]
    values = [stocks[sid][0]["volume_changes"][str(n)] for sid in ids]
    js = "function _volumeChangeTd" + text.split("function _volumeChangeTd", 1)[1].split("function renderStockListItem", 1)[0]
    js += "console.log(" + json.dumps(values) + ".map(_volumeChangeTd).join(''));"
    result = subprocess.check_output(["node", "-e", js], text=True, encoding="utf-8")
    assert [td.text for td in BeautifulSoup(result, "html.parser").select("td")] == [c[2] for c in cases]


def test_old_heat_sample_does_not_replace_current_member_count(tmp_path):
    path = tmp_path / "index.html"
    old = dict(date="2026-12-22", sectors=[dict(sector="載板", score=88, n=8, n_all=13, ret21=3)])
    rows = heat.returns_rows({"載板": 1.0}, [], {"載板": 4}, up_counts={"載板": 3})
    section = heat.render_section(old, rows, quote_date="2026-12-23")
    path.write_text("<title>族群總覽 2026-12-23</title>const DATA_MODE = 'close';" + section, encoding="utf-8")
    for patch in (False, True):
        if patch:
            assert heat.patch_index(old, str(path))
        soup = BeautifulSoup(path.read_text(encoding="utf-8"), "html.parser")
        assert soup.select_one(".hx-name").text == "載板 4 檔"
        assert "3／4" in soup.select_one("tbody").text
        assert "8／13" in soup.select_one(".hx-score")["title"]


@pytest.mark.parametrize("mode", ["close", "intraday"])
@pytest.mark.parametrize("missing", ["absent", "all_nan"])
def test_no_prices_or_history_preserves_current_members_through_heat_patch(tmp_path, mode, missing):
    import json
    from export.index_generator import generate

    ids = ["1001", "1002", "1003", "1004", "1005"]
    uni = pd.DataFrame(dict(stock_id=ids, stock_name=ids, sub_sector=ids,
                            meta_sector=["載板"] * 4 + ["散熱"]))
    px = pd.DataFrame(dict(stock_id=ids, change_pct=[float("nan")] * 4 + [1.0], close=10.0))
    if missing == "absent":
        px = px.iloc[4:].copy()
    old = dict(date="2026-12-22", member_counts={"載板": 13},
               sectors=[dict(sector="載板", score=88, n=8, n_all=13, ret21=3)])
    path = tmp_path / "index.html"
    generate(pd.Timestamp("2026-12-23").date(), perf.calc_universe_performance(uni, px),
             uni, {}, {}, px, {}, cum_data=[], heat=old, data_mode=mode, output_path=str(path))
    for update in (None, {}, old):
        if update is not None:
            assert heat.patch_index(update, str(path))
        soup = BeautifulSoup(path.read_text(encoding="utf-8"), "html.parser")
        target = soup.select_one('.hx-name[data-meta-name="載板"]')
        assert target.get_text(strip=True) == "載板4 檔今日無行情"
        assert target.name == "span" and not target.has_attr("onclick") and not target.has_attr("tabindex")
        row = target.find_parent("tr")
        assert [td.text for td in row.select("td")[3:5]] == ["—", "—"]
        assert soup.select_one('button.hx-name[data-meta-name="散熱"]')
        if update == {}:
            assert not row.select_one(".hx-score")
        else:
            assert "8／13 檔" in row.select_one(".hx-score")["title"]
        snapshot = json.loads(soup.select_one("#hx-input").string)
        saved, = [r for r in snapshot["rows"] if r["meta_name"] == "載板"]
        assert saved["n_all"] == 4 and saved["clickable"] is False
        assert saved["pct"] is None and saved["up_count"] is None and saved["cum21"] is None


def test_short_table_heat_hint_and_missing_quote_label_fit_their_cells():
    css = heat.HEAT_SECTION_CSS
    short_table = ".hx-table tr:nth-child(-n+2):nth-last-child(-n+2) .hx-score:focus-visible::after"
    rule = css.split(short_table + "{", 1)[1].split("}", 1)[0]
    assert "position:static" in rule and "display:block" in rule
    status = css.split(".hx-name.off small{", 1)[1].split("}", 1)[0]
    assert "display:block" in status and "white-space:nowrap" in status


@pytest.mark.parametrize("bad", [float("inf"), -float("inf")])
@pytest.mark.parametrize("mode", ["close", "intraday"])
def test_nonfinite_changes_are_missing_for_sector_mean_and_counts(tmp_path, bad, mode):
    import json
    from export.index_generator import generate

    ids = ["3653", "3017", "3324", "2421", "2486", "1001", "1002"]
    uni = pd.DataFrame(dict(stock_id=ids, stock_name=ids, sub_sector=ids,
                            meta_sector=["散熱"] * 5 + ["載板"] * 2))
    px = pd.DataFrame(dict(stock_id=ids, close=10., change_pct=[bad, 3., 1., -2., 0., bad, -bad]))
    meta = perf.calc_universe_performance(uni, px)
    assert [r["meta_name"] for r in meta] == ["散熱"]
    assert meta[0]["stock_ids"] == ids[:5]
    assert meta[0]["avg_change_pct"] == 0.5
    assert (meta[0]["up_count"], meta[0]["down_count"], meta[0]["flat_count"]) == (2, 1, 1)
    assert meta == perf.calc_universe_performance(uni, px.replace([bad, -bad], float("nan")))

    path = tmp_path / "index.html"
    generate(pd.Timestamp("2026-12-23").date(), meta, uni, {}, {}, px, {},
             cum_data=[], data_mode=mode, output_path=str(path))
    for patch in (False, True):
        if patch:
            assert heat.patch_index({"sectors": [dict(sector="載板", n=8, n_all=13, score=88)]}, str(path))
        soup = BeautifulSoup(path.read_text(encoding="utf-8"), "html.parser")
        table = soup.select_one(".hx-table")
        assert "inf" not in table.get_text().lower()
        assert table.select_one('[data-meta-name="載板"]').name == "span"
        row = table.select_one('[data-meta-name="散熱"]').find_parent("tr")
        assert [td.text for td in row.select("td")[3:5]] == ["+0.50%", "2／5"]
        json.loads(soup.select_one("#hx-input").string, parse_constant=pytest.fail)


def test_nonfinite_changes_cannot_reenter_sector_rows_from_cumulative_data(tmp_path):
    db = str(tmp_path / "prices.db")
    ids = ["1001", "1002", "1003", "1004"]
    uni = pd.DataFrame(dict(stock_id=ids, meta_sector=["有行情"] * 2 + ["整群缺"] * 2))
    day = pd.Timestamp("2026-12-23").date()
    px = pd.DataFrame([(sid, dt.date(), 0. if dt.date() != day else pct)
                       for sid, pct in zip(ids, [1., float("inf"), float("inf"), -float("inf")])
                       for dt in pd.bdate_range(end=day, periods=3)],
                      columns=["stock_id", "date", "change_pct"])
    with duckdb.connect(db) as con:
        con.execute("CREATE TABLE daily_prices AS SELECT * FROM px")
    actual = perf.calc_cumulative_meta(uni, db, as_of=day)
    with duckdb.connect(db) as con:
        con.execute("UPDATE daily_prices SET change_pct = NULL WHERE NOT isfinite(change_pct)")
    assert actual == perf.calc_cumulative_meta(uni, db, as_of=day)
    rows = {r["meta_name"]: r for r in heat.returns_rows({}, actual)}
    assert rows["有行情"]["pct"] == 1.0 and rows["有行情"]["up_count"] == 1
    assert rows["整群缺"]["pct"] is None and rows["整群缺"]["cum3"] is None


@pytest.mark.parametrize("today_open", [True, False])
def test_intraday_today_not_in_calendar_still_ranks(tmp_path, monkeypatch, today_open):
    """桌電盤中官方日曆還沒有今天：今天的開市判斷改用 config.is_trading_day，3～21 日照算
    （2026-12-24 真資料主表整排「–」）。判今天沒開市就不採用。"""
    from datetime import date, timedelta
    import config
    today = date.today()
    days = list(pd.bdate_range(end=today - timedelta(days=1), periods=29).date) + [today]
    db = str(tmp_path / "today.db")
    uni = pd.DataFrame(dict(stock_id=["A"], meta_sector=["甲"]))
    with duckdb.connect(db) as con:
        con.execute("CREATE TABLE daily_prices(stock_id VARCHAR,date DATE,close DOUBLE,volume BIGINT,change_pct DOUBLE)")
        con.executemany("INSERT INTO daily_prices VALUES ('A',?,10,100,1)", [(d,) for d in days])
    past = set(days[:-1])
    monkeypatch.setattr("scrapers.trading_calendar.calendar_status",
                        lambda d: None if d == today else d in past)
    monkeypatch.setattr(config, "is_trading_day", lambda s: today_open)
    row, = perf.calc_cumulative_meta(uni, db, as_of=today)
    assert (row["confirmed_days"] >= 22) == today_open
    assert (heat.returns_rows({}, [row])[0]["cum21"] is not None) == today_open
