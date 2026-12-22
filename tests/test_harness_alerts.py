"""Harness（2026-12-09，Lauren Tan「能強制的就不要用講的」）：
1. 盤中排程漏跑（12/08 電腦睡著、整天沒跑，是查回測時才發現）→ 收盤那輪數盤中跑了幾輪，太少就發 Telegram。
2. 實盤明顯差於回測（10/20～12/04 56 筆 −1.43R、50 筆停損，Cody 叫檢討才發現）→ 最近 20 筆平均 R < 0 就在頁面和 Telegram 警告。
3. 測試連到外部網路（12/08 一支測試真的去抓 TWSE）→ conftest 擋所有非本機連線。"""
import json
import socket
from datetime import date

import duckdb
import pytest

import scripts.run_scheduled as sr


# ── 1. 盤中排程跑了幾輪 ───────────────────────────────────────────────
def test_record_intraday_run_counts_per_day(tmp_path):
    p = tmp_path / "runs.json"
    sr.record_intraday_run(date(2026, 12, 8), p)
    sr.record_intraday_run(date(2026, 12, 8), p)
    assert json.loads(p.read_text(encoding="utf-8")) == {"date": "2026-12-08", "count": 2, "low": 0}
    sr.record_intraday_run(date(2026, 12, 9), p)                       # 換日重算
    assert json.loads(p.read_text(encoding="utf-8")) == {"date": "2026-12-09", "count": 1, "low": 0}


def test_intraday_alert_when_too_few_runs(tmp_path):
    p = tmp_path / "runs.json"
    p.write_text(json.dumps({"date": "2026-12-08", "count": 3}), encoding="utf-8")
    msg = sr.intraday_shortfall_message(date(2026, 12, 8), p)
    assert "3 輪" in msg and "睡" in msg
    p.write_text(json.dumps({"date": "2026-12-08", "count": sr.MIN_INTRADAY_RUNS}), encoding="utf-8")
    assert sr.intraday_shortfall_message(date(2026, 12, 8), p) is None


def test_intraday_alert_when_no_record_today(tmp_path):
    p = tmp_path / "runs.json"
    assert "0 輪" in sr.intraday_shortfall_message(date(2026, 12, 8), p)           # 沒檔案＝一輪都沒跑
    p.write_text(json.dumps({"date": "2026-12-05", "count": 37}), encoding="utf-8")
    assert "0 輪" in sr.intraday_shortfall_message(date(2026, 12, 8), p)           # 舊日期不算今天


def test_scheduler_wires_intraday_count_and_close_check():
    import inspect
    src = inspect.getsource(sr.main)
    assert "record_intraday_run(" in src and "intraday_shortfall_message(" in src


# ── 2. 實盤 vs 回測 ──────────────────────────────────────────────────
def _scorecard_db(tmp_path, rs):
    from recommend.scorecard import ensure_table
    con = duckdb.connect(str(tmp_path / "s.db"))
    ensure_table(con)
    for i, r in enumerate(rs):
        con.execute("INSERT INTO recommendations (strategy, stock_id, signal_date, type, exit_date, exit_reason, ret, r_multiple) "
                    "VALUES ('突破策略', ?, DATE '2026-10-01' + ?, '整理', DATE '2026-11-01' + ?, '停損', ?, ?)",
                    [f"{i:04d}", i, i, r * 0.06, r])
    return con


def test_summary_has_recent_mean_r_of_latest_exits(tmp_path):
    from recommend.scorecard import RECENT_N, summary
    con = _scorecard_db(tmp_path, [3.0] * 10 + [-1.5] * RECENT_N)          # 最近 20 筆都是 −1.5R
    s = summary(con, "突破策略")
    assert s["recent"] == {"n": RECENT_N, "mean_r": -1.5}


def test_drift_note_only_when_recent_mean_below_zero():
    from recommend.scorecard import drift_note
    assert drift_note({"recent": {"n": 20, "mean_r": -1.43}}, 1.17) == "實盤最近 20 筆平均 −1.43R，明顯差於回測 +1.17R，策略可能失效，請檢查。"
    assert drift_note({"recent": {"n": 20, "mean_r": 0.2}}, 1.17) is None
    assert drift_note({"recent": {"n": 12, "mean_r": -2.0}}, 1.17) is None          # 不滿 20 筆不判斷
    assert drift_note({}, 1.17) is None


def test_drift_note_reaches_page_and_telegram():
    from export.recommend_generator import BACKTEST_REF, render
    from recommend.telegram_format import compose_recommend_message
    from tests.test_recommend_page import _payload
    p = _payload()
    p["scorecard"]["突破策略"]["recent"] = {"n": 20, "mean_r": -1.43}
    note = "實盤最近 20 筆平均 −1.43R"
    assert note in render(p)
    assert note in compose_recommend_message(p, True, "u")
    assert BACKTEST_REF["mean_r"] == 1.17


# ── 3. 測試不准連外部網路 ─────────────────────────────────────────────
def test_tests_cannot_reach_external_network():
    with pytest.raises(RuntimeError, match="外部網路"):
        socket.getaddrinfo("www.twse.com.tw", 443)
    with pytest.raises(RuntimeError, match="外部網路"):
        socket.create_connection(("8.8.8.8", 53), timeout=1)


def test_localhost_still_allowed():
    srv = socket.socket()
    srv.bind(("127.0.0.1", 0)); srv.listen(1)
    c = socket.create_connection(srv.getsockname(), timeout=1)
    c.close(); srv.close()


# ── 4. 測試不准改 repo 的 docs/（2026-12-09 Debugger 🔴：一支測試寫了真的 docs/report.html） ──
def test_docs_snapshot_detects_new_and_changed_files(tmp_path):
    from tests.conftest import docs_changes, docs_snapshot
    (tmp_path / "a.html").write_text("x", encoding="utf-8")
    before = docs_snapshot(tmp_path)
    (tmp_path / "a.html").write_text("yy", encoding="utf-8")
    (tmp_path / "reports").mkdir()
    (tmp_path / "reports" / "b.html").write_text("z", encoding="utf-8")
    assert docs_changes(before, docs_snapshot(tmp_path)) == ["a.html", "reports/b.html"]
    mid = docs_snapshot(tmp_path)
    (tmp_path / "a.html").unlink()                                         # 刪檔也要抓（Debugger 🟡1）
    assert docs_changes(mid, docs_snapshot(tmp_path)) == ["a.html"]
    assert docs_changes(before, before) == []


def test_intraday_alert_when_realtime_rounds_mostly_short(tmp_path):
    """12/15～12/22 每天大半輪只抓到 0～160／1041 檔，輪數夠就沒警告：抓不到 9 成的輪數超過 MAX_LOW_RUNS 要警告。"""
    p = tmp_path / "runs.json"
    for got in [1026] * 30 + [1] * sr.MAX_LOW_RUNS:
        sr.record_intraday_run(date(2026, 12, 22), p, got=got, total=1041)
    assert json.loads(p.read_text(encoding="utf-8"))["low"] == sr.MAX_LOW_RUNS
    assert sr.intraday_shortfall_message(date(2026, 12, 22), p) is None
    sr.record_intraday_run(date(2026, 12, 22), p, got=160, total=1041)
    msg = sr.intraday_shortfall_message(date(2026, 12, 22), p)
    assert "抓不到股票池 9 成" in msg and "跑了" not in msg
    sr.record_intraday_run(date(2026, 12, 22), p)                    # 沒有覆蓋率（抓取例外）不算抓不全
    assert json.loads(p.read_text(encoding="utf-8"))["low"] == sr.MAX_LOW_RUNS + 1
