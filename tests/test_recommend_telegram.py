from recommend.telegram_format import compose_recommend_message


def _card(sid, sector, alerts=()):
    return {"stock_id": sid, "stock_name": "名<稱>", "meta_sector": sector, "type": "整理", "n_routes": 3,
            "close": 337.5, "change_pct": 10.0, "alerts": list(alerts)}


def _payload(n_new):
    cards = [_card(f"{1000 + k}", "銅箔基板" if k < 2 else "散熱", ["乖離大"] if k == 2 else []) for k in range(n_new)]
    groups = [{"sector": "銅箔基板", "count": 2, "cards": cards[:2]},
              {"sector": "散熱", "count": n_new - 2, "cards": cards[2:]}]
    return {"trade_date": "2026-10-22",
            "header": {"above_ma20_pct": 0.61, "fail_rate": 0.33, "limit_up": 18, "limit_down": 3},
            "new": groups, "active": [{}] * 4, "invalid": [{}] * 2}


def test_message_has_table_groups_and_escaping():
    msg = compose_recommend_message(_payload(3), taiex_above_ma20=True, site_url="https://x/recommend.html")
    assert msg.startswith("10/22 推薦\n")
    assert "失敗率 33%｜加權&gt;MA20｜漲停 18 跌停 3" in msg and "MA20上" not in msg   # 12/22 拿掉站上 MA20 比例
    assert "<pre>" in msg and "[銅箔基板 2檔]" in msg and "[散熱 1檔]" in msg
    assert "乖離大" in msg and "名&lt;稱&gt;" in msg
    assert "新 3 檔｜有效中 4 檔｜失效 2 檔" in msg and msg.rstrip().endswith("https://x/recommend.html")
    assert "點火" not in msg


def test_message_truncates_after_fifteen():
    msg = compose_recommend_message(_payload(20), taiex_above_ma20=None, site_url="u")
    assert "另 5 檔見頁面" in msg and "加權" not in msg


def test_none_change_pct_and_columns_align_by_display_width():
    from recommend.telegram_format import _width
    p = _payload(3)
    p["new"][1]["cards"][0]["change_pct"] = None
    msg = compose_recommend_message(p, taiex_above_ma20=None, site_url="u")
    table = msg.split("<pre>")[1].split("</pre>")[0]
    rows = [r for r in table.split("\n") if r[:1].isdigit() or r.startswith("股號")]
    starts = {r[:r.index("名&lt;") if "名&lt;" in r else r.index("名稱")] for r in rows}
    assert len({_width(s.replace("&lt;", "<")) for s in starts}) == 1    # 名稱欄起點的顯示寬度都一樣
    assert "—" in table


def test_solo_alert_is_shortened_and_keeps_alignment():
    from recommend.telegram_format import _width
    p = _payload(3)
    p["new"][1]["cards"][0]["alerts"] = ["族群獨漲"]
    table = compose_recommend_message(p, taiex_above_ma20=None, site_url="u").split("<pre>")[1].split("</pre>")[0]
    assert "獨漲" in table and "族群獨漲" not in table
    rows = [r for r in table.split("\n") if r[:1].isdigit() or r.startswith("股號")]
    starts = {r[:r.index("名&lt;") if "名&lt;" in r else r.index("名稱")] for r in rows}
    assert len({_width(s.replace("&lt;", "<")) for s in starts}) == 1


def test_label_for_preopen_update():
    msg = compose_recommend_message(_payload(3), taiex_above_ma20=None, site_url="u", label="資料更新")
    assert msg.startswith("10/22 推薦 資料更新")


def test_preopen_message_added_table_and_withdrawn_reasons():
    from recommend.telegram_format import compose_preopen_message
    p = _payload(3)
    w = [{"stock_id": "3537", "stock_name": "晶<相>光", "reason": "法人買超占股本排名前 12%（需前 10%）"}]
    msg = compose_preopen_message(p, ["1000"], w, "u")
    assert msg.startswith("10/22 推薦 資料更新") and "[銅箔基板 1檔]" in msg and "1001" not in msg.split("</pre>")[0]
    assert "撤回 1 檔" in msg and "晶&lt;相&gt;光：法人買超占股本排名前 12%（需前 10%）" in msg
    only = compose_preopen_message(p, [], w, "u")
    assert "<pre>" not in only and "撤回 1 檔" in only
    assert compose_preopen_message(p, [], [], "u") is None


def test_message_lists_top5_sectors_and_handles_no_new_signal():
    """2026-10-27 Cody：Telegram 推薦附近 21 天最強族群前 5；沒有新訊號也發（不放空表格）。"""
    p = _payload(3)
    p["leaders"] = {"sectors": [{"rank": i, "sector": f"族群{i}", "n": 7, "ret21": 10.0 - i, "status": "拉回中"}
                                for i in range(1, 8)]}
    msg = compose_recommend_message(p, taiex_above_ma20=None, site_url="u")
    assert "近 21 天最強族群：" in msg and "1. 族群1 +9.0% 拉回中" in msg and "5. 族群5" in msg and "6. 族群6" not in msg
    none = compose_recommend_message({**p, "new": []}, taiex_above_ma20=None, site_url="u")
    assert "<pre>" not in none and "今天沒有新訊號" in none and "近 21 天最強族群" in none
    upd = compose_recommend_message(p, taiex_above_ma20=None, site_url="u", label="資料更新", include_sectors=False)
    assert "近 21 天最強族群" not in upd


def test_heat_top5_replaces_21d_sectors_with_link():
    p = _payload(3)
    p["heat"] = {"top": [{"rank": i, "sector": f"族群{i}", "score": 99 - i, "ret21": 10.0, "inst_ratio": 0.36,
                          "status": "上攻中"} for i in range(1, 8)]}
    p["leaders"] = {"sectors": [{"rank": 1, "sector": "舊排行", "n": 7, "ret21": 1.0, "status": "整理中"}]}
    msg = compose_recommend_message(p, taiex_above_ma20=None, site_url="https://x/recommend.html")
    assert "族群熱度前 5：" in msg and "1. 族群1 熱度98 21日中位+10.0% 法人+0.36% 上攻中" in msg and "6. 族群6" not in msg
    assert "舊排行" not in msg and "熱度：https://x/index.html#heat" in msg
