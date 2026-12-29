import json
import os
import subprocess
import sys
import time
from datetime import date, datetime, time as dt_time
from pathlib import Path

import pytest

_PROJECT_ROOT = Path(__file__).resolve().parent.parent

sys.path.insert(0, str(_PROJECT_ROOT))
import scripts.run_scheduled as sr
from scripts.run_scheduled import (
    is_trading_day, is_market_hours, ExecutionLock, run_main_py,
    load_summary, compute_signal_hash, load_notification_state, save_notification_state,
    should_notify_intraday, compose_intraday_message, compose_close_message, compose_failure_message,
)


def test_is_trading_day_true_for_weekday():
    assert is_trading_day(date(2026, 8, 26)) is True  # 週三


def test_is_trading_day_false_for_weekend():
    assert is_trading_day(date(2026, 8, 29)) is False  # 週六
    assert is_trading_day(date(2026, 8, 30)) is False  # 週日


def test_is_trading_day_false_for_2026_10_26():
    """官方 10/26 沒開盤、行事曆只到 10/22 → 要靠 TAIWAN_HOLIDAYS 擋（漏列時系統跑了一整天）。"""
    assert is_trading_day(date(2026, 10, 26)) is False


def test_is_market_hours_true_within_window():
    """2026-09-07窗口拉長到15:00：13:30 TWSE正式收盤後到15:00收盤摘要之間，
    盤中排程改成繼續輪詢當保險緩衝，不再是空窗期。"""
    assert is_market_hours(datetime(2026, 8, 26, 10, 30)) is True
    assert is_market_hours(datetime(2026, 8, 26, 9, 0)) is True
    assert is_market_hours(datetime(2026, 8, 26, 13, 30)) is True
    assert is_market_hours(datetime(2026, 8, 26, 14, 0)) is True
    assert is_market_hours(datetime(2026, 8, 26, 15, 0)) is True


def test_is_market_hours_false_outside_window():
    assert is_market_hours(datetime(2026, 8, 26, 8, 59)) is False
    assert is_market_hours(datetime(2026, 8, 26, 15, 1)) is False
    assert is_market_hours(datetime(2026, 8, 29, 10, 30)) is False  # 週六


def test_execution_lock_acquire_and_release(tmp_path):
    lock_path = tmp_path / "scheduler.lock"
    lock = ExecutionLock(str(lock_path))
    assert lock.acquire() is True
    assert lock_path.exists()
    lock.release()
    assert not lock_path.exists()


def test_execution_lock_refuses_when_held_by_live_process(tmp_path):
    lock_path = tmp_path / "scheduler.lock"
    lock_path.write_text(str(os.getpid()), encoding="utf-8")  # 用自己的PID模擬「還活著的持鎖程序」
    lock = ExecutionLock(str(lock_path))
    assert lock.acquire() is False


def test_execution_lock_auto_releases_stale_lock_from_dead_process(tmp_path):
    lock_path = tmp_path / "scheduler.lock"
    lock_path.write_text("999999999")  # 一個幾乎不可能存在的PID
    lock = ExecutionLock(str(lock_path))
    assert lock.acquire() is True


@pytest.mark.skipif(os.name != "nt", reason="Windows 專用的探活路徑")
def test_windows_stale_lock_from_exited_process_is_taken_over(tmp_path, monkeypatch):
    """2026-11-04：PID 不存在時 os.kill(pid, 0) 在 Windows 丟 SystemError，排程整支閃退。
    Windows 不能呼叫 os.kill（signal 0 等於 TerminateProcess）。"""
    proc = subprocess.Popen([sys.executable, "-c", "pass"])
    proc.wait()
    lock_path = tmp_path / "scheduler.lock"
    lock_path.write_text(str(proc.pid), encoding="utf-8")

    def no_kill(*_args):
        raise AssertionError("Windows 不可呼叫 os.kill 探活")

    monkeypatch.setattr("os.kill", no_kill)
    assert ExecutionLock(str(lock_path)).acquire() is True
    lock_path.write_text(str(os.getpid()), encoding="utf-8")
    assert ExecutionLock(str(lock_path)).acquire() is False


def test_push_failure_notifies_once_then_recovery(tmp_path, monkeypatch):
    sent = []
    monkeypatch.setattr(sr, "send_telegram_message", lambda text: sent.append(text) or True)
    flag = tmp_path / "push_failing"
    failed = {"trade_date": "2026-11-05", "push_failed": "逾時", "git_pushed": False}

    assert sr.notify_push_state(failed, flag) == "failed"
    assert sr.notify_push_state(failed, flag) is None  # 連續失敗不重複發
    assert sr.notify_push_state({"push_failed": None, "git_pushed": False}, flag) is None  # 沒變動≠恢復
    assert sr.notify_push_state({"push_failed": None, "git_pushed": True}, flag) == "recovered"
    assert not flag.exists()
    assert len(sent) == 2 and "逾時" in sent[0]


def test_push_failure_flag_not_set_when_telegram_fails(tmp_path, monkeypatch):
    monkeypatch.setattr(sr, "send_telegram_message", lambda text: False)
    flag = tmp_path / "push_failing"
    assert sr.notify_push_state({"push_failed": "逾時"}, flag) is None
    assert not flag.exists()  # 沒送到，下一輪要再試


def test_stuck_lock_notifies_once_per_pid(tmp_path, monkeypatch):
    """2026-11-04：鎖卡住時只寫 log，排程停擺一整天沒人知道。超過最長逾時要發一次通知，同一個 PID 不重複發。"""
    lock_path = tmp_path / "scheduler.lock"
    lock_path.write_text("4242")
    old = time.time() - sr._STUCK_LOCK_SEC - 60
    os.utime(lock_path, (old, old))
    lock = ExecutionLock(str(lock_path))
    lock.held_pid = 4242
    sent = []
    monkeypatch.setattr(sr, "_notify_failure", lambda mode, err, dur: sent.append(err))
    notified = tmp_path / "notified"

    assert sr._notify_if_lock_stuck("intraday", lock, notified) is True
    assert sr._notify_if_lock_stuck("intraday", lock, notified) is False
    assert len(sent) == 1 and "4242" in sent[0]


def test_fresh_lock_does_not_notify(tmp_path, monkeypatch):
    lock_path = tmp_path / "scheduler.lock"
    lock_path.write_text("4242")
    lock = ExecutionLock(str(lock_path))
    lock.held_pid = 4242
    monkeypatch.setattr(sr, "_notify_failure", lambda *a: pytest.fail("不該通知"))
    assert sr._notify_if_lock_stuck("intraday", lock, tmp_path / "notified") is False


@pytest.mark.skipif(os.name == "nt", reason="os.kill 探活只用在 POSIX")
def test_execution_lock_refuses_when_held_by_live_process_with_permission_error(tmp_path, monkeypatch):
    """PermissionError from os.kill means process exists but we can't signal it — should NOT steal lock."""
    lock_path = tmp_path / "scheduler.lock"
    held_pid = 12345  # arbitrary PID for the lock
    lock_path.write_text(str(held_pid), encoding="utf-8")

    def fake_kill(pid, sig):
        if pid == held_pid:
            raise PermissionError("Operation not permitted")
        raise ProcessLookupError("No such process")

    monkeypatch.setattr("os.kill", fake_kill)
    lock = ExecutionLock(str(lock_path))
    # Should refuse to acquire because PermissionError means process IS alive
    assert lock.acquire() is False


def test_run_main_py_intraday_mode_pushes(monkeypatch, tmp_path):
    captured = {}

    class FakeCompleted:
        returncode = 0
        stdout = "ok"
        stderr = ""

    def fake_run(cmd, timeout, cwd=None, **kwargs):
        captured["cmd"] = cmd
        captured["cwd"] = cwd
        return FakeCompleted()

    monkeypatch.setattr(sr, "run_tree", fake_run)
    summary_path = str(tmp_path / "summary.json")
    result = run_main_py("intraday", summary_path)

    assert "--realtime" in captured["cmd"]
    assert "--no-push" not in captured["cmd"]  # 2026-11-04 起盤中每輪都推上網站
    assert "--summary-json" in captured["cmd"]
    assert summary_path in captured["cmd"]
    assert captured["cwd"] is not None  # main.py 用相對路徑，必須固定 cwd=專案根目錄
    assert result["returncode"] == 0


def test_run_main_py_close_mode_excludes_realtime_and_no_push_flags(monkeypatch, tmp_path):
    captured = {}

    class FakeCompleted:
        returncode = 0
        stdout = ""
        stderr = ""

    def fake_run(cmd, **k):
        captured["cmd"] = cmd
        return FakeCompleted()

    monkeypatch.setattr(sr, "run_tree", fake_run)
    run_main_py("close", str(tmp_path / "summary.json"))

    assert "--realtime" not in captured["cmd"]
    assert "--no-push" not in captured["cmd"]
    assert "--require-today" in captured["cmd"]      # 收盤排程已知今天是交易日，行情必須是今天的
    for mode in ("intraday", "preopen"):
        run_main_py(mode, str(tmp_path / "summary.json"))
        assert "--require-today" not in captured["cmd"]


def test_load_summary_reads_json_file(tmp_path):
    p = tmp_path / "summary.json"
    p.write_text(json.dumps({"status": "success", "mode": "close"}), encoding="utf-8")
    assert load_summary(str(p)) == {"status": "success", "mode": "close"}


def test_load_summary_returns_none_when_file_missing(tmp_path):
    assert load_summary(str(tmp_path / "missing.json")) is None


def test_compute_signal_hash_stable_for_same_content():
    summary = {"warnings": ["TPEx逾時", "即時行情抓取失敗"], "market_regime": "小漲"}
    assert compute_signal_hash(summary) == compute_signal_hash({"warnings": ["即時行情抓取失敗", "TPEx逾時"]})


def test_compute_signal_hash_changes_when_warnings_change():
    a = {"warnings": ["TPEx逾時"]}
    b = {"warnings": ["TPEx逾時", "即時行情抓取失敗"]}
    assert compute_signal_hash(a) != compute_signal_hash(b)
    # 市場狀態、融資這類行情內容不影響盤中通知（2026-12-06 Cody：盤中只在出問題時發）
    assert compute_signal_hash({"warnings": [], "market_regime": "大漲"}) == compute_signal_hash({"warnings": []})


def test_load_notification_state_returns_empty_dict_when_missing_or_corrupted(tmp_path):
    assert load_notification_state(str(tmp_path / "missing.json")) == {}
    corrupted = tmp_path / "bad.json"
    corrupted.write_text("{not valid json", encoding="utf-8")
    assert load_notification_state(str(corrupted)) == {}


def test_save_and_reload_notification_state_roundtrip(tmp_path):
    p = tmp_path / "state.json"
    save_notification_state(str(p), {"last_signal_hash": "abc123"})
    assert load_notification_state(str(p)) == {"last_signal_hash": "abc123"}


def test_should_notify_intraday_true_when_hash_changed():
    summary = {"warnings": ["TPEx逾時"]}
    prev_state = {"last_signal_hash": "different-hash"}
    assert should_notify_intraday(summary, prev_state) is True


def test_should_notify_intraday_false_when_hash_unchanged():
    summary = {"warnings": ["TPEx逾時"]}
    prev_state = {"last_signal_hash": compute_signal_hash(summary)}
    assert should_notify_intraday(summary, prev_state) is False


def test_should_notify_intraday_false_without_warnings():
    """沒有資料異常就不發，不管市場狀態怎麼變（2026-12-06 Cody）。"""
    assert should_notify_intraday({"warnings": [], "market_regime": "大跌"}, {}) is False


def test_compose_intraday_message_lists_warnings_only():
    summary = {
        "market_regime_label": "小漲",
        "margin_alerts": [{"stock_id": "2330", "stock_name": "台積電", "margin_pct": 5.2, "price_pct": -3.1, "days": 10}],
        "warnings": ["TPEx逾時"],
    }
    msg = compose_intraday_message(summary)
    assert "資料異常" in msg and "TPEx逾時" in msg
    assert "融資" not in msg and "2330" not in msg and "小漲" not in msg
    assert "進貨分" not in msg and "score" not in msg  # 盤中不該出現任何評分內容


def test_compose_close_message_includes_flow_watch_with_disclosure():
    summary = {
        "market_regime_label": "小漲",
        "margin_alerts": [],
        "flow_watch": [
            {"stock_id": "2317", "stock_name": "鴻海", "net_buy_lots": 3200, "vs_avg20_ratio": 3.2, "turnover": 890000000},
        ],
        "html_updated": True, "git_pushed": True,
    }
    msg = compose_close_message(summary, site_url="https://example.com/chips.html")
    assert "融資" not in msg  # 2026-12-06 Cody：融資警示拿掉
    assert "未到" not in msg
    assert "今日籌碼動向" in msg
    assert "純觀察" in msg or "非推薦" in msg  # 誠實揭露文字必須存在
    assert "2317 鴻海" in msg
    assert "3,200張" in msg or "3200張" in msg
    assert "3.2倍" in msg
    assert "https://example.com/chips.html" in msg


def test_compose_close_message_tolerates_flow_watch_entry_missing_fields():
    """summary 形狀跟預期不符（欄位改名/缺漏）時，訊息組裝不該用 [] 直接炸 KeyError——
    應該用 .get() 帶合理預設值，讓通知仍能送出（內容降級但不中斷）。"""
    summary = {
        "market_regime_label": "小漲",
        "margin_alerts": [],
        "flow_watch": [
            {"stock_id": "2317"},  # 缺 stock_name/net_buy_lots/vs_avg20_ratio/turnover
        ],
        "html_updated": True, "git_pushed": True,
    }
    msg = compose_close_message(summary, site_url="https://example.com/chips.html")
    assert "2317" in msg
    assert "0張" in msg  # net_buy_lots 缺漏時的合理預設值
    assert "近20日法人資料不足" in msg
    assert "成交值資料不足" in msg


def test_compose_close_message_says_which_market_institutional_is_missing():
    """17:00 法人沒到齊：寫出哪個市場沒到，不發一則看不出原因的空訊息（2026-12-06 Cody）。"""
    summary = {"trade_date": "2026-12-07", "market_regime_label": "小漲", "flow_watch": [],
               "flow_watch_missing": ["上市", "上櫃"], "git_pushed": True}
    msg = compose_close_message(summary, site_url="https://example.com/")
    assert "三大法人：上市、上櫃資料未到，晚上報告會補" in msg
    assert "今日籌碼動向" not in msg


def test_compose_failure_message_includes_error_and_duration():
    msg = compose_failure_message("close", "TPEx API timeout", 130)
    assert "台股排程執行失敗" in msg
    assert "TPEx API timeout" in msg
    assert "2 分 10 秒" in msg or "130" in msg


# ── finding 1（critical）：真的用 subprocess 直接跑 `python scripts/run_scheduled.py`，
# 而不是像本檔案上方那樣自己先把專案根目錄塞進 sys.path 再 import——這樣才會真的踩到
# 「sys.path[0] 預設是 scripts/ 目錄，notifications 套件解析不到」這個問題，
# 之前 in-process 的測試方式測不出這個 bug（sys.path 已經被本檔案自己汙染過了）。

def test_direct_subprocess_invocation_invalid_mode_does_not_import_crash():
    """無效 mode 應該走 usage 錯誤分支（return 1 + 印 Usage），而不是在 import
    notifications.telegram 那一行就先炸 ModuleNotFoundError。"""
    result = subprocess.run(
        [sys.executable, "scripts/run_scheduled.py", "some-invalid-mode"],
        capture_output=True, text=True, cwd=str(_PROJECT_ROOT),
    )
    assert "ModuleNotFoundError" not in result.stderr
    assert "ImportError" not in result.stderr
    assert result.returncode == 1
    assert "Usage:" in result.stdout


def test_direct_subprocess_invocation_test_notify_fails_with_config_error_not_import_error():
    """更嚴格的 smoke test：走到真的 import notifications.telegram 並呼叫
    send_telegram_message() 的 test-notify 路徑。刻意把 TELEGRAM_BOT_TOKEN/
    TELEGRAM_CHAT_ID 蓋成空字串（而非單純從環境刪掉——load_dotenv() 預設
    override=False，蓋成空字串才能保證不管 .env 檔案當下內容為何都測得穩定），
    確認失敗原因是「設定缺失」（TelegramConfigError），而不是 sys.path 沒修好
    造成的 ModuleNotFoundError/ImportError。"""
    env = dict(os.environ)
    env["TELEGRAM_BOT_TOKEN"] = ""
    env["TELEGRAM_CHAT_ID"] = ""
    result = subprocess.run(
        [sys.executable, "scripts/run_scheduled.py", "test-notify"],
        capture_output=True, text=True, cwd=str(_PROJECT_ROOT), env=env,
    )
    assert "ModuleNotFoundError" not in result.stderr
    assert "ImportError" not in result.stderr
    assert result.returncode == 1
    assert "設定錯誤" in result.stdout


# ── main() 的整合測試：透過 monkeypatch 把 _SUMMARY_PATH/_STATE_PATH/_LOCK_PATH 換成
# tmp_path 底下的路徑，避免碰到真實的 logs/、data/ 檔案，同時對 run_main_py()/
# send_telegram_message()/is_trading_day() 等外部依賴打樁，讓 main() 本體邏輯可以在不
# 碰網路、不呼叫真的 main.py 的情況下被測到。

def _patch_paths(monkeypatch, tmp_path):
    summary_path = tmp_path / "summary.json"
    state_path = tmp_path / "notification_state.json"
    lock_path = tmp_path / "scheduler.lock"
    monkeypatch.setattr(sr, "_SUMMARY_PATH", summary_path)
    monkeypatch.setattr(sr, "_STATE_PATH", state_path)
    monkeypatch.setattr(sr, "_LOCK_PATH", lock_path)
    return summary_path, state_path, lock_path


def test_main_intraday_does_not_persist_state_when_telegram_send_fails(monkeypatch, tmp_path):
    """finding 4: Telegram 發送失敗（send_telegram_message 回傳 False）時，不能把這次的
    signal hash 寫進 notification_state.json——否則下一輪排程算出同一個 hash，
    should_notify_intraday() 會誤判成『已經通知過』，永久吃掉這個警示，直到訊號本身
    改變為止。"""
    summary_path, state_path, lock_path = _patch_paths(monkeypatch, tmp_path)
    summary = {
        "market_regime_label": "小漲", "market_regime": "小漲",
        "warnings": ["TPEx逾時"],
    }

    def fake_run_main_py(mode, path, timeout=900):
        Path(path).write_text(json.dumps(summary, ensure_ascii=False), encoding="utf-8")
        return {"returncode": 0, "stdout": "", "stderr": ""}

    monkeypatch.setattr(sr, "run_main_py", fake_run_main_py)
    monkeypatch.setattr(sr, "send_telegram_message", lambda text: False)  # 模擬發送失敗
    monkeypatch.setattr(sr, "is_market_hours", lambda now: True)
    monkeypatch.setattr(sys, "argv", ["run_scheduled.py", "intraday"])

    exit_code = sr.main()

    assert exit_code == 0  # main.py 本身成功執行，只是通知沒送出去，不算 main() 失敗
    assert not state_path.exists()
    # 下一輪同一份 summary 仍應判斷「要通知」——state 沒被錯誤地標記成已通知
    prev_state = sr.load_notification_state(str(state_path))
    assert sr.should_notify_intraday(summary, prev_state) is True


def test_main_intraday_persists_state_when_telegram_send_succeeds(monkeypatch, tmp_path):
    """對照組：發送成功時才應該寫入 notification_state.json，確保 finding 4 的修復
    只擋『失敗不寫』，沒有連帶把『成功也不寫』的正常路徑弄壞。"""
    summary_path, state_path, lock_path = _patch_paths(monkeypatch, tmp_path)
    summary = {
        "market_regime_label": "小漲", "market_regime": "小漲",
        "warnings": ["TPEx逾時"],
    }

    def fake_run_main_py(mode, path, timeout=900):
        Path(path).write_text(json.dumps(summary, ensure_ascii=False), encoding="utf-8")
        return {"returncode": 0, "stdout": "", "stderr": ""}

    monkeypatch.setattr(sr, "run_main_py", fake_run_main_py)
    monkeypatch.setattr(sr, "send_telegram_message", lambda text: True)
    monkeypatch.setattr(sr, "is_market_hours", lambda now: True)
    monkeypatch.setattr(sys, "argv", ["run_scheduled.py", "intraday"])

    exit_code = sr.main()

    assert exit_code == 0
    assert state_path.exists()
    saved = json.loads(state_path.read_text(encoding="utf-8"))
    assert saved["last_signal_hash"] == sr.compute_signal_hash(summary)


def test_main_close_detects_stale_summary_as_missing_and_notifies_failure(monkeypatch, tmp_path):
    """finding 5 + 7-2: main.py 回 exit 0 但沒有寫出新的 summary（模擬 Task 3 之後的
    non-fatal 寫檔失敗）時，若 logs/latest_summary.json 還殘留舊檔（例如前一天的），
    run_scheduled.py 不能把舊資料當新鮮結果去通知——執行前必須先刪舊檔，讓「讀不到
    summary」正確地被偵測到；且這個分支要送一則失敗通知，不能讓使用者以為
    『沒收到訊息＝一切正常』。"""
    summary_path, state_path, lock_path = _patch_paths(monkeypatch, tmp_path)
    stale_summary = {"trade_date": "2020-01-01", "market_regime_label": "舊資料"}
    summary_path.write_text(json.dumps(stale_summary, ensure_ascii=False), encoding="utf-8")

    def fake_run_main_py(mode, path, timeout=900):
        # 模擬 main.py 執行成功但摘要寫入失敗：exit 0、不寫任何檔案
        return {"returncode": 0, "stdout": "", "stderr": ""}

    sent = []
    monkeypatch.setattr(sr, "run_main_py", fake_run_main_py)
    monkeypatch.setattr(sr, "send_telegram_message", lambda text: sent.append(text) or True)
    monkeypatch.setattr(sr, "is_trading_day", lambda d: True)
    monkeypatch.setattr(sys, "argv", ["run_scheduled.py", "close"])

    exit_code = sr.main()

    assert exit_code == 1
    assert not summary_path.exists()  # 舊檔已被本次執行前的 unlink 清掉，且沒有新檔補上
    assert len(sent) == 1
    assert "讀不到執行摘要" in sent[0]


def test_main_sends_failure_notification_on_subprocess_timeout(monkeypatch, tmp_path):
    """finding 7-1: run_main_py() 逾時（main.py 卡超過 15 分鐘拋出的
    subprocess.TimeoutExpired）不該讓例外原封不動炸出 main()、也不該完全沒有通知——
    要送一則失敗通知，並讓 main() 回傳 1（執行鎖仍能透過外層 finally 正常釋放）。"""
    summary_path, state_path, lock_path = _patch_paths(monkeypatch, tmp_path)

    def fake_run_main_py(mode, path, timeout=900):
        raise subprocess.TimeoutExpired(cmd=[sys.executable, "main.py"], timeout=900)

    sent = []
    monkeypatch.setattr(sr, "run_main_py", fake_run_main_py)
    monkeypatch.setattr(sr, "send_telegram_message", lambda text: sent.append(text) or True)
    monkeypatch.setattr(sr, "is_trading_day", lambda d: True)
    monkeypatch.setattr(sys, "argv", ["run_scheduled.py", "close"])

    exit_code = sr.main()

    assert exit_code == 1
    assert len(sent) == 1
    assert "逾時" in sent[0]
    assert not lock_path.exists()  # finally 區塊仍正常釋放鎖


def test_close_sends_recommend_message_when_new_signals(monkeypatch):
    import scripts.run_scheduled as rs
    sent = []
    monkeypatch.setattr(rs, "send_telegram_message", lambda text, **kw: sent.append((text, kw)) or True)
    rec = {"trade_date": "2026-10-22", "header": {}, "new": [{"sector": "散熱", "count": 1, "cards": [
        {"stock_id": "3017", "stock_name": "奇鋐", "type": "續攻", "n_routes": 2, "close": 1.0, "change_pct": 9.9,
         "alerts": []}]}], "active": [], "invalid": [], "taiex_above_ma20": True}
    rs.send_recommend_message({"recommend": rec}, "https://x/")
    assert sent and sent[0][1]["parse_mode"] == "HTML" and "https://x/recommend.html" in sent[0][0]
    sent.clear()
    rs.send_recommend_message({"recommend": {**rec, "new": []}}, "https://x/")
    rs.send_recommend_message({}, "https://x/")
    assert not sent


def test_recommend_message_failure_is_logged_not_raised(monkeypatch):
    import scripts.run_scheduled as rs
    monkeypatch.setattr(rs, "compose_recommend_message", lambda *a, **k: (_ for _ in ()).throw(TypeError("壞")))
    rs.send_recommend_message({"recommend": {"new": [{"sector": "x", "count": 1, "cards": []}]}}, "https://x/")


# ── 推薦發布 preopen（2026-10-26；10-27 改成資料到齊才發布）──────────────────────────

def _card(sid):
    return {"stock_id": sid, "stock_name": sid, "type": "整理", "n_routes": 1, "close": 10.0, "change_pct": 9.9,
            "alerts": []}


def test_run_main_py_preopen_mode_calls_publish_recommend(monkeypatch, tmp_path):
    captured = {}

    class FakeCompleted:
        returncode, stdout, stderr = 0, "", ""

    monkeypatch.setattr(sr, "run_tree", lambda cmd, **kw: captured.setdefault("cmd", cmd) and FakeCompleted())
    run_main_py("preopen", str(tmp_path / "s.json"))
    assert "--publish-recommend" in captured["cmd"] and "--realtime" not in captured["cmd"]


def test_preopen_message_lists_only_added_and_skips_when_none(monkeypatch):
    sent = []
    monkeypatch.setattr(sr, "send_telegram_message", lambda text, **kw: sent.append((text, kw)) or True)
    rec = {"trade_date": "2026-10-23", "header": {}, "active": [], "invalid": [], "taiex_above_ma20": None,
           "new": [{"sector": "銅箔基板", "count": 2, "cards": [_card("6213"), _card("6672")]}]}
    sr.send_preopen_message({"recommend": rec, "added": ["6672"]}, "https://x/")
    assert len(sent) == 1 and sent[0][1]["parse_mode"] == "HTML"
    assert "資料更新" in sent[0][0] and "6672" in sent[0][0] and "6213" not in sent[0][0]
    assert "[銅箔基板 1檔]" in sent[0][0]
    sent.clear()
    sr.send_preopen_message({"recommend": rec, "added": []}, "https://x/")
    sr.send_preopen_message({"mode": "preopen", "updated": False, "added": [], "recommend": None}, "https://x/")
    assert not sent


def test_main_preopen_runs_even_on_weekend_and_sends_on_added(monkeypatch, tmp_path):
    _patch_paths(monkeypatch, tmp_path)
    calls, sent = [], []
    summary = {"mode": "preopen", "updated": True, "added": ["6672"],
               "recommend": {"trade_date": "2026-10-23", "header": {}, "active": [], "invalid": [],
                             "new": [{"sector": "銅箔基板", "count": 1, "cards": [_card("6672")]}]}}

    def fake_run(mode, path, timeout=900):
        calls.append((mode, timeout))
        Path(path).write_text(json.dumps(summary, ensure_ascii=False), encoding="utf-8")
        return {"returncode": 0, "stdout": "", "stderr": ""}

    monkeypatch.setattr(sr, "run_main_py", fake_run)
    monkeypatch.setattr(sr, "send_telegram_message", lambda text, **kw: sent.append(text) or True)
    monkeypatch.setattr(sys, "argv", ["run_scheduled.py", "preopen"])
    monkeypatch.setattr(sr, "is_trading_day", lambda d: False)      # 週末也要跑：週五集保多半週末公布
    assert sr.main() == 0
    assert calls == [("preopen", sr._PREOPEN_TIMEOUT_SEC)] and len(sent) == 1 and "資料更新" in sent[0]


def test_failure_message_labels_preopen():
    assert "模式：推薦發布" in compose_failure_message("preopen", "x", 1.0)


def test_preopen_message_sent_for_withdrawn_only(monkeypatch):
    sent = []
    monkeypatch.setattr(sr, "send_telegram_message", lambda text, **kw: sent.append(text) or True)
    rec = {"trade_date": "2026-10-23", "header": {}, "active": [], "invalid": [], "new": []}
    sr.send_preopen_message({"recommend": rec, "added": [],
                             "withdrawn": [{"stock_id": "3537", "stock_name": "晶相光", "reason": "法人…"}]}, "https://x/")
    assert len(sent) == 1 and "撤回 1 檔" in sent[0]


def test_first_publish_sends_full_recommend_table(monkeypatch):
    sent = []
    monkeypatch.setattr(sr, "send_telegram_message", lambda text, **kw: sent.append(text) or True)
    rec = {"trade_date": "2026-10-27", "header": {}, "active": [], "invalid": [], "taiex_above_ma20": False,
           "new": [{"sector": "PCB", "count": 1, "cards": [_card("4526")]}]}
    sr.send_preopen_message({"recommend": rec, "first": True, "added": [], "withdrawn": []}, "https://x/")
    assert len(sent) == 1 and sent[0].startswith("10/27 推薦\n") and "4526" in sent[0]
    sent.clear()
    sr.send_preopen_message({"recommend": {**rec, "new": []}, "first": True}, "https://x/")   # 沒有新訊號不發
    sr.send_preopen_message({"recommend": None, "waiting": ["上櫃外資持股"]}, "https://x/")   # 還在等資料不發
    assert not sent


def test_close_mode_no_longer_sends_recommend(monkeypatch, tmp_path):
    """推薦改由 preopen（推薦發布）排程在資料到齊後發；收盤只發收盤摘要（2026-10-27）。"""
    import inspect
    src = inspect.getsource(sr.main)
    close_branch = src[src.index("else:  # close"):]
    assert "send_recommend_message(" not in close_branch.split("except TelegramConfigError")[0]


def test_first_publish_without_new_signal_still_sends_sector_summary(monkeypatch):
    sent = []
    monkeypatch.setattr(sr, "send_telegram_message", lambda text, **kw: sent.append(text) or True)
    rec = {"trade_date": "2026-10-28", "header": {}, "active": [], "invalid": [], "new": [],
           "leaders": {"sectors": [{"rank": 1, "sector": "銅箔基板", "n": 14, "ret21": 6.6, "status": "拉回中"}]}}
    sr.send_preopen_message({"recommend": rec, "first": True}, "https://x/")
    assert len(sent) == 1 and "今天沒有新訊號" in sent[0] and "1. 銅箔基板 +6.6% 拉回中" in sent[0]


def test_first_publish_with_withdrawn_also_sends_withdraw_note(monkeypatch):
    sent = []
    monkeypatch.setattr(sr, "send_telegram_message", lambda text, **kw: sent.append(text) or True)
    rec = {"trade_date": "2026-10-27", "header": {}, "active": [], "invalid": [],
           "new": [{"sector": "PCB", "count": 1, "cards": [_card("4526")]}]}
    sr.send_preopen_message({"recommend": rec, "first": True,
                             "withdrawn": [{"stock_id": "1569", "stock_name": "濱川", "reason": "法人…"}]}, "https://x/")
    assert len(sent) == 2 and sent[0].startswith("10/27 推薦\n") and "撤回 1 檔" in sent[1]


class _FakeLock:
    """前 free_after 次 acquire 失敗（鎖被盤中那輪拿著），之後成功。"""

    def __init__(self, free_after: int):
        self.free_after, self.calls, self.held_pid = free_after, 0, 4242

    def acquire(self, quiet=False):
        self.calls += 1
        return self.calls > self.free_after


def _fake_clock():
    t = [0.0]
    return (lambda s: t.__setitem__(0, t[0] + s)), (lambda: t[0])


def test_close_waits_for_intraday_lock_then_runs():
    """盤中最後一輪 14:59 才開始，15:00 收盤要等它結束再跑，不能直接放棄（2026-11-30、12-01 收盤都沒跑）。"""
    sleep, clock = _fake_clock()
    lock = _FakeLock(free_after=8)                       # 第 9 次（約 2 分鐘後）拿到
    assert sr.acquire_with_wait(lock, 600, poll_sec=15, sleep=sleep, clock=clock) is True
    assert clock() == 120


def test_close_gives_up_after_wait_limit():
    sleep, clock = _fake_clock()
    lock = _FakeLock(free_after=10_000)
    assert sr.acquire_with_wait(lock, 600, poll_sec=15, sleep=sleep, clock=clock) is False
    assert clock() == 600


def test_intraday_does_not_wait():
    sleep, clock = _fake_clock()
    lock = _FakeLock(free_after=1)
    assert sr.acquire_with_wait(lock, sr._LOCK_WAIT_SEC.get("intraday", 0), sleep=sleep, clock=clock) is False
    assert lock.calls == 1 and clock() == 0


def test_lock_wait_covers_intraday_timeout():
    """收盤／推薦發布等的時間要比盤中一輪的逾時長，才保證等得到。"""
    assert sr._LOCK_WAIT_SEC["close"] > sr._INTRADAY_TIMEOUT_SEC
    assert sr._LOCK_WAIT_SEC["preopen"] > sr._INTRADAY_TIMEOUT_SEC


def test_main_intraday_resets_state_when_warnings_clear(monkeypatch, tmp_path):
    """異常解除後把記錄清掉，同一個異常之後再出現才會再通知；沒有異常時不發（2026-12-06 Cody）。"""
    summary_path, state_path, lock_path = _patch_paths(monkeypatch, tmp_path)
    warned = {"warnings": ["TPEx逾時"]}
    sr.save_notification_state(str(state_path), {"last_signal_hash": sr.compute_signal_hash(warned)})
    clean = {"market_regime": "大跌", "warnings": []}

    def fake_run_main_py(mode, path, timeout=900):
        Path(path).write_text(json.dumps(clean, ensure_ascii=False), encoding="utf-8")
        return {"returncode": 0, "stdout": "", "stderr": ""}

    sent = []
    monkeypatch.setattr(sr, "run_main_py", fake_run_main_py)
    monkeypatch.setattr(sr, "send_telegram_message", lambda text: sent.append(text) or True)
    monkeypatch.setattr(sr, "is_market_hours", lambda now: True)
    monkeypatch.setattr(sys, "argv", ["run_scheduled.py", "intraday"])

    assert sr.main() == 0
    assert sent == []
    assert sr.should_notify_intraday(warned, sr.load_notification_state(str(state_path))) is True


def _retry_results(monkeypatch, codes):
    import scripts.run_scheduled as sr
    left, waits = list(codes), []
    monkeypatch.setattr(sr, "run_main_py", lambda *a, **k: {"returncode": left.pop(0), "stdout": "", "stderr": ""})

    def go(mode):
        return sr.run_with_retry(mode, "s.json", 1, sleep=waits.append)["returncode"], len(waits), len(left)
    return go


def test_close_retries_until_prices_are_ready(monkeypatch):
    assert _retry_results(monkeypatch, [75, 0, 0])("close") == (0, 1, 1)


def test_close_gives_up_after_three_attempts(monkeypatch):
    assert _retry_results(monkeypatch, [75, 75, 75, 0])("close") == (75, 2, 1)


def test_other_failures_and_modes_are_not_retried(monkeypatch):
    assert _retry_results(monkeypatch, [1, 0])("close") == (1, 0, 1)
    assert _retry_results(monkeypatch, [75, 0])("intraday") == (75, 0, 1)


def test_exit_code_matches_main():
    import main
    import scripts.run_scheduled as sr
    assert sr.EXIT_PRICES_NOT_READY == main.EXIT_PRICES_NOT_READY
