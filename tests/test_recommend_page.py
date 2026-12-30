import inspect

from export.recommend_generator import BACKTEST_REF, generate, render


def _card(sid, name, **kw):
    c = {"stock_id": sid, "stock_name": name, "meta_sector": "銅箔基板", "strategy": "突破策略", "type": "整理",
         "routes": "法人,外資", "n_routes": 2, "signal_date": "2026-09-24", "signal_close": 337.5, "close": 337.5,
         "change_pct": 9.93, "since_signal_pct": 0.0, "bias10": 12.0, "below_ma60": False, "alerts": [],
         "vr": 3.0, "rng20": 18.0, "ret20_prev": 5.0, "status": "有效", "day_n": 1, "top21": False}
    return {**c, **kw}


def _payload(**kw):
    p = {
        "trade_date": "2026-09-24",
        "header": {"above_ma20_pct": 0.61, "limit_up": 18, "limit_down": 1, "fail_rate": 0.28, "fail_n": 39},
        "taiex_above_ma20": True, "taiex_ma20_gap": 0.028,
        "new": [{"sector": "銅箔基板", "count": 1, "cards": [_card("6672", "騰輝<電子>-KY", top21=True)]}],
        "active": [_card("2383", "台光電", signal_date="2026-09-22", day_n=3, close=1185.0, signal_close=1150.0,
                         since_signal_pct=3.04, alerts=["族群獨漲"])],
        "invalid": [_card("6274", "台燿", signal_date="2026-09-22", day_n=3, close=288.5, signal_close=310.0,
                          since_signal_pct=-6.94, status="失效")],
        "leaders": {"sectors": [{"rank": 1, "sector": "銅箔基板", "n": 5, "ret21": 38.2, "from_high": -1.0,
                                 "rng5": 4.1, "status": "整理中"}],
                    "stocks": [{"rank": 1, "stock_id": "6274", "stock_name": "台燿", "meta_sector": "銅箔基板",
                                "ret21": 82.4, "from_high": -12.6, "rng5": 5.6, "vr5_20": None, "status": "拉回中"}]},
        "scorecard": {"突破策略": {"n": 25, "mean_r": 0.5, "win_rate": 0.3, "payoff": 4.0, "pf": 1.5, "open_n": 3,
                                   "unfilled_n": 2,
                                   "by_type": [{"type": "整理", "n": 25, "mean_r": 0.5, "pf": 1.5}],
                                   "by_month": [{"month": "2026-09", "n": 25, "win_rate": 0.3, "mean_r": -0.4, "pf": 0.7}]}},
        "scorecard_rows": {"突破策略": [
            {"stock_id": "3017", "stock_name": "奇鋐", "signal_date": "2026-09-18", "type": "續攻", "entry_price": 1265.0,
             "exit_date": "2026-09-25", "exit_price": 1189.0, "exit_reason": "停損", "ret": -0.063,
             "r_multiple": -1.05, "mfe": 0.012, "hold_days": 5},
            {"stock_id": "6274", "stock_name": "台燿", "signal_date": "2026-09-10", "type": "整理", "entry_price": None,
             "exit_date": None, "exit_price": None, "exit_reason": "買不到", "ret": None, "r_multiple": None,
             "mfe": None, "hold_days": None}]},
    }
    return {**p, **kw}


def test_page_has_all_sections_and_precomputed_order():
    html = render(_payload())
    for text in ("今日（09/24）新訊號", "前幾天的推薦，仍有效", "已失效 1 檔", "近 21 天最強", "推薦成績單",
                 "近 21 天前 20 名", "在 MA20 之上", "28%"):   # 61%（股票池站上 MA20）12/21 拿掉
        assert text in html, text
    assert 'data-price="337.5"' in html
    assert ">329<" in html                         # 100 萬 × 1% ÷ (337.5 × 9%) = 329 股（股數照停損平均虧 9%，2026-12-08）
    assert ">317.25<" in html                      # 停損價 337.5 × 0.94
    assert '<span class="chip-cons">拉回中</span>' in html and "族群獨漲" in html
    assert 'href="recommend.html" aria-current="page"' in html


def test_page_escapes_names_and_marks_lagging_backtest():
    html = render(_payload())
    assert "騰輝&lt;電子&gt;-KY" in html and "騰輝<電子>" not in html
    assert "（低於回測）" in html                  # 已出場 25 筆、勝率 30% > 回測 25%，但 PF 1.5 < 回測
    assert f"回測 {BACKTEST_REF['pf']:.2f}" in html
    assert "買不到" in html and "停損" in html


def test_empty_payload_shows_empty_states():
    html = render({"trade_date": "2026-10-22", "header": {}, "new": [], "active": [], "invalid": [],
                   "leaders": {"stocks": [], "sectors": []}, "scorecard": {}, "scorecard_rows": {}})
    assert "今天（10/22）沒有新訊號" in html and "資料不足 22 個交易日" in html and "還沒有推薦紀錄" in html
    assert "加權指數" in html and "—" in html


def test_generate_writes_file(tmp_path):
    out = tmp_path / "recommend.html"
    generate(_payload(), output_path=str(out))
    assert out.read_text(encoding="utf-8").startswith("<!doctype html>")


def test_main_generates_and_pushes_recommend_page():
    """推薦頁改由 publish_recommend（資料到齊才發布）產生並推送，收盤流程不產（2026-10-27）。"""
    import main
    src = inspect.getsource(main._run_and_publish)
    assert "generate_recommend_html(payload)" in src and "_push_html(day, push_failures)" in src
    assert '"docs/recommend.html"' in inspect.getsource(main._push_html)


def test_mobile_single_column_can_shrink_below_table_width():
    """1fr 的最小寬度是內容（表格）寬，375px 會橫向捲動；要 minmax(0,1fr)（bug-reports 2026-10-26）。"""
    from export.recommend_generator import PAGE_CSS
    assert "grid-template-columns:1fr" not in PAGE_CSS


def test_withdrawn_block_shows_reason():
    html = render(_payload(withdrawn=[{"stock_id": "3537", "stock_name": "晶相光", "reason": "法人買超占股本排名前 12%（需前 10%）"}],
                           shareholder_date="2026-10-23"))
    assert "資料更新後撤回 1 檔" in html and "籌碼／集保補齊後不再符合" in html and "排名前 12%" in html


def test_sector_row_expands_to_member_ranking():
    p = _payload()
    p["leaders"]["sectors"][0]["members"] = [
        {"rank": 1, "stock_id": "6274", "stock_name": "台<燿>", "ret21": 82.4, "from_high": -12.6, "rng5": 5.6, "status": "拉回中"},
        {"rank": 2, "stock_id": "6213", "stock_name": "聯茂", "ret21": 51.5, "from_high": 0.0, "rng5": 10.1, "status": "上攻中"}]
    html = render(p)
    assert 'class="sec-toggle" aria-expanded="false" aria-controls="sec-m-0"' in html
    assert '<tr id="sec-m-0" class="sec-members" hidden>' in html
    assert "台&lt;燿&gt;" in html and html.index("6274 台&lt;燿&gt;") < html.index("6213 聯茂")
    assert 'querySelectorAll(".sec-toggle")' in html


def test_sector_without_members_is_plain_text():
    html = render(_payload())                      # 舊 payload 沒有 members → 不出現展開按鈕
    assert "sec-toggle\" aria-expanded" not in html


def test_distance_from_high_column_is_labelled_21d_with_tooltip():
    html = render(_payload())
    assert ">離 21 日高</th>" in html and "0.0% ＝ 收在 21 日新高" in html and ">離高點<" not in html


def test_shares_sized_on_actual_average_stop_loss():
    """2026-12-08 Cody「go」：停損看收盤、常跳空，實際停損平均虧 8.8%（不是 6%）→ 股數照 9% 算，每次停損平均虧總資金 1%。"""
    from export.recommend_generator import SIZE_LOSS, _shares
    assert SIZE_LOSS == 0.09
    assert _shares(100.0, 1_000_000) == 1111
    html = render(_payload())
    assert "SIZE_LOSS=0.09" in html.replace(" ", "") and "平均虧" in html


def test_backtest_ref_is_taiex_ma60_filtered():
    assert BACKTEST_REF == {"win_rate": 0.27, "payoff": 5.80, "mean_r": 1.17, "pf": 2.13}


def test_page_says_paused_not_no_match_and_no_longer_claims_never_blocks():
    """2026-12-08 實際產出：季線下被擋的那天不能寫「沒有股票符合條件」；大盤說明不能再寫「不會擋掉訊號」。"""
    html = render(_payload(new=[], paused_n=3, taiex_above_ma60=False, taiex_ma60_gap=-0.077))
    assert "沒有股票符合條件" not in html and "3 檔符合條件" in html
    assert "不會擋掉訊號" not in html
    assert "收盤後沒有股票符合條件" in render(_payload(new=[]))


def test_market_strip_drops_pool_above_ma20():
    """2026-12-21 Cody：推薦頁大盤資訊拿掉「股票池站上 MA20」，剩 3 格一列。"""
    from export.recommend_generator import _market
    html = _market({"above_ma20_pct": 0.61, "limit_up": 18, "limit_down": 1, "fail_rate": 0.28, "fail_n": 39}, True, 0.02)
    assert "站上 MA20" not in html and "61%" not in html
    assert html.count('class="mcell"') == 3

def test_strategy_pause_shown_in_market_strip_and_new_section():
    """2026-12-22 Cody 選 A：突破策略暫停時，頁面寫清楚暫停、各月回測、恢復條件，不能寫「沒有股票符合條件」。"""
    months = [{"month": "2026-09", "n": 53, "mean_r": -0.86}, {"month": "2026-10", "n": 56, "mean_r": -0.8},
              {"month": "2026-11", "n": 25, "mean_r": -1.65}]
    html = render(_payload(new=[], strategy_pause={"paused": True, "months": months}, strategy_paused_n=4))
    assert "突破策略暫停推薦" in html and "9 月 −0.86R" in html and "3 個月都轉正才恢復" in html
    assert "4 檔符合條件，不推薦" in html and "收盤後沒有股票符合條件" not in html
    assert "突破策略暫停" not in render(_payload(strategy_pause={"paused": False, "months": months}))


def test_scorecard_compares_with_same_period_backtest():
    """2026-12-22：成績單比較基準改「回測同期」，全期平均只放括號。"""
    sc = _payload()["scorecard"]["突破策略"]
    same = {"n": 50, "mean_r": -1.6, "win_rate": 0.02, "payoff": 0.01, "pf": 0.0, "start": "2026-10-20"}
    html = render(_payload(scorecard={"突破策略": {**sc, "backtest_same_period": same}}))
    assert "回測同期 −1.60R" in html or "回測同期 -1.60R" in html
    assert f"（全期 {BACKTEST_REF['pf']:.2f}）" in html


def test_leader_tables_stack_on_tablet_without_changing_backtest_split():
    html = render(_payload())
    assert 'class="split lead-tables"' in html
    assert '.lead-tables{grid-template-columns:minmax(504px,1fr) minmax(0,1.8fr)}' in html
    assert '@media(max-width:1200px){.lead-tables{grid-template-columns:minmax(0,1fr)}}' in html


def _score(live, back):
    from export.recommend_generator import _score_tiles
    return _score_tiles({"n": 53, **live, "backtest_same_period": {"n": 50, **back}})


def test_lag_mark_ignores_equal_display_and_small_r_gap():
    """2026-12-30 Cody：1.9% 對 2.0% 畫面都是 2%，卻標「低於回測」；每筆平均差 0.1R 以內也不標。"""
    same = {"win_rate": .02, "payoff": .0051, "pf": .000105, "mean_r": -1.60}
    assert "低於回測" not in _score({"win_rate": .0189, "payoff": .0050, "pf": .000097, "mean_r": -1.63}, same)
    assert "低於回測" not in _score({**same, "mean_r": -1.70}, same)
    assert _score({**same, "mean_r": -1.71}, same).count("低於回測") == 1
    assert _score({**same, "win_rate": .01}, same).count("低於回測") == 1


def test_market_cell_leads_with_ma60_which_blocks_recommendations():
    html = render(_payload(taiex_above_ma60=False, taiex_ma60_gap=-.0735))
    assert '季線下 <span class="num">7.3%</span>' in html and "暫停新倉・距 MA20" in html and "在 MA20 之上" not in html
    up = render(_payload(taiex_above_ma60=True, taiex_ma60_gap=.012))
    assert '季線上 <span class="num">1.2%</span>' in up and "暫停新倉・" not in up


def test_detail_lists_every_row_and_offers_expand_only_when_long():
    row = _payload()["scorecard_rows"]["突破策略"][0]
    long = render(_payload(scorecard_rows={"突破策略": [row] * 21}))
    assert long.count("3017 奇鋐") == 21 and "顯示全部 21 筆" in long      # 資料都在頁面裡，只是先收起
    assert 'id="score-more"' not in render(_payload(scorecard_rows={"突破策略": [row] * 20}))


def test_page_type_scale_and_pinned_heads():
    import re
    from export.recommend_generator import PAGE_CSS
    assert set(re.findall(r"font-size:([\d.]+)rem", PAGE_CSS)) <= {".75", ".8125", ".875", "1", "1.125", "1.5"}
    assert set(re.findall(r"font-weight:(\d+)", PAGE_CSS)) <= {"400", "500", "700"}
    html = render(_payload())
    assert html.count('class="hx-scroller"') == html.count("hx-wrap table-wrap") == 7
    assert ".capital{position:sticky" not in html


def test_sticky_name_column_keeps_row_lines():
    """合併框線會被固定欄的底色蓋掉，手機左右捲的表格要用 separate（2026-12-30 Debugger 🟡）。"""
    from export import momentum_generator, recommend_generator
    for css in (recommend_generator.PAGE_CSS, momentum_generator._CSS.split("*{box-sizing:border-box}", 1)[1]):
        assert "border-collapse:separate;border-spacing:0" in css and "border-collapse:collapse" not in css
