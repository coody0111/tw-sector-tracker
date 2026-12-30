"""每日報告：多空判定、今日重點、暫定發布期限、頁面與 Telegram。"""
import inspect
import re
from datetime import date, datetime

from export.recommend_generator import render as render_recommend
from export.report_generator import generate, render
from recommend.publish import past_deadline
from recommend.market import ma60_note
from recommend.report import build_report, chips_summary, market_tone
from recommend.telegram_format import compose_recommend_message, compose_report_message

CHIPS = {"foreign": -1080.0, "trust": 232.0, "margin_change": -115364,
         "buy": [{"sector": "電信", "net": 19.3}], "sell": [{"sector": "晶圓代工", "net": -213.3}, {"sector": "AI晶片", "net": -105.9}]}


def _card(day_n=1):
    return {"stock_id": "2330", "stock_name": "台積電", "meta_sector": "晶圓代工", "type": "整理", "close": 100.0,
            "signal_date": "2026-10-28", "since_signal_pct": 5.0, "alerts": ["乖離大"], "day_n": day_n}


def _payload(**kw):
    return {"trade_date": "2026-10-30", "new": [], "active": [], "invalid": [], "taiex_above_ma20": False, "taiex_close": 45211.83,
            "taiex_change": -1156.5, "taiex_change_pct": -2.49, "taiex_ma20_gap": -0.053,
            "header": {"above_ma20_pct": 0.138, "limit_up": 12, "limit_down": 18, "fail_rate": 0.82, "fail_n": 22},
            "heat": {"top": [], "sectors": []}, **kw}


def test_market_tone_rule():
    """2026-12-22：只看加權對 20 日線，不再參考股票池站上 20 日線比例。"""
    assert market_tone(True) == "偏多" and market_tone(False) == "偏空" and market_tone(None) is None
    # 季線下一律「偏空（季線下）」，跟暫停新倉一致（12/21 實際：20 日線上、季線下曾寫偏多）
    assert market_tone(True, False) == "偏空（季線下）" and market_tone(None, False) == "偏空（季線下）"
    assert market_tone(True, True) == "偏多"


def test_title_says_bearish_below_ma60_and_page_does_not_repeat_it():
    from export.report_generator import _head
    r = build_report(_payload(taiex_above_ma20=True, taiex_above_ma60=False, taiex_ma60_gap=-0.084), CHIPS)
    assert r["title"].startswith("大盤偏空（季線下）") and r["points"][0].startswith("加權在季線下")
    assert "新倉位要保守" not in " ".join(r["watch"])
    assert _head(r).count("大盤偏空") == 1 and 'class="tone' not in _head(r)      # 標題已經寫了，不再放一樣的標籤（2026-12-31 Cody）
    assert 'class="tone provisional">暫定：缺融資' in _head({**r, "missing": ["融資"]})
    from recommend.telegram_format import compose_report_message
    assert "（大盤偏空・季線下）" in compose_report_message(r, "https://x/report.html").splitlines()[0]


def test_points_use_same_numbers_as_tables():
    r = build_report(_payload(), CHIPS)
    assert r["title"] == "大盤偏空，今天沒有新訊號"
    assert r["points"][0] == "加權 45,211.83，跌 2.49%，低於 20 日線 5.3%。"
    assert "站上 20 日線" not in " ".join(r["points"])
    assert r["points"][1] == "外資賣超 1,080 億，投信買超 232 億。賣壓集中在晶圓代工、AI晶片。"
    assert r["points"][2] == "新訊號 0 檔，有效中 0 檔。近期突破失敗率 82%（22 筆）。"


def test_below_ma60_note_is_first_point_and_reaches_telegram():
    r = build_report(_payload(taiex_above_ma60=False, taiex_ma60_gap=-0.0286), CHIPS)
    assert r["points"][0] == "加權在季線下（低 2.9%），暫停新倉。"
    assert "加權在季線下（低 2.9%），暫停新倉。" in compose_report_message(r, "u")


def test_no_ma60_note_when_above_or_unknown():
    assert ma60_note(_payload(taiex_above_ma60=True, taiex_ma60_gap=0.01)) is None
    assert ma60_note(_payload(taiex_above_ma60=None)) is None
    assert ma60_note(_payload()) is None                                       # 舊 payload 沒這個欄位


def test_ma60_note_on_recommend_page_and_fallback_message_keeps_signals():
    card = {**_card(), "routes": "法人", "n_routes": 1, "signal_close": 95.0, "change_pct": 9.9, "strategy": "突破策略",
            "bias10": 5.0, "vr": 2.0, "rng20": 10.0, "ret20_prev": 3.0, "top21": False, "status": "有效"}
    p = _payload(taiex_above_ma60=False, taiex_ma60_gap=-0.0286, new=[{"sector": "晶圓代工", "count": 1, "cards": [card]}])
    assert "暫停新倉" in render_recommend(p) and "台積電" in render_recommend(p)
    msg = compose_recommend_message(p, False, "u")
    assert "暫停新倉" in msg and "台積電" in msg
    assert "暫停新倉" not in render_recommend(_payload(taiex_above_ma60=True, new=p["new"]))


def test_missing_chips_still_builds_report():
    r = build_report(_payload(), None)
    assert len(r["points"]) == 2
    assert "籌碼資料未到" in render(r, ["2026-10-30"])


def test_provisional_is_labelled():
    r = build_report(_payload(missing=["上市外資持股"]), CHIPS)
    assert "暫定：缺上市外資持股" in render(r, ["2026-10-30"])
    assert "暫定：缺上市外資持股，資料到齊後更新" in compose_report_message(r, "https://x/report.html")
    assert any("暫定" in x for x in r["watch"])


def test_last_valid_day_goes_to_watch():
    r = build_report(_payload(active=[_card(day_n=3)]), CHIPS)
    assert "台積電 已是第 3 天，下個交易日起不再列入有效名單。" in r["watch"]


def test_new_signal_on_same_stock_drops_expiry_note():
    r = build_report(_payload(active=[_card(day_n=3)], new=[{"cards": [_card()]}]), CHIPS)
    assert not any("已是第" in x for x in r["watch"])


def test_partial_institutional_never_shown_as_total():
    assert chips_summary("2026-10-30", ["上市三大法人", "集保"], db_path="不會被讀到.db") is None


def test_deadline_is_night_before_next_trading_day():
    is_td = lambda d: date.fromisoformat(d).weekday() < 5
    tue, fri = date(2026, 10, 27), date(2026, 10, 30)
    assert not past_deadline(datetime(2026, 10, 27, 23, 30), tue, is_td)
    assert past_deadline(datetime(2026, 10, 27, 23, 45), tue, is_td)
    assert not past_deadline(datetime(2026, 10, 31, 23, 45), fri, is_td)      # 週五的期限是週日晚上
    assert past_deadline(datetime(2026, 11, 1, 23, 45), fri, is_td)


def test_escapes_and_archive(tmp_path):
    r = build_report(_payload(new=[{"cards": [{**_card(), "stock_name": "<b>x"}]}]), CHIPS)
    latest, folder = tmp_path / "report.html", tmp_path / "reports"
    generate(r, str(latest), str(folder))
    assert "<b>x" not in latest.read_text(encoding="utf-8")
    assert '<base href="../">' in (folder / "2026-10-30.html").read_text(encoding="utf-8")
    assert '<base href' not in latest.read_text(encoding="utf-8")
    assert (folder / "index.json").read_text(encoding="utf-8") == '["2026-10-30"]'


def test_publish_wiring():
    import main
    source = inspect.getsource(main.publish_recommend)
    assert "past_deadline(datetime.now(), day, is_trading_day)" in source
    assert 'prev.get("missing") == waiting' in source
    assert '"docs/reports"' in inspect.getsource(main._push_html)


def test_empty_side_says_so_and_minus_signs_match():
    """全部族群都賣超時左邊不可整塊空白；負號全頁用同一種（2026-12-31）。"""
    html = render({**build_report(_payload(), {**CHIPS, "buy": []}), "weekly": None}, ["2026-10-30"])
    main = html[html.index("<main"):html.index("</main>")]
    assert "沒有買超的族群。" in main and "沒有賣超的族群。" not in main
    text = re.sub(r"<[^>]+>", " ", main)
    assert "−1,080 億" in text and "−213.3" in text and not re.search(r"(?<![\d-])-\d", text)
