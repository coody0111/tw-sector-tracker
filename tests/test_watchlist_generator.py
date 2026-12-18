from datetime import date

import pandas as pd

from export.watchlist_generator import build_watchlist_rows, generate


def test_build_watchlist_rows_keeps_selected_ids_and_attaches_latest_market_data():
    universe = pd.DataFrame([
        {"stock_id": "2330", "stock_name": "台積電", "meta_sector": "晶圓代工"},
        {"stock_id": "2454", "stock_name": "聯發科", "meta_sector": "IC設計"},
    ])
    prices = pd.DataFrame([
        {"stock_id": "2330", "close": 100.0, "change_pct": 1.2, "date": "2026-09-04"},
        {"stock_id": "2454", "close": 80.0, "change_pct": -0.5, "date": "2026-09-04"},
    ])
    rows = build_watchlist_rows(
        universe,
        prices,
        selected_ids=["2454"],
        rolling_returns={"2454": {5: -2.0, 7: -1.0, 10: 3.0, 14: None}},
        oliver_analysis={"2454": {"weekly_structure": {"state": "bullish"}, "action_state": "watch"}},
    )

    assert [row["stock_id"] for row in rows] == ["2454"]
    assert rows[0]["close"] == 80.0
    assert rows[0]["roll5"] == -2.0
    assert rows[0]["roll14"] is None
    assert rows[0]["oliver"]["weekly_structure"]["state"] == "bullish"


def test_build_watchlist_rows_keeps_unknown_or_stale_selection():
    universe = pd.DataFrame([
        {"stock_id": "2330", "stock_name": "台積電", "meta_sector": "晶圓代工"},
    ])
    rows = build_watchlist_rows(
        universe,
        pd.DataFrame(),
        selected_ids=["2330", "9999"],
    )

    assert [row["stock_id"] for row in rows] == ["2330", "9999"]
    assert rows[0]["data_status"] == "no-data"
    assert rows[1]["data_status"] == "unknown-stock"


def test_generate_escapes_stock_names_and_includes_watchlist_contract(tmp_path):
    universe = pd.DataFrame([
        {"stock_id": "2330", "stock_name": '<img src=x onerror="alert(1)">', "meta_sector": "測試"},
    ])
    output = tmp_path / "watchlist.html"
    generate(
        date(2026, 9, 4),
        universe,
        pd.DataFrame(),
        oliver_analysis={
            "2330": {
                "weekly_structure": {"state": "bullish", "summary": "週線位於上升 10-week EMA 上方", "close_vs_10w_ema_pct": 3.2},
                "daily_cycle": {"state": "base", "summary": "近 20 日價格區間收斂"},
                "extension_state": "normal",
                "reversal_state": "none",
                "pivotal_point": {"status": "none", "trigger": None, "invalidation": None, "risk_pct": None},
                "risk_state": "normal",
                "action_state": "watch",
                "evidence": ["週線位於上升 10-week EMA 上方"],
                "uncertainty": ["門檻待回測"],
                "parameter_status": "unverified-project-parameters",
            }
        },
        market_context={
            "weekly_structure": {
                "state": "bullish",
                "summary": "TAIEX 週線位於上升 10-week EMA 上方",
                "close_vs_10w_ema_pct": 3.2,
            },
            "market_phase": "leading",
            "market_action": "normal-research",
            "as_of": "2026-09-04",
        },
        output_path=str(output),
    )
    html = output.read_text(encoding="utf-8")

    assert "tw-sector-watchlist-v1" in html
    assert "watchlist.html" in html
    assert "textContent=String(s ?? '')" in html
    assert "extension_state" in html
    assert "reversal_state" in html
    assert "Pivotal Point" in html
    assert "action_state" in html
    assert 'id="market-context"' in html
    assert "MARKET_CONTEXT" in html
    assert "normal-research" in html
    assert "EMA Crossback 向上" in html
    assert "EMA Crossback 向下警訊" in html
    # 資料 JSON 裡的 </ 要跳脫；合法的 </script> 只有頁尾那個和共用頁首量高度的那個（2026-10-26 改用 render_topbar）
    assert html.count("<script>") == html.count("</script>") == 2


def test_watchlist_cards_have_stock_chart_and_chips_summary(tmp_path):
    """2026-12-17 Cody：搜尋個股有各種分析，自選股沒有；自選股也要有 K 棒。
    每張卡片：首頁同一套 K 棒（日 K、成交量、MACD）＋籌碼摘要，共用一次 stocks/<代號>.json。"""
    from export.stock_chart_js import STOCK_CHART_CSS, STOCK_CHART_JS
    from export.stock_chips_view import STOCK_CARD_JS

    universe = pd.DataFrame([{"stock_id": "2330", "stock_name": "台積電", "meta_sector": "晶圓代工"}])
    output = tmp_path / "watchlist.html"
    generate(date(2026, 12, 17), universe, pd.DataFrame(), output_path=str(output))
    html = output.read_text(encoding="utf-8")
    assert STOCK_CHART_JS in html and STOCK_CHART_CSS in html and STOCK_CARD_JS in html
    assert 'data-stock-id="${attr(s.stock_id)}"' in html
    assert "stockKChartHTML(s.stock_name, {ids: false})" in html   # 一頁多張圖：不給 id（scEsc 會跳脫股名）
    mount = html.split("function mountCard(card) {", 1)[1].split("\n}", 1)[0]
    assert "fetchStockChipsPayload(card.dataset.stockId)" in mount
    assert "renderStockKChart(card, {payload: data" in mount and "keep:" in mount
    assert "renderStockChipsMini(p)" in mount and "這檔目前沒有籌碼資料" in mount
    render = html.split("function render() {", 1)[1].split("\n}", 1)[0]
    assert render.lstrip().startswith("destroyCardCharts();")   # 重畫前把舊圖收掉
    assert "forEach(mountCard)" in render


def test_index_and_watchlist_share_one_stock_chart(tmp_path):
    """K 棒只有一份程式（export/stock_chart_js.py），首頁、籌碼頁、自選股都嵌同一份，不准各自複製。"""
    from pathlib import Path
    from export.stock_chart_js import STOCK_CHART_JS

    for path in ("export/index_generator.py", "export/watchlist_generator.py", "export/chips_generator.py"):
        src = Path(path).read_text(encoding="utf-8")
        assert "{STOCK_CHART_JS}" in src
        assert "function renderStockKChart" not in src and "LIGHTWEIGHT_CHARTS_SRC" not in src
    assert STOCK_CHART_JS.count("async function renderStockKChart(") == 1


def test_exit_badges_match_python_and_ignore_missing_json(tmp_path):
    import json
    import subprocess
    from processors.branch_exit import exit_triggers, BACKTEST

    path = tmp_path / "watchlist.html"
    generate(date(2026, 12, 16), pd.DataFrame(), pd.DataFrame(), output_path=path)
    html = path.read_text(encoding="utf8")
    code = html[html.index("function exitTriggers("):html.index("function render()")]
    gone = {"status": "離場", "broker": "甲"}
    cases = [None, {}, {"error": "缺", "bottom": [gone]}, {"bottom": [gone]},
             {"pushers": [gone, dict(gone, broker="乙")]},
             {"bottom": [gone, dict(gone, status="減碼")], "pushers": [gone]}]
    script = """
const cases = %s;
const watchBacktest = %s;
const esc = String;
let location={protocol:"https:"};
let fetch=async()=>({ok:false});
async function check() {
  let el={dataset:{branchId:'2330'},innerHTML:''};
  await loadBranch(el);
  if(el.innerHTML)throw Error('404');
  fetch=async()=>{throw Error('network')};
  await loadBranch(el);
  if(el.innerHTML)throw Error('network');
  fetch=async()=>({ok:true,json:async()=>({branch:cases.at(-1)})});
  location.protocol='file:';
  await loadBranch(el);
  if(el.innerHTML)throw Error('file');
  location.protocol='https:';
  await loadBranch(el);
  console.log(JSON.stringify([cases.map(exitTriggers),el.innerHTML]));
}
check();
""" % (json.dumps(cases), json.dumps(BACKTEST))
    triggers, tag = json.loads(subprocess.check_output(["node", "-e", code + script], text=True, encoding="utf-8"))
    assert triggers == [exit_triggers(b) for b in cases]
    for text in ["底部離場 1 家（可信）", "推升離場 1 家（可信）", "1.70", "1.90", "3.71",
                 "chips.html#stock=2330", "<details"]:
        assert text in tag
    assert "1.07" not in tag


def test_watchlist_includes_emerging_rows_without_overriding_listed(tmp_path):
    """興櫃（2026-12-18）：自選頁收得到興櫃行情；卡片圖用均價模式。上市櫃同代號以上市櫃為準。"""
    import json
    import re
    universe = pd.DataFrame([{"stock_id": "2330", "stock_name": "台積電", "meta_sector": "半導體"}])
    output = tmp_path / "watchlist.html"
    extra = {"4573": {"stock_id": "4573", "stock_name": "高明鐵", "meta_sector": "興櫃", "market": "emerging",
                      "close": 349.63, "change_pct": 10.45, "date": "2026-12-17", "data_status": "ok"},
             "2330": {"stock_id": "2330", "stock_name": "假的", "market": "emerging", "data_status": "ok"}}
    generate(date(2026, 12, 17), universe, pd.DataFrame(), output_path=str(output), emerging_rows=extra)
    html = output.read_text(encoding="utf-8")
    market = json.loads(re.search(r"const MARKET_DATA = (\{.*?\});\n", html).group(1))
    assert market["4573"]["stock_name"] == "高明鐵" and market["4573"]["market"] == "emerging"
    assert market["2330"]["stock_name"] == "台積電"
    assert "market: card.dataset.market" in html and 'data-market=' in html


def test_emerging_watch_rows_reads_db_readonly(tmp_path, monkeypatch):
    import duckdb
    import main
    from storage import emerging as se
    db = tmp_path / "s.db"
    with duckdb.connect(str(db)) as con:
        se.ensure_table(con)
        se.upsert(con, [{"stock_id": "4573", "date": date.today(), "high": 2.0, "low": 1.0, "avg": 1.5,
                         "volume": 10, "amount": 15}])
    monkeypatch.setattr(se, "UNIVERSE_PATH", tmp_path / "u.csv")
    se.write_universe([("4573", "高明鐵")])
    monkeypatch.setattr(main, "_EMERGING_DB_PATH", str(db))
    assert main._emerging_watch_rows()["4573"]["close"] == 1.5
    monkeypatch.setattr(main, "_EMERGING_DB_PATH", str(tmp_path / "missing.db"))
    assert main._emerging_watch_rows() == {}                       # 讀不到就沒有興櫃卡片資料，不擋頁面
