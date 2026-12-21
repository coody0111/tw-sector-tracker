"""08:00 開盤前訊息（2026-12-06 Cody）：期交所夜盤、Yahoo 美股、ADR 折溢價、排程 morning 模式。"""
import sys
from datetime import date, datetime
from pathlib import Path

import duckdb
import pytest
import requests

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import scripts.run_scheduled as sr  # noqa: E402
from notifications.morning_brief import build_morning_brief, compose_morning_message, tw_close  # noqa: E402
from scrapers import us_market  # noqa: E402
from scrapers.taifex import parse_night_report  # noqa: E402

FIX = ROOT / "tests" / "fixtures"


def test_parse_night_report_real_page():
    """真實頁面（查 12/07 拿到 12/04 15:00～12/05 05:00 夜盤）：近月 202612，漲跌是對日盤結算價 40682。"""
    n = parse_night_report((FIX / "taifex_night_20261207.html").read_text(encoding="utf-8"))
    assert n == {"session_date": "2026-12-04", "contract": "202612", "open": 40734, "high": 41176, "low": 40368,
                 "close": 40698, "change": 16, "change_pct": 0.04, "volume": 49789, "prev_settle": 40682}


def test_parse_night_report_negative_change():
    html = ("2026/12/03&nbsp;&nbsp;15:00~次日05:00 盤後交易時段行情表<table><tr><td>TX</td><td>202612</td>"
            "<td>42380</td><td>42587</td><td>40608</td><td>40690</td><td><span>▼-1,332</span></td>"
            "<td>▼-3.17%</td><td>54399</td></tr></table>")
    n = parse_night_report(html)
    assert n["change"] == -1332 and n["change_pct"] == -3.17 and n["prev_settle"] == 42022


def test_parse_night_report_no_data():
    assert parse_night_report((FIX / "taifex_night_empty.html").read_text(encoding="utf-8")) is None


def _chart(closes, ts=(1796221800, 1796308200, 1796394600), offset=-18000):
    return {"chart": {"result": [{"meta": {"gmtoffset": offset}, "timestamp": list(ts),
                                  "indicators": {"quote": [{"close": list(closes)}]}}]}}


def test_parse_chart_uses_last_two_closes_in_exchange_date():
    q = us_market.parse_chart(_chart([9626.8, 10002.29, 9362.48]))
    assert q["date"] == "2026-12-04"  # 1796394600 = 美東 12/04 09:30
    assert q["close"] == 9362.48 and q["prev_close"] == 10002.29
    assert q["change_pct"] == pytest.approx(-6.396, abs=0.001)
    assert q["price"] == 9362.48  # 沒有 regularMarketPrice 就用收盤


def test_parse_chart_price_prefers_latest_quote():
    payload = _chart([32.90, 32.96, 32.918], offset=0)
    payload["chart"]["result"][0]["meta"]["regularMarketPrice"] = 33.039
    q = us_market.parse_chart(payload)
    assert q["close"] == 32.918 and q["price"] == 33.039


def test_parse_chart_skips_null_bars_and_needs_two():
    assert us_market.parse_chart(_chart([100.0, 110.0, None]))["close"] == 110.0
    assert us_market.parse_chart(_chart([None, None, 5.0])) is None
    assert us_market.parse_chart({"chart": {"result": None}}) is None


def test_fetch_quote_refuses_taiwan_symbols():
    """台股要走 TWSE／TPEx 官方：Yahoo 只准美股／ADR／匯率。"""
    for sym in ("2330.TW", "6488.TWO", "AAPL"):
        with pytest.raises(ValueError):
            us_market.fetch_quote(sym)
    with pytest.raises(ValueError):
        us_market.fetch_quotes(("^SOX", "2330.TW"))


def test_fetch_quotes_one_failure_does_not_stop_others(monkeypatch):
    def fake(sym):
        if sym == "^SOX":
            raise requests.ConnectionError("down")
        return {"date": "2026-12-04", "close": 1.0, "prev_close": 1.0, "change_pct": 0.0}
    monkeypatch.setattr(us_market, "fetch_quote", fake)
    got = us_market.fetch_quotes(("^SOX", "TSM"))
    assert got["^SOX"] is None and got["TSM"]["close"] == 1.0


US = {
    "^SOX": {"date": "2026-12-04", "close": 9362.48, "change_pct": -6.40},
    "^IXIC": {"date": "2026-12-04", "close": 24186.78, "change_pct": -2.37},
    "^GSPC": {"date": "2026-12-04", "close": 7297.07, "change_pct": -1.47},
    "TSM": {"date": "2026-12-04", "close": 358.41, "change_pct": -4.69},
    "TWD=X": {"date": "2026-12-05", "close": 32.918, "change_pct": 0.1, "price": 33.039},
}
NIGHT = {"session_date": "2026-12-04", "contract": "202612", "open": 40734, "high": 41176, "low": 40368,
         "close": 40698, "change": 16, "change_pct": 0.04, "volume": 49789, "prev_settle": 40682}
TW = {"date": "2026-12-04", "close": 2260.0}


def _brief(night=NIGHT, us=US, tw=TW):
    return build_morning_brief(date(2026, 12, 7), lambda d: night, lambda: us, lambda: tw)


def test_compose_full_message():
    msg = compose_morning_message(_brief())
    assert msg.startswith("台股開盤前｜12/7（一）")
    assert "台指期夜盤（12/4 15:00～隔天 05:00，近月 202612）" in msg
    assert "收盤 40,698，比日盤結算 +16 點，+0.04%" in msg
    assert "最高 41,176／最低 40,368，成交量 49,789 口" in msg
    assert "美股（美東 12/4 收盤）" in msg
    assert "費半 9,362.48（-6.40%）" in msg and "那斯達克 24,186.78（-2.37%）" in msg
    assert "S&P 500 7,297.07（-1.47%）" in msg and "台積電 ADR 358.41 美元（-4.69%）" in msg
    # 358.41 × 33.039 ÷ 5 = 2368.3；對 2260 溢價 4.8%
    assert "ADR 換算每股 2,368 元，比台股 2330 收盤 2,260 元（12/4）溢價 4.8%（匯率 33.04）" in msg


def test_compose_without_night_session_sends_us_only():
    msg = compose_morning_message(_brief(night=None))
    assert "夜盤" not in msg and "費半" in msg


def test_compose_when_sources_fail():
    def boom(*a):
        raise requests.Timeout("slow")
    b = build_morning_brief(date(2026, 12, 7), boom, boom, lambda: None)
    msg = compose_morning_message(b)
    assert "台指期夜盤：期交所資料未取得" in msg and "美股資料未取得" in msg


def test_compose_partial_us_and_missing_tw_close():
    us = {**US, "^IXIC": None, "^GSPC": {**US["^GSPC"], "date": "2026-12-03"}}
    msg = compose_morning_message(_brief(us=us, tw=None))
    assert "那斯達克：未取得" in msg
    assert "S&P 500 7,297.07（-1.47%）（12/3）" in msg  # 日期跟其他不同要標出來
    assert "ADR 折溢價：台股 2330 收盤未取得" in msg


def test_compose_discount_word():
    msg = compose_morning_message(_brief(tw={"date": "2026-12-04", "close": 2500.0}))
    assert "折價 5.3%" in msg


def test_tw_close_reads_latest_and_retries_when_locked(tmp_path):
    db = tmp_path / "s.db"
    con = duckdb.connect(str(db))
    con.execute("CREATE TABLE daily_prices (stock_id VARCHAR, date DATE, close DOUBLE)")
    con.execute("INSERT INTO daily_prices VALUES ('2330','2026-12-03',2315),('2330','2026-12-04',2260),"
                "('2317','2026-12-05',1)")
    con.close()
    assert tw_close(db_path=str(db)) == {"date": "2026-12-04", "close": 2260.0}
    waits = []
    assert tw_close(db_path=str(tmp_path / "nope" / "x.db"), retries=2, sleep=waits.append) is None
    assert waits == [20]


@pytest.fixture
def morning_env(monkeypatch, tmp_path):
    sent = []
    monkeypatch.setattr(sr, "send_telegram_message", lambda text, **kw: sent.append(text) or True)
    monkeypatch.setattr("scrapers.taifex.fetch_night_session", lambda d: NIGHT)
    monkeypatch.setattr("scrapers.us_market.fetch_quotes", lambda: US)
    monkeypatch.setattr("notifications.morning_brief.tw_close", lambda **kw: TW)
    return sent, tmp_path / "morning_sent"


def test_run_morning_sends_once_per_day(morning_env):
    sent, flag = morning_env
    assert sr.run_morning(datetime(2026, 12, 7, 8, 0), flag) == 0
    assert sr.run_morning(datetime(2026, 12, 7, 8, 5), flag) == 0
    assert len(sent) == 1 and "台股開盤前" in sent[0]
    assert flag.read_text(encoding="utf-8") == "2026-12-07"


def test_run_morning_skips_holiday_and_after_open(morning_env):
    sent, flag = morning_env
    sr.run_morning(datetime(2026, 12, 6, 8, 0), flag)   # 週日
    sr.run_morning(datetime(2026, 12, 7, 9, 30), flag)  # 補跑時已開盤
    assert sent == [] and not flag.exists()


def test_run_morning_retries_next_time_when_send_fails(monkeypatch, morning_env):
    _, flag = morning_env
    monkeypatch.setattr(sr, "send_telegram_message", lambda text, **kw: False)
    assert sr.run_morning(datetime(2026, 12, 7, 8, 0), flag) == 1
    assert not flag.exists()


def test_main_morning_does_not_run_main_py(monkeypatch, morning_env):
    sent, flag = morning_env
    monkeypatch.setattr(sr, "_MORNING_SENT_PATH", flag)
    monkeypatch.setattr(sr, "run_main_py", lambda *a, **k: pytest.fail("morning 不該跑 main.py"))
    fake_dt = type("D", (datetime,), {"now": classmethod(lambda c: datetime(2026, 12, 7, 8, 0))})
    monkeypatch.setattr(sr, "datetime", fake_dt)
    monkeypatch.setattr(sys, "argv", ["run_scheduled.py", "morning"])
    assert sr.main() == 0 and len(sent) == 1


def test_due_lines_window_and_completion():
    from notifications.research_due import due_lines
    rows = [dict(topic="測試", due="2027-01-04", action="核對", report="file", done=""),
            dict(topic="略過", due="2027-01-04", action="完成", done="yes")]
    assert not due_lines(date(2026, 12, 31), rows)
    for d in (1, 2, 3, 4, 5, 8):
        lines = due_lines(date(2027, 1, d), rows)
        assert len(lines) == 1 and lines[0].startswith("📌 研究到期：測試")
        assert "2027-01-04" in lines[0] and "核對" in lines[0]
        if d > 4:
            assert f"已過期 {d-4} 天" in lines[0]
        else:
            assert "已過期" not in lines[0]


def test_due_file_missing_or_bad_date(tmp_path, caplog):
    from notifications.research_due import reminders
    path = tmp_path / "due.csv"
    assert reminders(date(2027,1,1), path) == []
    assert "due.csv" in caplog.text
    path.write_text("topic,due,action,report,done\n壞,?,查,,\n好,2027-01-04,核對,,\n", encoding="utf8")
    lines = reminders(date(2027,1,1), path)
    assert len(lines) == 1 and "核對" in lines[0]


def test_due_morning_integration(morning_env, monkeypatch):
    import csv
    from notifications import research_due
    from notifications.research_due import reminders
    sent, flag = morning_env
    # 真正處理完填入 done 也不該破壞測試，驗收用空白進度副本。
    with research_due.DUE_PATH.open(encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    path = flag.with_name("due.csv")
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=["topic", "due", "action", "report", "done"])
        writer.writeheader()
        writer.writerows({**r, "done":""} for r in rows)
    monkeypatch.setattr(research_due, "DUE_PATH", path)
    lines = reminders(date(2027,1,1))
    text = "\n".join(lines)
    for item in ["P1","P2","P3","P5","6108","6141","籌碼","基本面"]:
        assert item in text
    # 1/1 驗三天前提醒。已過期項目的天數會逐日變動，晨報全文須用發送當日比對。
    morning = datetime(2027, 1, 4, 8, 0)
    monkeypatch.setattr(sr, "is_trading_day", lambda d: d == morning.date())
    expected = "\n\n".join(reminders(morning.date()))  # 每筆提醒各一段
    sr.run_morning(morning, flag)
    assert expected and len(sent) == 1 and sent[0].endswith(expected)
    late = "\n".join(reminders(date(2027,1,22)))
    assert "202702W1" in late and "202702F1" in late and "收盤後" in late
    assert "大戶" in "\n".join(reminders(date(2027,12,1)))
