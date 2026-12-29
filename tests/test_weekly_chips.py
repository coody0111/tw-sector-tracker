"""每週籌碼（2026-12-06 起併進集保資料日那份每日報告）：台指期解析、指數、融資維持率、本週籌碼段落、
舊版週報連結、Telegram 合併、集保資料日沒做出本週籌碼就重跑。"""
import re
from pathlib import Path

import pandas as pd

import export.weekly_chips_generator as wg
from export.report_generator import generate, render
from recommend.report import build_report
from recommend.telegram_format import compose_report_message, compose_weekly_message
from recommend.weekly_chips import highlights, index_row, load_futures_rows, maintenance, save_futures_snapshot
from scrapers.taifex import parse_snapshot


def _quote(month, session="一般", last="45301"):
    return {"Date": "20261030", "Contract": "TX", "ContractMonth(Week)": month, "Last": last, "SettlementPrice": "45300",
            "Change": "-1268", "Volume": "73987", "OpenInterest": "119040", "TradingSession": session}


def _inst(item, net):
    return {"Date": "20261030", "ContractCode": "臺股期貨", "Item": item, "OpenInterest(Net)": net}


INST = [_inst("外資及陸資", "-92241"), _inst("投信", "89211"), _inst("自營商", "1736")]


def test_parse_snapshot_takes_near_month_regular_session():
    q = [_quote("202612"), _quote("202611", "盤後", "1"), _quote("202611W1"), _quote("202611/202612"), _quote("202611")]
    s = parse_snapshot(q, INST)
    assert s["date"] == "2026-10-30" and s["contract"] == "202611" and s["close"] == 45301
    assert s["foreign_net"] == -92241 and s["trust_net"] == 89211 and s["dealer_net"] == 1736


def test_parse_snapshot_none_when_institutions_are_another_day():
    assert parse_snapshot([_quote("202611")], [{**x, "Date": "20261029"} for x in INST]) is None


def test_futures_csv_overwrites_same_day_and_finds_last_week(tmp_path):
    path = tmp_path / "f.csv"
    for d, net in (("2026-10-22", -80000), ("2026-10-30", -1), ("2026-10-30", -92241)):
        save_futures_snapshot({"date": d, "contract": "202611", "foreign_net": net}, path)
    now, prev = load_futures_rows("2026-10-30", path)
    assert now["foreign_net"] == -92241 and prev["date"] == "2026-10-22" and len(pd.read_csv(path)) == 2


def test_index_row_week_base_is_last_close_before_monday():
    rows = [{"date": f"2026-08-{d:02d}", "close": 100.0} for d in range(1, 30)] + \
           [{"date": f"2026-09-{d:02d}", "close": 100.0} for d in range(1, 29)] + \
           [{"date": "2026-10-22", "close": 200.0}, {"date": "2026-10-29", "close": 210.0}, {"date": "2026-10-30", "close": 189.0}]
    r = index_row("加權", rows, "2026-10-30")
    assert round(r["day_pct"], 2) == -10.0 and round(r["week_pct"], 2) == -5.5 and r["ma60_pct"] is not None
    assert index_row("加權", rows, "2026-10-31") is None


def test_maintenance_uses_exchange_financing_and_weights_by_value():
    df = pd.DataFrame([
        {"stock_id": "1", "stock_name": "甲", "close": 60.0, "avg": 100.0, "balance": 10, "exchange": "TWSE"},
        {"stock_id": "2", "stock_name": "乙", "close": 100.0, "avg": 100.0, "balance": 10, "exchange": "TPEx"},
        {"stock_id": "3", "stock_name": "丙", "close": 1.0, "avg": 100.0, "balance": 0, "exchange": "TWSE"},
    ])
    m = maintenance(df)
    assert m["n"] == 2 and round(m["twse"], 1) == 100.0 and round(m["tpex"], 1) == 200.0
    assert round(m["all"], 1) == round(1600 / 1100 * 100, 1) and [x["stock_id"] for x in m["danger"]] == ["1"]
    assert [x["stock_id"] for x in m["lowest"]] == ["1", "2"]        # 維持率由低到高


def _weekly(**kw):
    row = {"stock_id": "2330", "stock_name": "<b>台積電", "meta_sector": "晶圓代工", "lv12_15_pct": 80.0, "week_chg": 1.0, "streak": 2}
    ratio = {"stock_id": "3665", "stock_name": "貿聯", "balance": 100, "close": 1625.0, "avg": 2132.8, "ratio": 127.0}
    w = {"date": "2026-10-30", "indices": [{"name": "櫃買", "close": 370.26, "day_pct": -4.42, "week_pct": -2.99, "ma60_pct": None}],
         "futures": {"contract": "202611", "close": 45301, "change": -1268, "volume": 73987, "open_interest": 119040,
                     "foreign_net": -92241, "trust_net": 89211, "dealer_net": 1736},
         "futures_oi_change": None, "maintenance": {"all": 158.2, "twse": 151.4, "tpex": 181.5, "n": 932, "below_watch": 137,
                                                    "below_danger": 1, "danger": [ratio], "lowest": [ratio], "largest": [ratio]},
         "holders_up_n": 507, "holders_down_n": 422, "holders_up": [row], "holders_down": [],
         "sectors_up": [{"sector": "記憶體", "big_chg": 0.5}], "sectors_down": [], "margin_total": -100, "margin_up": [],
         "margin_down": [{"name": "友達", "chg": -100}], "points": ["融資本週減少 100 張"]}
    return {**w, **kw}


INDICES = [{"name": "加權", "close": 40963.46, "day_pct": -2.57, "week_pct": 4.21, "ma60_pct": -8.41},
           {"name": "櫃買", "close": 317.9, "day_pct": -2.16, "week_pct": 11.24, "ma60_pct": -13.5}]


def _payload(**kw):
    return {"latest_weekly": "2026-10-30", "trade_date": "2026-10-30", "new": [], "active": [], "invalid": [], "taiex_above_ma20": False, "taiex_close": 45211.83,
            "taiex_change": -1156.5, "taiex_change_pct": -2.49, "taiex_ma20_gap": -0.053,
            "header": {"above_ma20_pct": 0.138, "limit_up": 12, "limit_down": 18, "fail_rate": 0.82, "fail_n": 22},
            "heat": {"top": [], "sectors": [{"sector": "記憶體", "big_chg": 0.5}]}, "shareholder_date": "2026-10-30",
            "indices": INDICES, **kw}


def _report(weekly=None, **kw):
    return {**build_report(_payload(**kw), None), "weekly": weekly}


# ── 頁面 ─────────────────────────────────────────────────────────────


def test_friday_report_has_weekly_section_and_escapes():
    html = render(_report(_weekly()), ["2026-10-30"])
    sec = html[html.index('<section id="weekly"'):html.index('<section aria-labelledby="rp-w">')]
    assert "本週籌碼" in sec and "<b>台積電" not in html and "這是估計值" in sec and "−92,241" in sec
    assert "維持率最低 1 檔" in sec and "1 檔低於 130%" in sec and "族群大戶增減" in sec and "本週融資增減" in sec
    assert "最新週報" not in html
    assert "本週大戶持股比例增減" not in html          # 籌碼段落那行摘要跟本週籌碼重複，有段落就不放


def test_daily_market_has_index_table_without_duplicate_close():
    html = render(_report(), ["2026-10-30"])
    market = html[html.index('id="rp-m"'):html.index('id="rp-c"')]
    assert "櫃買" in market and "本週" in market and "距季線" in market and ">317.9<" in market and "+11.24%" in market
    assert "加權收盤" not in market                     # 收盤在表裡，格子不重複放
    no_idx = render(_report(indices=[]), ["2026-10-30"])
    assert "加權收盤" in no_idx[no_idx.index('id="rp-m"'):]   # 指數抓不到時保留原本的格子


def test_side_by_side_tables_are_not_sortable():
    """「增加｜減少」左右並排表一列是兩份名單各一名，不給排序；其他表照常可排序（2026-12-05 Cody 選 A）。"""
    html = render(_report(_weekly()), ["2026-10-30"])
    tables = re.findall(r"<table[^>]*>.*?</table>", html, re.S)
    paired = [t for t in tables if "增減</th><th" in t and t.count(">增減</th>") == 2]
    assert paired and all(t.startswith("<table data-nosort>") for t in paired)
    assert all(t.startswith("<table>") for t in tables if t not in paired)


def test_section_without_futures_or_margin_rows():
    w = _weekly(futures=None)
    w["maintenance"] = {**w["maintenance"], "lowest": []}
    html = wg.weekly_section(w)
    assert "台指期資料未到" in html and "沒有融資資料" in html


def test_weekday_report_links_latest_weekly():
    html = render(_report(trade_date="2026-11-03", shareholder_date="2026-10-30", latest_weekly="2026-10-30"), ["2026-11-03"])
    assert 'href="reports/2026-10-30.html#weekly"' in html and "最新週報：" in html and 'id="weekly"' not in html


def test_report_links_to_chips_and_sector_pages():
    chips = {"foreign": 1.0, "trust": 1.0, "margin_change": 1, "buy": [{"sector": "電信", "net": 1.0}], "sell": []}
    top = [{"rank": 1, "sector": "記憶體", "score": 90, "ret21": 0.1, "inst_ratio": 0.01, "status": "升溫", "leaders": []}]
    r = {**build_report(_payload(heat={"top": top, "sectors": []}), chips), "weekly": None}
    html = render(r, ["2026-10-30"])
    assert 'href="chips.html"' in html and 'href="index.html#heat"' in html


def test_generate_marks_legacy_weekly_day(tmp_path):
    (tmp_path / "weekly").mkdir()
    (tmp_path / "weekly" / "2026-10-30.html").write_text("old", encoding="utf-8")
    generate(_report(), str(tmp_path / "report.html"), str(tmp_path / "reports"))
    for p in (tmp_path / "report.html", tmp_path / "reports" / "2026-10-30.html"):
        html = p.read_text(encoding="utf-8")
        assert 'href="weekly/2026-10-30.html"' in html and "當週籌碼（舊版）" in html and "最新週報" not in html


def test_sync_links_patches_old_reports_once_and_redirects(tmp_path):
    """舊版週報那幾天的報告已經產好不會重產：每次發布補連結（冪等）；weekly.html 轉到最新週報。"""
    (tmp_path / "weekly").mkdir()
    (tmp_path / "reports").mkdir()
    for d in ("2026-11-27", "2026-12-04"):
        (tmp_path / "weekly" / f"{d}.html").write_text("old weekly", encoding="utf-8")
    old = render(_report(trade_date="2026-11-27"), ["2026-11-27"], base="../")
    assert 'id="weekly"' not in old
    (tmp_path / "reports" / "2026-11-27.html").write_text(old, encoding="utf-8")
    other = render(_report(trade_date="2026-11-26", shareholder_date="2026-11-20"), ["2026-11-26"], base="../")
    (tmp_path / "reports" / "2026-11-26.html").write_text(other, encoding="utf-8")
    changed = wg.sync_weekly_links(tmp_path)
    assert {p.name for p in changed} == {"2026-11-27.html", "weekly.html"}
    patched = (tmp_path / "reports" / "2026-11-27.html").read_text(encoding="utf-8")
    assert patched.count('href="weekly/2026-11-27.html"') == 1
    assert patched.index('id="weekly"') < patched.index('aria-labelledby="rp-w"')
    assert (tmp_path / "reports" / "2026-11-26.html").read_text(encoding="utf-8") == other
    assert "reports/2026-12-04.html#weekly" in (tmp_path / "weekly.html").read_text(encoding="utf-8")
    assert wg.sync_weekly_links(tmp_path) == []                       # 再跑一次不動
    assert [p.name for p in wg.sync_weekly_links(tmp_path, latest="2026-12-11")] == ["weekly.html"]
    assert "reports/2026-12-11.html#weekly" in (tmp_path / "weekly.html").read_text(encoding="utf-8")


# ── Telegram ─────────────────────────────────────────────────────────


def test_highlights_lines():
    assert highlights(_weekly()) == ["本週籌碼：融資維持率（估）158.2%，低於 130% 有 1 檔",
                                     "大戶增加 507 檔、減少 422 檔｜台指期外資淨空 92,241 口｜融資減少 100 張"]
    assert "台指期" not in highlights(_weekly(futures=None))[1]


def test_friday_report_message_carries_weekly_highlights():
    msg = compose_report_message(_report(_weekly()), "https://x/reports/2026-10-30.html")
    assert "本週籌碼：融資維持率（估）158.2%" in msg and "大戶增加 507 檔、減少 422 檔" in msg
    assert msg.rstrip().endswith("https://x/reports/2026-10-30.html")
    assert "本週籌碼" not in compose_report_message(_report(), "https://x/r")


def test_standalone_weekly_message_links_report_section():
    msg = compose_weekly_message(_weekly(), "https://x/reports/2026-10-30.html#weekly")
    assert msg.startswith("10/30 本週籌碼：融資維持率（估）158.2%") and msg.count("本週籌碼") == 1
    assert "大戶增加 507 檔" in msg and "#weekly" in msg


def test_latest_weekly_link_uses_built_weekly_not_shareholder_date(monkeypatch, tmp_path):
    """集保資料日不是交易日（2026-02-13）那週沒有那天的報告：連結用真的做出本週籌碼的報告日（Debugger 🟡）。"""
    from datetime import date
    m, wc = _env(monkeypatch, tmp_path)
    assert m._latest_weekly_date(date(2026, 2, 24)) is None
    wc.save_weekly(_weekly(date="2026-02-06"), wc.WEEKLY_PATH)
    assert m._latest_weekly_date(date(2026, 2, 24)) == "2026-02-06"
    assert m._latest_weekly_date(date(2026, 2, 5)) is None          # 比報告日新的週報不連
    html = render(_report(trade_date="2026-02-24", shareholder_date="2026-02-13", latest_weekly="2026-02-06"), ["2026-02-24"])
    assert 'reports/2026-02-06.html#weekly' in html and "2026-02-13" not in html


def test_scheduler_sends_one_message_and_marks_weekly(monkeypatch):
    import scripts.run_scheduled as sr
    sent, marks = [], []
    monkeypatch.setattr(sr, "send_telegram_message", lambda text, **k: sent.append(text) or True)
    monkeypatch.setattr(sr, "mark_notified", marks.append)
    monkeypatch.setattr(sr, "notified_date", lambda: marks[-1] if marks else None)
    rec = {"trade_date": "2026-10-30", "new": [], "active": [], "invalid": [], "report": _report(_weekly())}
    summary = {"first": True, "recommend": rec, "weekly_chips": _weekly()}
    sr.send_preopen_message(summary, "https://x/")
    sr.send_weekly_message(summary, "https://x/")
    assert len(sent) == 1 and "本週籌碼" in sent[0] and "https://x/reports/2026-10-30.html" in sent[0]
    assert marks == ["2026-10-30"]


def test_scheduler_falls_back_to_standalone_and_marks_only_on_success(monkeypatch):
    import scripts.run_scheduled as sr
    marks = []
    monkeypatch.setattr(sr, "mark_notified", marks.append)
    monkeypatch.setattr(sr, "notified_date", lambda: None)
    monkeypatch.setattr(sr, "send_telegram_message", lambda *a, **k: False)
    sr.send_weekly_message({"weekly_chips": _weekly()}, "https://x/")
    assert marks == []
    sent = []
    monkeypatch.setattr(sr, "send_telegram_message", lambda text, **k: sent.append(text) or True)
    sr.send_weekly_message({"weekly_chips": _weekly()}, "https://x/")
    assert marks == ["2026-10-30"] and "https://x/reports/2026-10-30.html#weekly" in sent[0]


def test_failed_report_send_leaves_weekly_for_fallback(monkeypatch):
    import scripts.run_scheduled as sr
    marks = []
    monkeypatch.setattr(sr, "mark_notified", marks.append)
    monkeypatch.setattr(sr, "send_telegram_message", lambda *a, **k: False)
    rec = {"trade_date": "2026-10-30", "new": [], "active": [], "invalid": [], "report": _report(_weekly())}
    sr.send_recommend_message({"recommend": rec}, "https://x/")
    assert marks == []


# ── 發布流程 ─────────────────────────────────────────────────────────


def test_weekly_done_rule(tmp_path):
    """集保資料日的報告沒有本週籌碼、或報告頁沒產出來就重跑；12/06 以前的舊 payload（沒有 weekly_date）不重跑。"""
    from datetime import date
    import main as m
    fri = date(2026, 12, 11)
    assert m._weekly_done({"shareholder_date": "2026-12-04", "weekly_date": None}, fri, tmp_path)      # 不是集保資料日
    assert m._weekly_done({"shareholder_date": "2026-12-11"}, fri, tmp_path)                          # 舊版 payload
    assert not m._weekly_done({"shareholder_date": "2026-12-11", "weekly_date": None}, fri, tmp_path)
    done = {"shareholder_date": "2026-12-11", "weekly_date": "2026-12-11"}
    assert not m._weekly_done(done, fri, tmp_path)               # 報告頁產生失敗（Telegram 補發會連到 404）
    (tmp_path / "2026-12-11.html").write_text("x", encoding="utf-8")
    assert m._weekly_done(done, fri, tmp_path)


def test_publish_reruns_for_missing_weekly_until_deadline(monkeypatch, tmp_path):
    """集保資料日的報告沒有本週籌碼（融資晚到）→ 下次排程重跑；過了發布期限就不再重跑（不然每輪都整個重跑）。"""
    from datetime import date
    import main as m
    import recommend.daily as rd
    import recommend.publish as pub
    prev = {"trade_date": "2026-12-11", "shareholder_date": "2026-12-11", "inputs_complete": True, "weekly_date": None, "new": []}
    path = tmp_path / "p.json"
    path.write_text(__import__("json").dumps(prev), encoding="utf-8")
    runs = []
    monkeypatch.setattr(m, "RECOMMEND_PAYLOAD_PATH", path)
    for name in ("_update_chips_db", "_backfill_shareholder", "_refresh_twse_events", "_save_futures_snapshot"):
        monkeypatch.setattr(m, name, lambda *a, **k: None)
    monkeypatch.setattr(m, "_ensure_official_close", lambda day: True)
    monkeypatch.setattr(m, "_sync_weekly", lambda push, failures=None: None)
    monkeypatch.setattr(m, "_publish_stock_chips", lambda push, failures=None: False)
    monkeypatch.setattr(m, "_run_and_publish", lambda day, prev, push, missing=None, hist=None: runs.append(day) or {"updated": True})
    monkeypatch.setattr(m, "_taiex_history", lambda d: [{"date": d.isoformat(), "close": 100.0}])
    monkeypatch.setattr(pub, "latest_price_date", lambda: date(2026, 12, 11))
    monkeypatch.setattr(pub, "missing_inputs", lambda d, f: [])
    monkeypatch.setattr(pub, "shareholder_asof", lambda d: "2026-12-11")
    monkeypatch.setattr(pub, "past_deadline", lambda now, d, f: False)
    m.publish_recommend(push=False)
    assert runs == [date(2026, 12, 11)]
    monkeypatch.setattr(pub, "past_deadline", lambda now, d, f: True)
    assert m.publish_recommend(push=False)["updated"] is False and len(runs) == 1


def test_build_weekly_waits_for_indices_until_final(monkeypatch, tmp_path):
    from datetime import date
    m, wc = _env(monkeypatch, tmp_path)
    assert m._build_weekly(date(2026, 10, 30), _payload(indices=[])) is None
    assert m._build_weekly(date(2026, 10, 30), _payload(indices=[]), final=True)["date"] == "2026-10-30"


def _env(monkeypatch, tmp_path, ready=True):
    import main as m
    import recommend.weekly_chips as wc
    tmp_path.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(wc, "FUTURES_PATH", tmp_path / "f.csv")
    monkeypatch.setattr(wc, "WEEKLY_PATH", tmp_path / "w.json")
    monkeypatch.setattr(wc, "NOTIFIED_PATH", tmp_path / "n.txt")
    monkeypatch.setattr(wc, "inputs_ready", lambda d: ready)
    monkeypatch.setattr(wc, "build_weekly", lambda *a: _weekly())
    return m, wc


def test_build_weekly_saves_and_waits_for_inputs(monkeypatch, tmp_path):
    from datetime import date
    m, wc = _env(monkeypatch, tmp_path)
    assert m._build_weekly(date(2026, 10, 30), _payload())["date"] == "2026-10-30"
    assert wc.latest_weekly(wc.WEEKLY_PATH)["date"] == "2026-10-30"
    m, wc = _env(monkeypatch, tmp_path / "x", ready=False)
    assert m._build_weekly(date(2026, 10, 30), _payload()) is None
    monkeypatch.setattr(wc, "inputs_ready", lambda d: 1 / 0)
    assert m._build_weekly(date(2026, 10, 30), _payload()) is None          # 失敗不擋推薦發布


def test_sync_weekly_returns_unnotified_and_pushes_changes(monkeypatch, tmp_path):
    m, wc = _env(monkeypatch, tmp_path)
    pushed = []
    monkeypatch.setattr(m, "_push_html", lambda d, failures=None: pushed.append(d) or True)
    monkeypatch.setattr("export.weekly_chips_generator.sync_weekly_links", lambda docs, latest: [Path("docs/weekly.html")])
    assert m._sync_weekly(True) is None and len(pushed) == 1               # 還沒有任何本週籌碼
    wc.save_weekly(_weekly(), wc.WEEKLY_PATH)
    assert m._sync_weekly(True)["date"] == "2026-10-30"
    wc.mark_notified("2026-10-30", wc.NOTIFIED_PATH)
    monkeypatch.setattr("export.weekly_chips_generator.sync_weekly_links", lambda docs, latest: [])
    assert m._sync_weekly(True) is None and len(pushed) == 2


def test_weekly_page_removed_from_nav_and_still_pushed():
    import inspect
    import main as m
    from export.ui_theme import NAV_PAGES
    assert "weekly.html" not in dict(NAV_PAGES)
    assert '"docs/weekly"' in inspect.getsource(m._push_html)        # 轉址頁與舊週報照樣推


def _crash_fixture(n=220, close=96.):
    days = pd.bdate_range(end="2026-07-17", periods=20)
    weeks = pd.date_range(end=days[-1], periods=5, freq="7D")
    prices, holders = [], []
    for i in range(n):
        sid = str(i+1000)
        for day in days:
            prices.append((sid, day, close if day==days[-1] else 100., 400., 1.))
        for day in weeks:
            holders.append((sid, day, "大戶<甲>", 10 + (i/100 if day==weeks[-1] else 0), 100000))
    return (pd.DataFrame(prices, columns="stock_id date close volume adj".split()),
            pd.DataFrame(holders, columns="stock_id date stock_name lv12_15_pct total_shares".split()))


def test_crash_boundary_liquidity_share_change_and_sortable_sections():
    from recommend.weekly_chips import crash_week_holders
    px, sh = _crash_fixture()
    day = px.date.max()
    px.loc[px.stock_id=="1219","volume"] = 299
    sh.loc[(sh.stock_id=="1218") & (sh.date==day), "total_shares"] = 100301
    sh.loc[(sh.stock_id=="1217") & (sh.date==day), "total_shares"] = 100300
    px.loc[px.stock_id=="1216","volume"] = 300
    px.loc[(px.stock_id=="1216") & (px.date==day),"close"] = 100
    result = crash_week_holders(px, sh, day)
    ids = [r["stock_id"] for r in result["rows"]]
    assert ids == [str(i) for i in range(1217,1195,-1)]
    assert result["rows"][1]["turn20"] == 30000000
    assert round(result["rows"][0]["cum4"],2) == 2.17
    html = wg.weekly_section(_weekly(crash_week=result))
    assert "方向一致、沒證實（崩跌週 9 週樣本）" in html and "大戶&lt;甲&gt;" in html
    a, b = html.split('<details class="crash-rest">')
    assert "1217" in a and "1198" in a and "1197" not in a and "1197" in b and "1196" in b
    assert '<table>' in b and 'data-nosort' not in b
    assert "崩跌週" not in wg.weekly_section(_weekly(crash_week=None))


def test_crash_uses_adjusted_return_asof_and_ignores_noncrash():
    from recommend.weekly_chips import crash_week_holders
    px, sh = _crash_fixture(10, 96.01)
    day = px.date.max()
    assert crash_week_holders(px, sh, day) is None
    px.loc[px.date==day, "close"] = 50
    px.loc[px.date!=day, "adj"] = .5
    assert crash_week_holders(px, sh, day) is None
    px.loc[px.date==day, "close"] = 47
    result = crash_week_holders(px, sh, day)
    assert len(result["rows"]) == 1 and "1009" == result["rows"][0]["stock_id"]
    assert crash_week_holders(px, sh, day + pd.Timedelta(days=1)) is None
    assert crash_week_holders(px.iloc[0:0], sh, day) is None


def test_weekly_db_path_is_asof_and_requires_event_table(tmp_path):
    import duckdb
    from recommend.weekly_chips import _crash_data
    px, sh = _crash_fixture(12, 95.)
    day = px.date.max()
    names = sh[["stock_id", "stock_name"]].drop_duplicates()
    ev = tmp_path / "events.csv"
    with duckdb.connect(":memory:") as con:
        con.execute("CREATE TABLE daily_prices AS SELECT * FROM px")
        con.execute("CREATE TABLE shareholder AS SELECT * FROM sh")
        assert _crash_data(con, names, day, ev) is None
        ev.write_text("stock_id,date,pre_close,ref\n1001,2027-01-05,100,50\n")
        result = _crash_data(con, names, day, ev)
        assert result["pool"] == 12 and len(result["rows"]) == 2
        ev.write_text("stock_id,date,pre_close,ref\n" + "".join(
            f"{sid},{day.date()},100,95\n" for sid in names.stock_id), encoding="utf-8")
        assert _crash_data(con, names, day, ev) is None


def test_capital_boundary_changes_crash_median_symmetrically():
    from recommend.weekly_chips import crash_week_holders
    px, sh = _crash_fixture(3, 95.)
    day = px.date.max()
    px.loc[(px.stock_id=="1000") & (px.date==day), "close"] = 100
    for shares in (99700, 100300, 99699, 100301):
        sh.loc[(sh.stock_id=="1002") & (sh.date==day), "total_shares"] = shares
        result = crash_week_holders(px, sh, day)
        if abs(shares-100000) == 300:
            assert result and result["pool"] == 3 and result["rows"][0]["stock_id"] == "1002"
        else:
            assert result is None
