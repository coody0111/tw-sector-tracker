"""族群熱度整合進族群績效（2026-11-02）：index 最上方的熱度區、推薦發布時只換那一段、舊 heat.html 轉址。"""
import inspect
import json

import pytest

from export import heat_section
from export.heat_generator import generate, render
from export.heat_section import END, START, patch_index, render_section


def _sector(rank, name, prev=None, status="上攻中"):
    m = [{"rank": 1, "stock_id": "3147", "stock_name": "大<綜>", "close": 100.0, "ret21": 26.5, "net5_lots": 1200}]
    return {"sector": name, "rank": rank, "prev_rank": prev, "score": 98.3 - rank, "n": 11, "ret5": 5.8, "ret21": 15.1,
            "inst_ratio": 0.36, "inst_breadth": 72.7, "above_ma20": 81.8, "limit_up": 1, "foreign_chg": None,
            "big_chg": 0.18, "status": status, "leaders": m, "members": m}


def _heat():
    top = [_sector(1, "雲端/系統整合", 3), _sector(2, "電子製造服務", None), _sector(3, "通訊IC", 1, "拉回中")]
    return {"date": "2026-10-27", "compare_date": "2026-10-20", "sectors": top, "top": top,
            "heating": [top[1]], "cooling": [{"sector": "PCB", "prev_rank": 4, "rank": 12}]}


def _returns():
    names = ["雲端/系統整合", "電子製造服務", "通訊IC"] + [f"G{i}" for i in range(8)] + ["PCB"]
    prev = [3, None, 1, 2, 5, 6, 7, 8, 9, 10, 11, 4]
    return [dict(meta_name=name, cum21=20-i, prev_cum21=20-rank if rank else None,
                 compare_date="2026-10-20") for i, (name, rank) in enumerate(zip(names, prev))]


def test_section_has_table_movers_and_rank_change():
    html = render_section(_heat(), _returns())
    for text in ("族群熱度與漲幅", "12 個族群", "熱度 10/27 收盤資料", "進榜", "掉出", "PCB", "#4 → #12",
                 "跟 10/20 比", 'id="heat"'):
        assert text in html, text
    assert '<span class="up">▲2</span>' in html and '<span class="down">▼2</span>' in html and "新進" in html
    # 2026-12-03：展開成員拿掉（跟點族群名稱開的側欄重複），名稱改成開側欄
    assert "aria-controls" not in html and 'onclick="selectGroup(this.dataset.metaName)"' in html
    assert html.startswith(START) and html.endswith(END)
    assert "剛轉熱" not in html and "hot-grid" not in html          # 前 3 名卡片跟表格重複，拿掉


def test_section_empty_state():
    assert "還沒有熱度資料" in render_section(None) and "還沒有熱度資料" in render_section({"top": []})


def test_name_cell_shows_liquid_over_total():
    from export.heat_section import _name_cell

    assert "6／24 檔" in _name_cell("LED", 6, True, n_all=24)


def test_name_cell_without_heat_shows_total_only():
    html = render_section({"date": "2026-12-03", "member_counts": {"LED": 24}},
                          [{"meta_name": "LED", "pct": 0.0, "clickable": True}])
    row = html.split('<tbody>', 1)[1].split('</tr>', 1)[0]
    assert "24 檔" in row and "／" not in row
    assert '<td class="r muted">—</td>' in row and 'title=' not in row


def test_heat_score_tooltip():
    heat = {"date": "2026-12-03", "sectors": [{**_sector(1, "LED"), "score": 98, "n": 6, "n_all": 24, "ret21": 8.35}]}
    html = render_section(heat)
    tip = "只算成交值 3,000 萬以上的成分股（6／24 檔），21 日中位數 +8.35%（12/03）"
    assert f'tabindex="0" title="{tip}"' in html
    assert 'data-sort-value="98"' in html and "6／24 檔" in html


def test_section_merges_equal_weight_returns():
    """熱度表帶上等權漲幅（今日～21 日）；只依 21 日漲幅排，缺值置後（2026-12-03 合併族群漲幅表）。"""
    from export.heat_section import returns_rows
    rows = returns_rows({"雲端/系統整合": 1.5, "新族群": 0.3},
                        [{"meta_name": "雲端/系統整合", "cum1": 1.5, "cum3": 2, "cum5": 3, "cum7": 4, "cum14": 5, "cum21": 6},
                         {"meta_name": "新族群", "cum1": 0.3, "cum3": 1, "cum5": 1, "cum7": None, "cum14": None, "cum21": None}])
    html = render_section(_heat(), rows)
    assert "+1.50%" in html and "+6.00%" in html
    assert html.index("雲端/系統整合") < min(html.index("通訊IC"), html.index("新族群"))


def test_patch_requires_context_then_replaces(tmp_path):
    p = tmp_path / "index.html"
    old = '<html><body><div class="page-shell"><section>市場</section></div></body></html>'
    p.write_text(old, encoding="utf-8")
    assert not patch_index(_heat(), str(p)) and p.read_text(encoding="utf-8") == old
    p.write_text("<title>族群總覽 2026-10-27</title>const DATA_MODE = 'close';" +
                 render_section(None, quote_date="2026-10-27") + "<section>市場</section>", encoding="utf-8")
    assert patch_index(_heat(), str(p))
    first = p.read_text(encoding="utf-8")
    assert first.count(START) == 1 and first.index("族群熱度與漲幅") < first.index("市場")
    one = _heat()["top"][:1]
    assert patch_index({**_heat(), "top": one, "sectors": one}, str(p))
    again = p.read_text(encoding="utf-8")
    assert again.count(START) == 1 and "1 個族群" in again and "3 個族群" not in again


def test_patch_leaves_unknown_or_missing_file(tmp_path):
    assert patch_index(_heat(), str(tmp_path / "none.html")) is False
    p = tmp_path / "x.html"
    p.write_text("<html></html>", encoding="utf-8")
    assert patch_index(_heat(), str(p)) is False and p.read_text(encoding="utf-8") == "<html></html>"


def test_old_heat_url_redirects(tmp_path):
    assert 'url=index.html#heat' in render(_heat())
    out = tmp_path / "h.html"
    generate(_heat(), str(out))
    assert out.read_text(encoding="utf-8").startswith("<!doctype html>")


def test_main_and_index_wiring():
    import main
    from export import index_generator
    src = inspect.getsource(main._run_and_publish)
    assert 'patch_index_heat(payload["heat"])' in src
    assert 'generate_heat_html(payload["heat"])' in src
    assert "heat=_latest_heat()" in inspect.getsource(main.run)
    gen = inspect.getsource(index_generator.generate)
    assert "table_rows = returns_rows(" in gen and "render_heat_section(heat, table_rows" in gen and "HEAT_SECTION_CSS" in gen and 'href="heat.html"' not in gen


def test_section_css_colors_up_down_inside_hx():
    from export.heat_section import HEAT_SECTION_CSS
    for rule in (".hx .up{color:var(--up)}", ".hx .down{color:var(--down)}", ".hx .muted{color:var(--ink-3)}"):
        assert rule in HEAT_SECTION_CSS                        # index 沒有全域 .up/.down（bug-reports 2026-11-02）


def test_brief_module_is_compact():
    """2026-12-14 Cody：說明文字要重新想放什麼、版面精簡、用一個模塊包住。
    一行重點＋進榜／掉出＋「怎麼算」收合；長段說明不再整段攤開。"""
    html = render_section(_heat(), _returns())
    assert html.count('class="hx-brief"') == 1
    brief = html[html.index('class="hx-brief"'):html.index('class="hx-wrap"')]
    lead = brief[:brief.index('class="hx-mv"')]
    assert "法人買超占比 50%" in lead
    assert "回測" not in lead
    assert "進榜" in brief and "掉出" in brief and "#4 → #12" in brief
    how = brief[brief.index("<details"):brief.index("</details>")]
    assert "<summary" in how and "怎麼算" in how
    for detail in ("3,000 萬", "還原價", "等權", "不計入熱度", "點欄位排序"):
        assert detail in how, detail                             # 技術細節收進「怎麼算」
    assert 'class="hx-note"' not in html                          # 舊的一整段說明拿掉


@pytest.fixture
def heat_grade_file(tmp_path, monkeypatch):
    path = tmp_path / "heat_v2_grade.json"
    monkeypatch.setattr(heat_section, "HEAT_GRADE_PATH", path, raising=False)
    return path


_GRADE_RESULT = {
    "start": "2025-12-16", "end": "2026-06-21", "days": 123,
    "top_mean": 4.21, "all_mean": 2.34, "excess_mean": 1.87,
    "grade": "方向一致、沒證實", "t": 1.23, "first_half": 3.11, "second_half": 0.63,
    "generated": "2026-12-16",
}


def test_backtest_summary_comes_from_grade_file(heat_grade_file):
    heat_grade_file.write_text(json.dumps(_GRADE_RESULT), encoding="utf-8")
    how = render_section(_heat()).split('<details class="hx-how">', 1)[1].split("</details>", 1)[0]
    for text in ("2025-12-16", "2026-06-21", "123", "+4.21%", "+2.34%", "+1.87%",
                 "方向一致、沒證實", "1.23", "+3.11%", "+0.63%"):
        assert text in how
    assert "+3.8%" not in how and "沒有證據" not in how


@pytest.mark.parametrize("result", [None, "{", "[]", json.dumps({**_GRADE_RESULT, "top_mean": None}),
                                    json.dumps({key: value for key, value in _GRADE_RESULT.items() if key != "grade"})])
def test_backtest_summary_absent_without_usable_result(heat_grade_file, result):
    if result is not None:
        heat_grade_file.write_text(result, encoding="utf-8")
    html = render_section(_heat())
    assert '<li>回測' not in html
    assert "怎麼算" in html and "不計入熱度" in html


def test_no_old_hard_coded_backtest_numbers_in_renderer():
    source = inspect.getsource(heat_section)
    assert "3.8%" not in source and "1.4%" not in source


def test_section_has_no_side_padding():
    """熱度表要跟下面的大盤、族群 Top 10 面板左右對齊（2026-12-14 Cody：沒有跟熱力圖對齊）。"""
    from export.heat_section import HEAT_SECTION_CSS
    assert ".hx .section-head{padding:0 0 8px;" in HEAT_SECTION_CSS
    assert ".hx{" not in HEAT_SECTION_CSS   # 外框不加左右留白，區塊間距由 .page-shell 統一給
    assert "padding:0 4px" not in HEAT_SECTION_CSS and "padding:0 16px" not in HEAT_SECTION_CSS


def test_heat_table_drops_useless_columns():
    """2026-12-21 Cody：買超家數、站上 MA20、漲停沒有用，熱度表不再顯示；表頭與每列欄數一致。"""
    import re
    from export.heat_section import render_section
    heat = {"date": "2026-12-21", "sectors": [{"sector": "A", "score": 80, "inst_ratio": 0.3, "inst_breadth": 70,
                                               "above_ma20": 80, "limit_up": 2, "foreign_chg": 0.1, "big_chg": 0.2,
                                               "status": "持續"}, {"sector": "B"}]}
    html = render_section(heat, [{"meta_name": "C", "cum5": 1.0}])
    for gone in ("買超家數", "站上 MA20", "<th class=\"r\">漲停</th>"):
        assert gone not in html
    head = re.search(r"<thead>(.*?)</thead>", html).group(1)
    n_head = head.count("<th")
    for row in re.findall(r"<tr>(.*?)</tr>", re.search(r"<tbody>(.*?)</tbody>", html).group(1)):
        assert row.count("<td") == n_head


def test_patch_updates_top10_same_as_full_regeneration(tmp_path):
    """2026-12-29：晚上只更新表格，Top 10 方塊的熱度、排序值與日期停在前一天。更新後要跟整頁重產一模一樣。"""
    from datetime import date, datetime

    import pandas as pd
    from export.index_generator import generate as generate_index
    from processors.performance import calc_universe_performance

    names, ids = ["甲", "乙&丙", "丁"], ["1001", "1002", "1003"]
    uni = pd.DataFrame(dict(stock_id=ids, stock_name=names, meta_sector=names, sub_sector=names))
    px = pd.DataFrame(dict(stock_id=ids, change_pct=[-2, 0, 4], close=[10, 11, 12]))
    old = {"date": "2026-12-28", "sectors": [{"sector": "甲", "score": 92.4}, {"sector": "丁", "score": 10}]}
    new = {"date": "2026-12-29", "sectors": [{"sector": "甲", "score": 75}, {"sector": "乙&丙", "score": 93.2}]}

    def page(heat, name):
        path = tmp_path / name
        generate_index(date(2026, 12, 29), calc_universe_performance(uni, px), uni, {}, {}, px, {}, heat=heat,
                       stale_quotes={"1001": "10:10"}, generated_at=datetime(2026, 12, 29, 17), output_path=str(path))
        return path

    for before in (old, None):
        for after in (new, {}):
            patched = page(before, "patched.html")
            assert patch_index(after, str(patched))
            assert patched.read_text(encoding="utf-8") == page(after, "full.html").read_text(encoding="utf-8")
    html = page(new, "new.html").read_text(encoding="utf-8")
    assert 'data-heat="93.2"' in html and '<option value="heat">熱度（12/29）</option>' in html
