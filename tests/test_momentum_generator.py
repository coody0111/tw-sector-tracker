from datetime import date

from export.momentum_generator import (
    rs_sample_confidence, market_permission, classify_sector_state, build_sector_priority,
)


def test_rs_sample_confidence_tiers():
    assert rs_sample_confidence(10) == "A"
    assert rs_sample_confidence(15) == "A"
    assert rs_sample_confidence(9) == "B"
    assert rs_sample_confidence(5) == "B"
    assert rs_sample_confidence(4) == "C"
    assert rs_sample_confidence(0) == "C"


def test_market_permission_normal_for_up_tiers():
    regime = {"tier": "大漲", "taiex_change_pct": 2.1, "breadth_ratio": 0.72, "concentration_direction": None}
    result = market_permission(regime, index_date="2026-07-19", price_date="2026-07-19")
    assert result["permission"] == "normal"
    assert result["tier_text"] == "大漲"
    assert result["divergence_text"] == ""


def test_market_permission_defensive_for_down_tiers():
    regime = {"tier": "大跌", "taiex_change_pct": -2.3, "breadth_ratio": 0.22, "concentration_direction": None}
    result = market_permission(regime, index_date="2026-07-19", price_date="2026-07-19")
    assert result["permission"] == "defensive"
    assert "反手放空" not in result["advice_text"]
    assert "立刻砍" not in result["advice_text"]


def test_market_permission_selective_for_flat_tier_no_divergence():
    regime = {"tier": "持平", "taiex_change_pct": 0.1, "breadth_ratio": 0.48, "concentration_direction": None}
    result = market_permission(regime, index_date="2026-07-19", price_date="2026-07-19")
    assert result["permission"] == "selective"
    assert result["divergence_text"] == ""


def test_market_permission_shows_divergence_text_when_index_directional_but_flat_tier():
    """指數有方向(+1.8%)但廣度不足(42%)導致 classify_market_regime 降級成「持平」時，
    必須額外顯示背離原因，不能簡化成一般持平（spec §2.1）。"""
    regime = {"tier": "持平", "taiex_change_pct": 1.8, "breadth_ratio": 0.42, "concentration_direction": None}
    result = market_permission(regime, index_date="2026-07-19", price_date="2026-07-19")
    assert result["permission"] == "selective"
    assert "上漲" in result["divergence_text"]
    assert "42%" in result["divergence_text"]


def test_market_permission_includes_concentration_direction_when_present():
    regime = {"tier": "小漲", "taiex_change_pct": 0.5, "breadth_ratio": 0.55, "concentration_direction": "權值股撐盤"}
    result = market_permission(regime, index_date="2026-07-19", price_date="2026-07-19")
    assert "權值股撐盤" in result["divergence_text"]


def test_market_permission_unknown_when_dates_mismatch():
    """指數資料日期與個股行情日期不同時，降級unknown，不輸出市場操作文案（spec §2.1）。"""
    regime = {"tier": "大漲", "taiex_change_pct": 2.0, "breadth_ratio": 0.7, "concentration_direction": None}
    result = market_permission(regime, index_date="2026-07-18", price_date="2026-07-19")
    assert result["permission"] == "unknown"
    assert result["advice_text"] == ""


def test_market_permission_skips_date_check_when_dates_not_provided():
    """呼叫端沒傳日期時（例如舊呼叫路徑），不做日期檢查，直接照 tier 判斷（向後相容）。"""
    regime = {"tier": "大漲", "taiex_change_pct": 2.0, "breadth_ratio": 0.7, "concentration_direction": None}
    result = market_permission(regime)
    assert result["permission"] == "normal"


def test_market_permission_unknown_when_market_regime_empty():
    """market_regime=None（TAIEX整支API抓取失敗）時main.py會傳入market_regime or {}，
    這種「資料完全抓不到」的情況必須降級成unknown，不能落到tier預設值"持平"分支誤判成
    selective還輸出完整操作文案——這樣資料更不完整反而比「日期部分不一致」更寬鬆，方向反了
    （2026-07-19 debug-tasks.md Debugger回報的真實邊界情況，已修正）。"""
    result = market_permission({})
    assert result["permission"] == "unknown"
    assert result["advice_text"] == ""


def test_market_permission_unknown_when_tier_key_missing():
    """market_regime非空但缺"tier"欄位（資料殘缺不完整）時同樣要降級unknown，不能靠
    .get("tier","持平")的預設值悄悄當成正常持平判斷。"""
    result = market_permission({"taiex_change_pct": 0.1})
    assert result["permission"] == "unknown"
    assert result["advice_text"] == ""


def test_classify_sector_state_zhusheng_when_high_score_and_broad():
    data = {"observation_score": 80.0, "breadth_raw": 0.7, "continuation_raw": 4, "rs_raw": 3.0}
    assert classify_sector_state(data) == "主升"


def test_classify_sector_state_zhuanqiang_when_high_score_but_narrow():
    data = {"observation_score": 55.0, "breadth_raw": 0.3, "continuation_raw": 1, "rs_raw": 1.0}
    assert classify_sector_state(data) == "轉強"


def test_classify_sector_state_jitan_when_positive_rs_but_no_continuation():
    data = {"observation_score": 30.0, "breadth_raw": 0.4, "continuation_raw": 0, "rs_raw": 2.0}
    assert classify_sector_state(data) == "急彈"


def test_classify_sector_state_zhuanruo_when_negative_rs():
    data = {"observation_score": 20.0, "breadth_raw": 0.3, "continuation_raw": 0, "rs_raw": -1.5}
    assert classify_sector_state(data) == "轉弱"


def test_classify_sector_state_wait_when_score_none():
    data = {"observation_score": None, "breadth_raw": None, "continuation_raw": None, "rs_raw": None}
    assert classify_sector_state(data) == "等待確認"


def test_build_sector_priority_sorts_desc_and_limits_top_n():
    observation_scores = {
        "記憶體": {"observation_score": 82.0, "score_coverage": 1.0, "rs_raw": 4.1, "breadth_raw": 0.8,
                  "continuation_raw": 3, "volume_raw": 1.6, "chips_raw": 0.7, "partial_coverage": False},
        "航運": {"observation_score": 55.0, "score_coverage": 1.0, "rs_raw": 1.2, "breadth_raw": 0.6,
                "continuation_raw": 1, "volume_raw": 1.1, "chips_raw": 0.5, "partial_coverage": False},
        "金融": {"observation_score": 20.0, "score_coverage": 0.9, "rs_raw": -1.0, "breadth_raw": 0.2,
                "continuation_raw": 0, "volume_raw": 0.8, "chips_raw": None, "partial_coverage": True},
    }
    result = build_sector_priority(observation_scores, top_n=2)

    assert len(result) == 2
    assert result[0]["meta_name"] == "記憶體"
    assert result[0]["rank"] == 1
    assert result[1]["meta_name"] == "航運"
    assert result[1]["rank"] == 2


def test_build_sector_priority_none_score_sorts_last():
    observation_scores = {
        "A": {"observation_score": 10.0, "score_coverage": 1.0, "rs_raw": None, "breadth_raw": None,
              "continuation_raw": None, "volume_raw": None, "chips_raw": None, "partial_coverage": False},
        "B": {"observation_score": None, "score_coverage": 0.0, "rs_raw": None, "breadth_raw": None,
              "continuation_raw": None, "volume_raw": None, "chips_raw": None, "partial_coverage": False},
    }
    result = build_sector_priority(observation_scores, top_n=5)
    assert [r["meta_name"] for r in result] == ["A", "B"]


from export.momentum_generator import determine_final_label, build_decision_table


def _base_stock_row(**overrides):
    row = {
        "stock_id": "2330", "stock_name": "台積電", "meta_sector": "半導體",
        "close": 900.0, "change_pct": 2.0, "ma5": 890.0, "ma10": 870.0, "ma20": 850.0, "ma60": 800.0,
        "ma_alignment": "多頭排列", "ma5_slope_down": False, "below_ma5": False, "big_black_proxy": False,
        "ma5_rising": True, "ma10_rising": True, "exit_3_rule_triggered": False, "entry_confirmed": True,
        "rs_score": 3.0, "rs_rank_pct": 0.9, "rs_market_score": 4.0, "rs_sample_count": 12,
        "daily_excess_pct": 1.5, "strength_tier": "超強",
    }
    row.update(overrides)
    return row


def test_determine_final_label_limit_down_takes_top_priority():
    """跌停風險優先權最高：即使同時符合出場條件命中，也只顯示跌停風險（流動性風險最急迫）。"""
    row = _base_stock_row(change_pct=-9.6, exit_3_rule_triggered=True, strength_tier="超弱")
    label = determine_final_label(row, "defensive", "轉弱", {})
    assert label == "跌停風險"


def test_determine_final_label_exit_condition_hit():
    """2026-12-09 起出場看持有中的逆轟訊號（exit_hit），三原則不再觸發出場。"""
    row = _base_stock_row(change_pct=-5.0, exit_hit="停損", strength_tier="超弱")
    assert determine_final_label(row, "normal", "主升", {}) == "出場條件命中"
    row = _base_stock_row(change_pct=-5.0, exit_3_rule_triggered=True, strength_tier="超弱")
    assert determine_final_label(row, "normal", "主升", {}) != "出場條件命中"


def test_determine_final_label_entry_candidate_when_all_gates_pass():
    row = _base_stock_row()
    bullish_map = {"2330": {"stock_id": "2330", "volume_confirmed": True}}
    label = determine_final_label(row, "normal", "主升", bullish_map)
    assert label == "進場候選"


def test_determine_final_label_blocked_by_low_rs_confidence():
    """RS樣本信心是C（<5檔）時，即使其他閘門都成立，也不能升級成進場候選（spec §3.2/§3.4）。"""
    row = _base_stock_row(rs_sample_count=3)
    bullish_map = {"2330": {"stock_id": "2330", "volume_confirmed": True}}
    label = determine_final_label(row, "normal", "主升", bullish_map)
    assert label != "進場候選"
    assert label == "續強觀察"


def test_determine_final_label_blocked_by_missing_volume_confirmed():
    row = _base_stock_row()
    bullish_map = {"2330": {"stock_id": "2330", "volume_confirmed": False}}
    label = determine_final_label(row, "normal", "主升", bullish_map)
    assert label != "進場候選"


def test_determine_final_label_blocked_when_not_in_bullish_new_high_list():
    row = _base_stock_row()
    label = determine_final_label(row, "normal", "主升", {})  # 2330不在B3清單
    assert label != "進場候選"


def test_determine_final_label_blocked_when_market_defensive():
    row = _base_stock_row()
    bullish_map = {"2330": {"stock_id": "2330", "volume_confirmed": True}}
    label = determine_final_label(row, "defensive", "主升", bullish_map)
    assert label == "風險升高"


def test_determine_final_label_risk_elevated_for_weak_tier():
    row = _base_stock_row(strength_tier="弱", ma_alignment="空頭排列", entry_confirmed=False)
    label = determine_final_label(row, "normal", "轉弱", {})
    assert label == "風險升高"


def test_determine_final_label_risk_elevated_for_superweak_without_exit_trigger():
    """超弱(strength_tier)但exit_3_rule_triggered=False時（例如未來呼叫端資料組成方式改變，
    不再保證兩者一定同時成立）仍要被分類成風險升高，不能悄悄落到最中性的等待確認
    （這是code review抓到的邊界情況：determine_final_label()本身不應該依賴
    screener/signals.py目前「超弱一定伴隨exit_3_rule_triggered=True」這個外部巧合）。"""
    row = _base_stock_row(strength_tier="超弱", exit_3_rule_triggered=False, entry_confirmed=False)
    label = determine_final_label(row, "normal", "轉弱", {})
    assert label == "風險升高"


def test_determine_final_label_continued_strength_watch_when_gate_incomplete():
    """超強/強但進場閘門不完整（例如不在B3清單）時，顯示續強觀察，不是進場候選。"""
    row = _base_stock_row(strength_tier="強")
    label = determine_final_label(row, "normal", "轉強", {})
    assert label == "續強觀察"


def test_determine_final_label_wait_for_confirmation_default():
    row = _base_stock_row(strength_tier="整理", ma_alignment="糾結", entry_confirmed=False, rs_rank_pct=None)
    label = determine_final_label(row, "selective", "等待確認", {})
    assert label == "等待確認"


def test_build_decision_table_groups_by_sector_strength_and_sorts():
    momentum_results = [
        _base_stock_row(stock_id="2330", stock_name="台積電", meta_sector="半導體", rs_rank_pct=0.9, strength_tier="超強"),
        _base_stock_row(stock_id="2454", stock_name="聯發科", meta_sector="半導體", rs_rank_pct=0.5, strength_tier="強"),
        _base_stock_row(stock_id="2603", stock_name="長榮", meta_sector="航運", rs_rank_pct=0.3, strength_tier="整理", ma_alignment="糾結"),
    ]
    sector_states = {"半導體": "主升", "航運": "等待確認"}
    table = build_decision_table(momentum_results, [], "normal", sector_states)

    ids = [r["stock_id"] for r in table]
    assert ids == ["2330", "2454", "2603"]  # 半導體(較強族群)優先，組內2330>2454
    assert table[0]["sector_state"] == "主升"
    assert table[0]["rs_confidence"] == "A"  # rs_sample_count=12


def test_build_decision_table_includes_entry_and_exit_evidence():
    momentum_results = [_base_stock_row()]
    bullish_results = [{"stock_id": "2330", "stock_name": "台積電", "meta_sector": "半導體",
                         "close": 900.0, "change_pct": 2.0, "ma5": 890.0, "ma10": 870.0, "ma60": 800.0,
                         "lookback_days": 60, "volume_ratio_20d": 1.8, "volume_confirmed": True}]
    sector_states = {"半導體": "主升"}
    table = build_decision_table(momentum_results, bullish_results, "normal", sector_states)

    row = table[0]
    assert row["final_label"] == "進場候選"
    assert ("多頭排列＋創新高（B3清單內）", True) in row["entry_evidence"]
    assert ("量能確認（B3量比≥1.5）", True) in row["entry_evidence"]
    assert row["exit_evidence"] == [("沒有持有中的逆轟訊號", False)]


def test_build_decision_table_exit_from_position():
    """持有中的逆轟訊號今天碰到停損 → 出場條件命中，證據列出停損線。"""
    from datetime import date
    pos = {"2330": {"state": "出場", "hit": "停損", "entry_date": date(2026, 12, 1), "entry": 100.0, "close": 93.0,
                    "peak": 102.0, "hold": 5, "stop": 94.0, "trail": 81.6, "signal_date": "2026-11-28"}}
    table = build_decision_table([_base_stock_row()], [], "normal", {"半導體": "主升"}, positions=pos)
    row = table[0]
    assert row["final_label"] == "出場條件命中"
    assert ("收盤跌破停損 94.00（進場 −6%）", True) in row["exit_evidence"]
    assert ("出場：12/01 進場 100.00", True) in row["exit_evidence"]   # 出場當天第一行寫出場（Debugger 🟡3）


def test_build_decision_table_defaults_to_wait_for_confirmation_when_sector_missing_from_states():
    """momentum_results裡的股票所屬族群沒有出現在sector_states dict時（例如新族群還沒被
    calc_meta_observation_scores()算過），sector_state要保守預設為等待確認，不能crash
    或誤判成主升/轉強讓它意外通過進場閘門。"""
    momentum_results = [
        _base_stock_row(stock_id="9999", stock_name="新族群股", meta_sector="新族群"),
    ]
    table = build_decision_table(momentum_results, [], "normal", {})  # sector_states為空dict

    assert table[0]["sector_state"] == "等待確認"
    assert table[0]["final_label"] != "進場候選"  # 等待確認不在entry_gate允許的{主升,轉強}內


from export.momentum_generator import selloff_risk_zone, build_streak_cards


def test_selloff_risk_zone_uses_daily_excess_pct_not_rs_market_score():
    """關鍵回歸：急殺風險區必須用daily_excess_pct（單日抗跌），不能誤用5日rs_market_score
    （v2 spec §3.1 明訂，這是舊plan犯過的錯）。這檔股票今日抗跌(daily_excess_pct>0)但
    5日相對大盤是負的(rs_market_score<0)，應該被列入抗跌候選。"""
    momentum_results = [
        {"stock_id": "2609", "stock_name": "陽明", "meta_sector": "航運",
         "change_pct": -0.5, "daily_excess_pct": 1.2, "rs_market_score": -2.0},
    ]
    result = selloff_risk_zone(momentum_results)
    assert [r["stock_id"] for r in result["resilient"]] == ["2609"]


def test_selloff_risk_zone_splits_resilient_and_limit_down():
    momentum_results = [
        {"stock_id": "2609", "stock_name": "陽明", "meta_sector": "航運",
         "change_pct": 1.2, "daily_excess_pct": 3.0, "rs_market_score": 1.0},
        {"stock_id": "2617", "stock_name": "台航", "meta_sector": "航運",
         "change_pct": -0.4, "daily_excess_pct": 1.4, "rs_market_score": 0.5},
        {"stock_id": "2023", "stock_name": "燁輝", "meta_sector": "鋼鐵",
         "change_pct": -9.7, "daily_excess_pct": -8.0, "rs_market_score": -7.0},
        {"stock_id": "9999", "stock_name": "無關股", "meta_sector": "其他",
         "change_pct": -1.0, "daily_excess_pct": -0.5, "rs_market_score": -0.2},
    ]
    result = selloff_risk_zone(momentum_results)

    resilient_ids = [r["stock_id"] for r in result["resilient"]]
    limit_down_ids = [r["stock_id"] for r in result["limit_down"]]
    assert resilient_ids == ["2609", "2617"]  # daily_excess_pct>0，依分數降冪
    assert limit_down_ids == ["2023"]
    assert "9999" not in resilient_ids and "9999" not in limit_down_ids


def test_selloff_risk_zone_limit_down_takes_precedence_over_resilient():
    momentum_results = [
        {"stock_id": "1111", "stock_name": "極端股", "meta_sector": "測試",
         "change_pct": -9.6, "daily_excess_pct": 2.0, "rs_market_score": 3.0},
    ]
    result = selloff_risk_zone(momentum_results)
    assert [r["stock_id"] for r in result["limit_down"]] == ["1111"]
    assert result["resilient"] == []


def test_build_streak_cards_carries_breakout_volume_confirmed():
    limit_up_results = [
        {"stock_id": "6770", "stock_name": "力積電", "meta_sector": "半導體", "close": 50.0,
         "change_pct": 9.8, "volume": 100000, "limit_up_streak": 4,
         "volume_declining_streak": True, "breakout_volume_confirmed": True},
        {"stock_id": "1560", "stock_name": "中砂", "meta_sector": "工具機", "close": 80.0,
         "change_pct": 9.9, "volume": 50000, "limit_up_streak": 3,
         "volume_declining_streak": True, "breakout_volume_confirmed": False},
    ]
    cards = build_streak_cards(limit_up_results)

    assert cards[0]["stock_id"] == "6770"
    assert cards[0]["breakout_volume_confirmed"] is True
    assert cards[1]["breakout_volume_confirmed"] is False


from export.momentum_generator import generate, BANNED_PHRASES


def _sample_decision_row(**overrides):
    row = {
        "stock_id": "2330", "stock_name": "台積電", "meta_sector": "半導體", "sector_state": "主升",
        "close": 900.0, "change_pct": 2.0, "strength_tier": "超強", "rs_rank_pct": 0.9,
        "rs_sample_count": 12, "rs_confidence": "A", "rs_market_score": 4.0, "daily_excess_pct": 1.5,
        "final_label": "進場候選",
        "entry_evidence": [("多頭排列＋創新高（B3清單內）", True), ("量能確認（B3量比≥1.5）", True),
                            ("動能確認：MA5/MA10皆上揚", True)],
        "exit_evidence": [("跌破五日線", False), ("五日線下彎", False), ("重挫proxy（單日跌幅近似，非完整K棒長黑）", False)],
        "ma": {"ma5": 890.0, "ma10": 870.0, "ma20": 850.0, "ma60": 800.0},
    }
    row.update(overrides)
    return row


def test_generate_returns_false_and_skips_write_when_decision_table_empty(tmp_path):
    output_path = tmp_path / "momentum.html"
    permission = {"permission": "normal", "tier_text": "小漲", "divergence_text": "", "advice_text": "正常尋找進場候選"}

    result = generate(date(2026, 7, 19), permission, [], [], {}, [], output_path=str(output_path))

    assert result is False
    assert not output_path.exists()


def test_generate_writes_page_with_core_sections(tmp_path):
    output_path = tmp_path / "momentum.html"
    permission = {"permission": "normal", "tier_text": "小漲", "divergence_text": "", "advice_text": "正常尋找進場候選"}
    sector_priority = [{"meta_name": "半導體", "rank": 1, "observation_score": 82.0, "score_coverage": 1.0,
                        "sector_state": "主升", "partial_coverage": False}]
    decision_table = [_sample_decision_row()]

    result = generate(date(2026, 7, 19), permission, sector_priority, decision_table, {}, [], output_path=str(output_path))

    assert result is True
    html = output_path.read_text(encoding="utf-8")
    assert "台積電" in html
    assert "進場候選" in html
    assert "半導體" in html


def test_generate_renders_none_rs_rank_pct_alongside_populated_row(tmp_path):
    """decision_table混合rs_rank_pct=None（例如RS樣本不足5日窗口）與有值的股票時，
    None的那列要正確render成佔位符號，不能crash或讓表格欄位數量對不上
    （code review抓到：Task5先前只在_sample_decision_row()固定用0.9測試，
    沒有render層級驗證None分支，也沒有混合案例）。"""
    output_path = tmp_path / "momentum.html"
    permission = {"permission": "normal", "tier_text": "小漲", "divergence_text": "", "advice_text": ""}
    decision_table = [
        _sample_decision_row(),  # rs_rank_pct=0.9 (有值)
        _sample_decision_row(stock_id="2454", stock_name="聯發科", rs_rank_pct=None, rs_confidence="C"),
    ]

    result = generate(date(2026, 7, 19), permission, [], decision_table, {}, [], output_path=str(output_path))

    assert result is True
    html = output_path.read_text(encoding="utf-8")
    assert "台積電" in html
    assert "聯發科" in html
    # 8 = <thead>標題列1 + 進場候選tbody資料列2 + 其餘5個分頁籤標籤各自的空狀態列
    # （6個分頁籤tbody，兩檔都是進場候選，其餘5個標籤沒有股票，各自render一個空狀態<tr>）。
    assert html.count("<tr>") == 8
    assert html.count("</tr>") == 8
    assert '<td class="r">─</td>' in html  # None的rs_rank_pct正確render成佔位符號


def test_generate_never_contains_banned_command_phrases(tmp_path):
    """v2 spec §4.2 上線前全文搜尋禁止字樣的回歸測試——這是最終驗收條件的核心測試。"""
    output_path = tmp_path / "momentum.html"
    permission = {"permission": "defensive", "tier_text": "大跌", "divergence_text": "資金集中診斷：中小型輪動。",
                  "advice_text": "停止一般追價，優先檢視抗跌個股與持有風險；本區不建議任何放空操作。"}
    sector_priority = [{"meta_name": "半導體", "rank": 1, "observation_score": 30.0, "score_coverage": 1.0,
                        "sector_state": "轉弱", "partial_coverage": False}]
    decision_table = [_sample_decision_row(final_label="出場條件命中", strength_tier="超弱")]
    risk_zone = {
        "resilient": [{"stock_id": "2609", "stock_name": "陽明", "meta_sector": "航運",
                       "change_pct": 1.2, "daily_excess_pct": 3.0}],
        "limit_down": [{"stock_id": "2023", "stock_name": "燁輝", "meta_sector": "鋼鐵", "change_pct": -9.7}],
    }

    generate(date(2026, 7, 19), permission, sector_priority, decision_table, risk_zone, [], output_path=str(output_path))

    html = output_path.read_text(encoding="utf-8")
    for phrase in BANNED_PHRASES:
        assert phrase not in html, f"頁面出現禁用命令式文案：{phrase}"


def test_generate_escapes_malicious_stock_name(tmp_path):
    """股票名稱來自 universe.csv，頁面會發布到 GitHub Pages，比照 chips_generator.py 既有防護。"""
    output_path = tmp_path / "momentum.html"
    permission = {"permission": "normal", "tier_text": "小漲", "divergence_text": "", "advice_text": ""}
    decision_table = [_sample_decision_row(stock_name="<script>alert(1)</script>")]

    generate(date(2026, 7, 19), permission, [], decision_table, {}, [], output_path=str(output_path))

    html = output_path.read_text(encoding="utf-8")
    assert "<script>alert(1)</script>" not in html


def test_generate_renders_risk_zone_only_when_defensive(tmp_path):
    output_path = tmp_path / "momentum.html"
    permission = {"permission": "normal", "tier_text": "小漲", "divergence_text": "", "advice_text": ""}
    decision_table = [_sample_decision_row()]
    risk_zone = {"resilient": [{"stock_id": "2609", "stock_name": "陽明", "meta_sector": "航運",
                                "change_pct": 1.2, "daily_excess_pct": 3.0}], "limit_down": []}

    generate(date(2026, 7, 19), permission, [], decision_table, risk_zone, [], output_path=str(output_path))

    html = output_path.read_text(encoding="utf-8")
    assert "陽明" not in html  # market_permission=normal，急殺風險區不渲染


def test_generate_renders_risk_zone_when_defensive(tmp_path):
    output_path = tmp_path / "momentum.html"
    permission = {"permission": "defensive", "tier_text": "大跌", "divergence_text": "", "advice_text": ""}
    decision_table = [_sample_decision_row()]
    risk_zone = {"resilient": [{"stock_id": "2609", "stock_name": "陽明", "meta_sector": "航運",
                                "change_pct": 1.2, "daily_excess_pct": 3.0}], "limit_down": []}

    generate(date(2026, 7, 19), permission, [], decision_table, risk_zone, [], output_path=str(output_path))

    html = output_path.read_text(encoding="utf-8")
    assert "陽明" in html


def test_generate_unknown_permission_suppresses_advice_text(tmp_path):
    output_path = tmp_path / "momentum.html"
    permission = {"permission": "unknown", "tier_text": "資料日期不一致",
                  "divergence_text": "指數資料日期 2026-07-18 與個股行情日期 2026-07-19 不同，暫不輸出市場操作許可。",
                  "advice_text": ""}
    decision_table = [_sample_decision_row()]

    generate(date(2026, 7, 19), permission, [], decision_table, {}, [], output_path=str(output_path))

    html = output_path.read_text(encoding="utf-8")
    assert "資料日期不一致" in html


def test_generate_renders_decision_tabs_with_correct_counts(tmp_path):
    """Cody回報決策表格「超級多檔」，先改成預設收合，Cody後來改口要「分頁籤」——6個標籤
    各自一個tab，點哪個看哪個。tab按鈕上要顯示正確的檔數，且只有預設分頁籤(進場候選)的
    tbody預設可見，其餘5個標籤的tbody要有hidden屬性。"""
    output_path = tmp_path / "momentum.html"
    permission = {"permission": "normal", "tier_text": "小漲", "divergence_text": "", "advice_text": ""}
    decision_table = [
        _sample_decision_row(stock_id="2330", stock_name="台積電", final_label="進場候選"),
        _sample_decision_row(stock_id="2454", stock_name="聯發科", final_label="等待確認"),
        _sample_decision_row(stock_id="2317", stock_name="鴻海", final_label="等待確認"),
        _sample_decision_row(stock_id="1101", stock_name="台泥", final_label="風險升高"),
    ]

    result = generate(date(2026, 7, 19), permission, [], decision_table, {}, [], output_path=str(output_path))

    assert result is True
    html = output_path.read_text(encoding="utf-8")
    assert "台積電" in html
    assert "聯發科" in html
    assert "鴻海" in html
    assert "台泥" in html
    assert 'data-label="進場候選"' in html
    assert 'data-label="等待確認"' in html
    # tab按鈕上的檔數：進場候選1、等待確認2、風險升高1、其餘0
    assert '進場候選 <span class="cnt">1</span>' in html
    assert '等待確認 <span class="cnt">2</span>' in html
    assert '風險升高 <span class="cnt">1</span>' in html
    assert '出場條件命中 <span class="cnt">0</span>' in html
    # 預設分頁籤(進場候選)可見，其餘5個標籤的tbody要有hidden
    assert '<tbody data-label="進場候選">' in html
    assert '<tbody data-label="等待確認" hidden>' in html
    assert 'onclick="switchDecisionTab(this.dataset.label)"' in html


def test_generate_renders_empty_state_for_tabs_with_no_matching_stocks(tmp_path):
    """標籤底下沒有任何股票時，該分頁籤的tbody要顯示空狀態文字，不能整個tab消失不見
    （資料完整性：6個tbody一定都存在，不管有沒有資料）。"""
    output_path = tmp_path / "momentum.html"
    permission = {"permission": "normal", "tier_text": "小漲", "divergence_text": "", "advice_text": ""}
    decision_table = [
        _sample_decision_row(stock_id="2330", stock_name="台積電", final_label="進場候選"),
    ]

    generate(date(2026, 7, 19), permission, [], decision_table, {}, [], output_path=str(output_path))

    html = output_path.read_text(encoding="utf-8")
    assert html.count("目前沒有符合的股票") == 5  # 除了進場候選，其餘5個標籤都是空的


def test_header_date_uses_shared_format_and_notes_lagging_sources(tmp_path):
    """頁首日期跟其他頁同格式（收盤快照／日期（週幾）時間）；指數或籌碼不同天才補一句（2026-10-26）。"""
    permission = {"permission": "normal", "tier_text": "小漲", "divergence_text": "", "advice_text": ""}
    out = tmp_path / "m.html"
    generate(date(2026, 10, 22), permission, [], [_sample_decision_row()], {}, [],
             index_date="2026-10-22", price_date="2026-10-22", chips_date="2026-10-22", output_path=str(out))
    html = out.read_text(encoding="utf-8")
    assert "<strong>收盤快照</strong><span>2026-10-22（週四）" in html and "・籌碼" not in html
    generate(date(2026, 10, 22), permission, [], [_sample_decision_row()], {}, [],
             index_date="2026-10-22", price_date="2026-10-22", chips_date="2026-10-21", output_path=str(out))
    assert "（週四）・籌碼 10-21｜更新 " in out.read_text(encoding="utf-8")


def test_streak_table_folds_single_day_rows():
    """只有 1 天的不算連續，先收起但資料留在頁面；全部都只有 1 天時直接列出（2026-12-30 Cody）。"""
    from bs4 import BeautifulSoup
    from export.momentum_generator import _streak_cards_html
    card = lambda sid, n: {"stock_id": sid, "stock_name": "甲", "meta_sector": "乙", "limit_up_streak": n, "volume_declining_streak": None, "breakout_volume_confirmed": False}
    soup = BeautifulSoup(_streak_cards_html([card("1", 3), card("2", 2), card("3", 1)]), "html.parser")
    assert [tr.has_attr("hidden") for tr in soup.select("tbody tr")] == [False, False, True]
    assert soup.button.get_text() == "顯示只有 1 天的 1 檔"
    assert [td.get_text() for td in soup.select("tbody tr")[0].find_all("td")] == ["1 甲乙", "乙", "3", "─", "否"]
    only = BeautifulSoup(_streak_cards_html([card("3", 1)]), "html.parser")
    assert only.button is None and not only.select("tr[hidden]")


def test_page_summary_matches_tabs_and_type_scale(tmp_path):
    import re
    from export import momentum_generator as mom
    out = tmp_path / "m.html"
    rows = [_sample_decision_row(), _sample_decision_row(stock_id="1", final_label="風險升高"), _sample_decision_row(stock_id="2", final_label="風險升高")]
    pos = lambda hit: {"state": "出場" if hit else "持有中", "hit": hit, "entry": 100.0, "close": 90.0, "hold": 5, "stop": 94.0, "trail": 84.8, "signal_date": "2026-12-01"}
    generate(date(2026, 12, 30), {"permission": "normal"}, [], rows, {}, [], output_path=str(out), positions={"7": pos("停損"), "8": pos(None)})
    html = out.read_text(encoding="utf-8")
    # 跟持有追蹤用同一個數字，同時跌停的也算（12/28 摘要 4、持有追蹤 7 對不起來）
    assert '今天出場</span><span class="ui-summary-value">1</span>' in html and "今天出場 1 檔" in html and "<span>跌停 0・</span><span>風險升高 2</span>" in html and "風險項目" not in html and "最終標籤" not in html
    own = mom._CSS.split("*{box-sizing:border-box}", 1)[1]
    assert set(re.findall(r"font-size:([\d.]+)rem", own)) <= {".75", ".8125", ".875", "1", "1.125", "1.5"}
    assert "font-size:" not in html.split("<body>")[1].split("<script>")[0]        # 不准再寫行內字級


def test_risk_zone_lists_limit_down_first_and_folds_long_tables():
    """大跌日抗跌候選有好幾百檔，跌停不可以被壓在最下面；資料全部留在頁面裡（2026-12-30 情境檢查）。"""
    from bs4 import BeautifulSoup
    from export.momentum_generator import _risk_zone_html
    row = lambda i: {"stock_id": str(i), "stock_name": "甲", "meta_sector": "乙", "change_pct": -9.8, "daily_excess_pct": 1.0}
    soup = BeautifulSoup(_risk_zone_html({"resilient": [row(i) for i in range(45)], "limit_down": [row(99)]}), "html.parser")
    assert [t["id"] for t in soup.select("table")] == ["riskDown", "riskHold"]
    assert len(soup.select("#riskHold tbody tr")) == 45 and len(soup.select("#riskHold tr[hidden]")) == 25
    assert [b.get_text() for b in soup.select("button.more-rows")] == ["顯示全部 45 檔"]
    assert "無" in _risk_zone_html({"resilient": [row(1)], "limit_down": []})


def test_switching_tab_returns_to_table_top(tmp_path):
    """長分頁捲到中間再切到短分頁，畫面會掉到別的區塊（2026-12-30 情境檢查，線上既有）。用 node 跑真的函式。"""
    import re, shutil, subprocess
    import pytest
    node = shutil.which("node")
    if not node:
        pytest.skip("沒有 node")
    out = tmp_path / "m.html"
    generate(date(2026, 12, 30), {"permission": "normal"}, [], [_sample_decision_row()], {}, [], output_path=str(out))
    fn = re.search(r"function switchDecisionTab\(label\)\{.*?\n\}", out.read_text(encoding="utf-8"), re.S).group(0)
    stub = """let to=[];const mk=t=>({getBoundingClientRect:()=>({top:t})});let blockTop=0;
global.window={scrollY:9000,scrollTo:(x,y)=>to.push(y)};global.getComputedStyle=()=>({top:'88px'});
global.document={querySelectorAll:()=>[],querySelector:s=>s==='.decision-block'?mk(blockTop):{}};
"""
    js = stub + fn + ";blockTop=-8000;switchDecisionTab('a');blockTop=300;switchDecisionTab('a');console.log(JSON.stringify(to))"
    got = subprocess.run([node, "-e", js], capture_output=True, text=True, encoding="utf-8")
    assert got.stdout.strip() == "[912]", got.stderr          # 9000 − 8000 − 88；還看得到表頭時不動


def test_every_block_shares_one_grid(tmp_path):
    """各區塊左右切齊、每張表第一欄同寬，不再左右兩欄各排各的（2026-12-30 Cody：「排版都歪掉了」）。"""
    out = tmp_path / "m.html"
    held = {"2330": {"state": "持有中", "hit": None, "entry": 100.0, "close": 105.0, "hold": 5, "stop": 94.0, "trail": 84.8, "signal_date": "2026-12-01"},
            "2454": {"state": "等進場", "signal_date": "2026-12-08"}}
    card = [{"stock_id": "1", "stock_name": "甲", "limit_up_streak": 2, "volume_declining_streak": None, "breakout_volume_confirmed": False}]
    generate(date(2026, 12, 30), {"permission": "normal"}, [], [_sample_decision_row()], {}, card, output_path=str(out), positions=held)
    html = out.read_text(encoding="utf-8")
    assert "main.ui-main{max-width:none}" in html and ".mt{table-layout:fixed}.mt th:first-child{width:24%}" in html
    assert 'class="two"' not in html
    order = [html.index(x + "</h2>") for x in ("個股決策主表", "等隔天開盤進場", "持有追蹤", "連續收近漲停")]
    assert order == sorted(order)


def test_long_tables_refold_after_sort(tmp_path):
    """排序後要照新順序重挑前幾筆，不是留著原來那幾檔（Debugger 2026-12-31 🔴）。用 node 跑真的程式。"""
    import re, shutil, subprocess
    import pytest
    node = shutil.which("node")
    if not node:
        pytest.skip("沒有 node")
    out = tmp_path / "m.html"
    generate(date(2026, 12, 30), {"permission": "normal"}, [], [_sample_decision_row()], {}, [], output_path=str(out))
    js = re.search(r"document\.querySelectorAll\('\.more-rows'\)\.forEach\(function\(b\)\{.*?\n  \}\);", out.read_text(encoding="utf-8"), re.S).group(0)
    stub = """const on={};const rows=[3,2,1].map(v=>({v,hidden:v===1,hasAttribute:()=>v===1}));
const table={tBodies:[{rows}],tHead:{addEventListener:(e,f)=>on.sort=f}};
const b={dataset:{rows:'2',label:'a',less:'b'},getAttribute:()=>'t',setAttribute(){},addEventListener:(e,f)=>on.more=f,getBoundingClientRect:()=>({top:1})};
global.document={getElementById:()=>table,querySelectorAll:()=>[b]};const seen=()=>rows.filter(r=>!r.hidden).map(r=>r.v);
"""
    run = stub + js + ";const o=[];rows.reverse();on.sort();o.push(seen());on.more();o.push(seen());on.more();o.push(seen());console.log(JSON.stringify(o))"
    got = subprocess.run([node, "-e", run], capture_output=True, text=True, encoding="utf-8")
    assert got.stdout.strip() == "[[1,2],[1,2,3],[1,2]]", got.stderr
