"""_retry_fetch() 的回歸測試（debug-tasks.md #6：TWSE/TPEx 籌碼抓取單邊整批失敗，
加重試機制。實測 2026-07-13 TPEx 三大法人/融資融券 API 當下正常，但當次抓取因暫時性
問題整批漏掉——這兩個 TPEx 端點沒有歷史回補路徑，失敗一次當天資料就永久遺失）。"""
import json
from datetime import date

import pytest

import main
from main import (
    _retry_fetch, _update_chips_db, _update_shareholder_db,
    _update_fundamentals_db, _update_insider_holdings_db,
)


class _CustomError(Exception):
    pass


def test_retry_fetch_returns_immediately_on_success():
    calls = []

    def fn():
        calls.append(1)
        return "ok"

    result = _retry_fetch(fn, backoff=(0, 0))
    assert result == "ok"
    assert len(calls) == 1


def test_retry_fetch_retries_transient_failure_then_succeeds():
    calls = []

    def fn():
        calls.append(1)
        if len(calls) < 3:
            raise ConnectionError("transient")
        return "ok"

    result = _retry_fetch(fn, retries=3, backoff=(0, 0), retry_on=(ConnectionError,))
    assert result == "ok"
    assert len(calls) == 3


def test_retry_fetch_raises_last_exception_after_exhausting_retries():
    calls = []

    def fn():
        calls.append(1)
        raise ConnectionError(f"fail {len(calls)}")

    with pytest.raises(ConnectionError, match="fail 3"):
        _retry_fetch(fn, retries=3, backoff=(0, 0), retry_on=(ConnectionError,))
    assert len(calls) == 3


def test_retry_fetch_does_not_retry_excluded_exception_types():
    """retry_on 沒涵蓋到的例外型別（例如 TWSE『尚未發布』的 ValueError）要立即往外拋，
    不能被重試機制吃掉、延誤既有的日期回退邏輯。"""
    calls = []

    def fn():
        calls.append(1)
        raise ValueError("not published yet")

    with pytest.raises(ValueError, match="not published yet"):
        _retry_fetch(fn, retries=3, backoff=(0, 0), retry_on=(_CustomError,))
    assert len(calls) == 1, "排除在 retry_on 之外的例外型別不該被重試"


def test_retry_fetch_passes_args_and_kwargs_through():
    def fn(a, b, c=None):
        return (a, b, c)

    result = _retry_fetch(fn, 1, 2, backoff=(0, 0), c=3)
    assert result == (1, 2, 3)

# 缺週回補的「只補缺的那幾週」邏輯已改用 scrapers/shareholder.py::plan_backfill_dates
# （見 tests/test_shareholder.py），main.py 本地曾經獨立實作過一份同用途的
# _missing_shareholder_dates，merge 時確認功能重複、已移除，測試隨之移除。


import inspect
from datetime import date, datetime
from main import _build_run_summary, _push_html, run


def test_build_run_summary_close_mode_includes_flow_watch():
    started = datetime(2026, 8, 26, 15, 0, 0)
    finished = datetime(2026, 8, 26, 15, 1, 32)
    summary = _build_run_summary(
        trade_date=date(2026, 8, 26),
        realtime=False,
        market_regime={"tier": "小漲"},
        flow_watch_missing=["上櫃"],
        flow_watch=[{"stock_id": "2317", "stock_name": "鴻海", "net_buy_lots": 3200, "vs_avg20_ratio": 3.2, "turnover": 890000000}],
        html_updated=True, git_pushed=True,
        started_at=started, finished_at=finished, warnings=[],
    )
    assert summary["status"] == "success"
    assert summary["mode"] == "close"
    assert summary["trade_date"] == "2026-08-26"
    assert summary["market_regime"] == "小漲"
    assert summary["market_regime_label"] == "小漲"
    assert "margin_alerts" not in summary  # 2026-12-06 Cody：融資警示不再進通知
    assert summary["flow_watch_missing"] == ["上櫃"]
    assert summary["flow_watch"] == [{"stock_id": "2317", "stock_name": "鴻海", "net_buy_lots": 3200, "vs_avg20_ratio": 3.2, "turnover": 890000000}]
    assert summary["html_updated"] is True
    assert summary["git_pushed"] is True
    assert summary["duration_seconds"] == 92


def test_build_run_summary_intraday_mode_excludes_flow_watch():
    """盤中模式不帶flow_watch欄位——避免run_scheduled.py誤把觀察用內容當盤中通知素材。"""
    started = datetime(2026, 8, 26, 10, 30, 0)
    finished = datetime(2026, 8, 26, 10, 31, 25)
    summary = _build_run_summary(
        trade_date=date(2026, 8, 26), realtime=True,
        market_regime=None, flow_watch=[],
        html_updated=False, git_pushed=False,
        started_at=started, finished_at=finished, warnings=["TPEx逾時"],
    )
    assert summary["mode"] == "intraday"
    assert "flow_watch" not in summary
    assert "margin_alerts" not in summary and "flow_watch_missing" not in summary
    assert summary["market_regime"] is None
    assert summary["warnings"] == ["TPEx逾時"]


def test_build_run_summary_intraday_mode_warnings_do_not_auto_include_no_push():
    """finding 3: warnings 只該帶真正的資料異常，不該帶「--no-push」這種正常設計行為
    （intraday 模式本來就永遠是 --no-push）。_build_run_summary() 是純函式、原封不動
    照抄呼叫端傳入的 warnings，不會自己塞任何東西——這裡明確給空 list，確認回傳的
    summary 不會憑空多出 --no-push 相關字樣。"""
    started = datetime(2026, 8, 26, 10, 30, 0)
    finished = datetime(2026, 8, 26, 10, 31, 25)
    summary = _build_run_summary(
        trade_date=date(2026, 8, 26), realtime=True,
        market_regime=None, flow_watch=[],
        html_updated=False, git_pushed=False,
        started_at=started, finished_at=finished, warnings=[],
    )
    assert summary["warnings"] == []
    assert not any("no-push" in w or "no_push" in w for w in summary["warnings"])


def test_run_no_longer_auto_appends_no_push_warning_for_intraday_mode():
    """finding 3 的實際 bug 出在 run()：push=False（intraday 模式恆真）時，過去會無條件
    把「--no-push：本次未執行git commit/push」塞進 _run_warnings，讓
    compose_intraday_message() 的『資料異常』欄位在每次盤中通知都被誤報成有異常。
    git_pushed 欄位已經足夠表達「這次有沒有推」，不需要在 warnings 重複一份。

    run() 本身牽動大量外部資源（網路抓取、DuckDB、檔案 I/O），端對端呼叫測試成本
    過高、也超出這次修復範圍，這裡改用原始碼檢查直接鎖定這個字面字串不再出現，
    避免之後又被加回去。"""
    source = inspect.getsource(run)
    assert "--no-push：本次未執行git commit/push" not in source


class _FakeCompletedProcess:
    def __init__(self, returncode: int = 0):
        self.returncode = returncode


def test_push_html_returns_false_when_no_html_changes(monkeypatch):
    """finding 6: docs/*.html 沒有變動（git diff --cached --quiet 回 0）代表這次沒有東西
    需要推，_push_html() 要老實回傳 False，不能讓呼叫端誤以為網站已更新。"""
    def fake_run(cmd, *args, **kwargs):
        if cmd[:2] == ["git", "diff"]:
            return _FakeCompletedProcess(returncode=0)  # 無變動
        return _FakeCompletedProcess(returncode=0)

    monkeypatch.setattr("main.subprocess.run", fake_run)
    monkeypatch.setattr("main.run_tree", fake_run)  # git pull／push 走 run_tree（有逾時）
    failures = []
    assert _push_html(date(2026, 8, 26), failures) is False
    assert failures == []  # 沒變動不算失敗，不該發推送失敗通知


def test_push_html_returns_true_when_push_succeeds(monkeypatch):
    """finding 6: 完整 add → commit → pull --rebase → push 全部成功時，_push_html()
    要回傳 True，讓 run() 能把真實結果寫進 summary 的 git_pushed 欄位。"""
    def fake_run(cmd, *args, **kwargs):
        if cmd[:2] == ["git", "diff"]:
            return _FakeCompletedProcess(returncode=1)  # 有變動
        return _FakeCompletedProcess(returncode=0)  # add/commit/pull/push 全部成功

    monkeypatch.setattr("main.subprocess.run", fake_run)
    monkeypatch.setattr("main.run_tree", fake_run)  # git pull／push 走 run_tree（有逾時）
    assert _push_html(date(2026, 8, 26)) is True


def test_push_html_returns_false_when_git_command_raises(monkeypatch):
    """finding 6: git add/commit/push（check=True）任何一步丟例外都被外層 except 吞掉、
    只記 log——修復前這個分支完全不影響回傳值（原本是 None），呼叫端沒辦法分辨這次
    到底有沒有真的推上去。現在必須回傳 False，避免 Telegram 收盤訊息誤報「網站已更新」。"""
    def fake_run(cmd, *args, **kwargs):
        if cmd[:2] == ["git", "diff"]:
            return _FakeCompletedProcess(returncode=1)  # 有變動，進入 commit
        raise RuntimeError("git commit failed")

    monkeypatch.setattr("main.subprocess.run", fake_run)
    monkeypatch.setattr("main.run_tree", fake_run)  # git pull／push 走 run_tree（有逾時）
    assert _push_html(date(2026, 8, 26)) is False


def test_push_html_returns_false_when_pull_rebase_fails(monkeypatch):
    """finding 6: pull --rebase 失敗（非衝突，例如無 upstream/網路問題）這條路徑本來就
    不會 push，_push_html() 要回傳 False。"""
    def fake_run(cmd, *args, **kwargs):
        if cmd[:2] == ["git", "diff"]:
            return _FakeCompletedProcess(returncode=1)  # 有變動
        if cmd[:2] == ["git", "pull"]:
            return _FakeCompletedProcess(returncode=1)  # rebase 失敗
        if cmd[:3] == ["git", "rev-parse", "--git-path"]:
            return _FakeCompletedProcess(returncode=1)  # 沒有 rebase 卡住
        return _FakeCompletedProcess(returncode=0)

    monkeypatch.setattr("main.subprocess.run", fake_run)
    monkeypatch.setattr("main.run_tree", fake_run)  # git pull／push 走 run_tree（有逾時）
    assert _push_html(date(2026, 8, 26)) is False


def test_push_html_returns_false_when_push_times_out(monkeypatch):
    """2026-11-04：git push 沒逾時卡了 22 小時、排程鎖不放。逾時要回 False，而且 push 一定帶 timeout。"""
    import subprocess as sp
    seen = {}

    def fake_run(cmd, *args, **kwargs):
        if cmd[:2] == ["git", "diff"]:
            return _FakeCompletedProcess(returncode=1)
        if cmd[:2] == ["git", "push"]:
            seen["timeout"] = kwargs.get("timeout")
            seen["stdin"] = kwargs.get("stdin")
            raise sp.TimeoutExpired(cmd, kwargs.get("timeout"))
        return _FakeCompletedProcess(returncode=0)

    monkeypatch.setattr("main.subprocess.run", fake_run)
    monkeypatch.setattr("main.run_tree", fake_run)
    failures = []
    assert _push_html(date(2026, 8, 26), failures) is False
    assert failures == ["逾時"]
    assert seen["timeout"] == main.GIT_NET_TIMEOUT_SEC
    assert seen["stdin"] is sp.DEVNULL


def test_push_html_pull_timeout_counts_as_pull_failure(monkeypatch):
    import subprocess
    calls = []

    def fake_run(cmd, *args, **kwargs):
        calls.append(cmd[:2])
        if cmd[:2] == ["git", "diff"]:
            return _FakeCompletedProcess(returncode=1)
        if cmd[:2] == ["git", "pull"]:
            raise subprocess.TimeoutExpired(cmd, kwargs.get("timeout"))
        if cmd[:3] == ["git", "rev-parse", "--git-path"]:
            return _FakeCompletedProcess(returncode=1)
        return _FakeCompletedProcess(returncode=0)

    monkeypatch.setattr("main.subprocess.run", fake_run)
    monkeypatch.setattr("main.run_tree", fake_run)
    assert _push_html(date(2026, 8, 26)) is False
    assert ["git", "push"] not in calls


def _stub_all_chips_fetches(monkeypatch, empty_df):
    """把 _update_chips_db() 會呼叫的 backfill_chips()(TWSE三大法人/融資融券/外資持股%
    合併回補，2026-09-02改版)＋3個TPEx抓取函式全部換成假函式——這幾個測試只在意warnings
    有沒有正確附加，不該真的打TWSE/TPEx網路（之前一版忘記mock這些，測試會真的發HTTPS
    請求出去，違反Developer規則的「不要自己執行程式跑資料」，已修正）。"""
    monkeypatch.setattr(
        main, "backfill_chips",
        lambda *a, **k: {"institutional": 0, "margin": 0, "foreign_holdings": 0},
    )
    for name in ("fetch_institutional_tpex", "fetch_margin_all_tpex", "fetch_foreign_holding_tpex"):
        monkeypatch.setattr(main, name, lambda *a, **k: empty_df)
    # 不碰真的 data/screener.db（2026-11-26 Debugger：在正式資料夾跑會跟排程搶寫入鎖、乾淨 clone 會多出 DB 檔）
    monkeypatch.setattr(main, "init_db", lambda: None)


def test_update_chips_db_appends_price_import_failure_to_warnings(monkeypatch):
    """DuckDB 行情匯入失敗時，除了 logger.warning，也要附進 warnings list——
    2026-08-27 全分支 review 抓到的殘留項：舊版這類失敗只寫 log，排程通知的
    「資料異常」看不到，會誤報「資料完整性：正常」。"""
    import pandas as pd

    def _boom(*args, **kwargs):
        raise RuntimeError("匯入炸了")

    monkeypatch.setattr(main, "import_csv_prices", _boom)
    monkeypatch.setattr(main, "import_sector_stocks", lambda: None)
    _stub_all_chips_fetches(monkeypatch, pd.DataFrame())
    warnings: list = []

    _update_chips_db(date(2026, 8, 26), ["2330"], warnings=warnings)

    assert warnings == ["DuckDB 行情匯入失敗"]


def test_update_chips_db_appends_chips_backfill_failure_to_warnings(monkeypatch):
    """籌碼回補（backfill_chips()：TWSE三大法人/融資融券/外資持股%合併）失敗時，
    要附進warnings——這是margin_alerts的上游資料源，資料沒進去時通知不該顯示
    「資料完整性：正常」。2026-09-02改版：原本institutional/margin/foreign_holdings
    (TWSE)是各自獨立的單日抓取+fallback，各自有獨立的warning訊息；現在三個都併進
    backfill_chips()一次呼叫，失敗時是一個統一的警告訊息。"""
    import pandas as pd

    monkeypatch.setattr(main, "import_csv_prices", lambda **kwargs: 0)
    monkeypatch.setattr(main, "import_sector_stocks", lambda: None)

    def _boom(*args, **kwargs):
        raise RuntimeError("回補炸了")

    monkeypatch.setattr(main, "backfill_chips", _boom)
    monkeypatch.setattr(main, "init_db", lambda: None)
    monkeypatch.setattr(main, "fetch_institutional_tpex", lambda *a, **k: pd.DataFrame())
    monkeypatch.setattr(main, "fetch_margin_all_tpex", lambda *a, **k: pd.DataFrame())
    monkeypatch.setattr(main, "fetch_foreign_holding_tpex", lambda *a, **k: pd.DataFrame())
    warnings: list = []

    _update_chips_db(date(2026, 8, 26), ["2330"], warnings=warnings)

    assert "籌碼資料（TWSE 三大法人/融資融券/外資持股%）回補失敗" in warnings


def test_update_chips_db_warnings_stays_none_safe_when_not_passed(monkeypatch):
    """既有呼叫端不傳 warnings 時（None）要維持原行為，不能因為新參數而炸掉。"""
    import pandas as pd

    monkeypatch.setattr(main, "import_csv_prices", lambda **kwargs: 0)
    monkeypatch.setattr(main, "import_sector_stocks", lambda: None)
    _stub_all_chips_fetches(monkeypatch, pd.DataFrame())

    _update_chips_db(date(2026, 8, 26), [])  # 不傳 warnings，僅確認不 raise TypeError


def test_update_shareholder_db_skips_when_realtime(monkeypatch):
    """2026-09-07需求：集保回補只在收盤模式跑，盤中每15分鐘一次的節奏跑不起單週
    20-30分鐘的回補——realtime=True時完全不該呼叫_backfill_shareholder()。"""
    calls = []
    monkeypatch.setattr(main, "_backfill_shareholder", lambda **k: calls.append(k))

    _update_shareholder_db(realtime=True)

    assert calls == []


def test_update_shareholder_db_calls_backfill_when_not_realtime(monkeypatch):
    calls = []
    monkeypatch.setattr(main, "_backfill_shareholder", lambda **k: calls.append(k))

    _update_shareholder_db(realtime=False)

    assert calls == [{"weeks": 4}]


def test_update_shareholder_db_appends_failure_to_warnings(monkeypatch):
    def _boom(**k):
        raise RuntimeError("集保回補炸了")

    monkeypatch.setattr(main, "_backfill_shareholder", _boom)
    warnings: list = []

    _update_shareholder_db(realtime=False, warnings=warnings)

    assert "集保大戶資料回補失敗" in warnings


def test_update_shareholder_db_warnings_stays_none_safe_when_not_passed(monkeypatch):
    monkeypatch.setattr(main, "_backfill_shareholder", lambda **k: None)

    _update_shareholder_db(realtime=False)  # 不傳warnings，僅確認不raise TypeError


def test_update_fundamentals_db_skips_when_realtime(monkeypatch):
    calls = []
    monkeypatch.setattr(main, "_update_fundamentals", lambda: calls.append(1))

    _update_fundamentals_db(realtime=True)

    assert calls == []


def test_update_fundamentals_db_calls_update_when_not_realtime(monkeypatch):
    calls = []
    monkeypatch.setattr(main, "_update_fundamentals", lambda: calls.append(1))

    _update_fundamentals_db(realtime=False)

    assert calls == [1]


def test_update_fundamentals_db_appends_failure_to_warnings(monkeypatch):
    def _boom():
        raise RuntimeError("基本面更新炸了")

    monkeypatch.setattr(main, "_update_fundamentals", _boom)
    warnings: list = []

    _update_fundamentals_db(realtime=False, warnings=warnings)

    assert "官方基本面（月營收/季報）更新失敗" in warnings


def _insider_env(monkeypatch, have: int, universe: int = 100, boom: bool = False):
    """_insider_missing_ids 回傳（缺的股號, 已有檔數）；記錄 _update_insider_holdings 被叫的參數。"""
    def fake_missing(month):
        if boom:
            raise RuntimeError("DB locked")
        return [f"{i:04d}" for i in range(have, universe)], have
    monkeypatch.setattr(main, "_insider_missing_ids", fake_missing)
    calls = []
    monkeypatch.setattr(main, "_update_insider_holdings", lambda ids=None, month=None: calls.append((ids, month)))
    return calls


def test_update_insider_holdings_db_skips_when_realtime(monkeypatch):
    calls = _insider_env(monkeypatch, have=0)
    _update_insider_holdings_db(realtime=True)
    assert calls == []


def test_insider_skips_when_target_month_complete(monkeypatch):
    """該到齊的月份有股票池 90% 以上就不跑（逐股查詢 17～38 分鐘）。"""
    calls = _insider_env(monkeypatch, have=90)
    _update_insider_holdings_db(realtime=False, today=date(2026, 12, 20))
    assert calls == []


def test_insider_fills_only_missing_stocks_of_target_month(monkeypatch):
    """2026-11 初只有 17 家先報 10 月，舊 gate 看 MAX(report_date) 就當成抓完了；現在不到 90% 就補缺的。"""
    calls = _insider_env(monkeypatch, have=17)
    _update_insider_holdings_db(realtime=False, today=date(2026, 12, 1))
    assert len(calls) == 1
    ids, month = calls[0]
    assert month == date(2026, 10, 1) and len(ids) == 83 and "0000" not in ids


def test_insider_force_fills_even_when_complete(monkeypatch):
    calls = _insider_env(monkeypatch, have=95)
    _update_insider_holdings_db(realtime=False, today=date(2026, 12, 20), force=True)
    assert calls and calls[0][1] == date(2026, 11, 1) and len(calls[0][0]) == 5


def test_insider_check_failure_fetches_universe_capped(monkeypatch, tmp_path):
    calls = _insider_env(monkeypatch, have=0, boom=True)
    uni = tmp_path / "u.csv"
    uni.write_text("stock_id" + chr(10) + chr(10).join(f"{i:04d}" for i in range(1000)), encoding="utf-8")
    monkeypatch.setattr(main, "UNIVERSE_PATH", uni)
    _update_insider_holdings_db(realtime=False, today=date(2026, 12, 20))
    ids, month = calls[0]
    assert month == date(2026, 11, 1) and ids[0] == "0000" and len(ids) == 400


def test_insider_scheduled_run_capped_but_manual_not(monkeypatch):
    """排程每輪最多 400 檔（實測每檔 4.5 秒，補 1024 檔要 77 分鐘會超過收盤上限）；手動 force 一次補完（Debugger 2026-12-01）。"""
    calls = _insider_env(monkeypatch, have=17, universe=1041)
    _update_insider_holdings_db(realtime=False, today=date(2026, 12, 1))
    assert len(calls[-1][0]) == 400 and calls[-1][0][0] == "0017"
    _update_insider_holdings_db(realtime=False, today=date(2026, 12, 1), force=True)
    assert len(calls[-1][0]) == 1024


def test_update_insider_holdings_saves_every_batch(monkeypatch):
    """每 100 檔存一次：逾時被砍也保留已抓的（Debugger 2026-12-01：原本全部抓完才 save）。"""
    import scrapers.insider_holdings as ih
    fetched, saved = [], []
    monkeypatch.setattr(main, "init_db", lambda: None)
    monkeypatch.setattr(ih, "fetch_insider_holdings_monthly",
                        lambda ids, delay=1.0, month=None: ([{"stock_id": i} for i in ids], fetched.append(len(ids)) or []))
    monkeypatch.setattr(ih, "save_to_db", lambda rows, db_path=None: saved.append(len(rows)) or len(rows))
    main._update_insider_holdings([f"{i:04d}" for i in range(250)], date(2026, 10, 1))
    assert fetched == [100, 100, 50] and saved == [100, 100, 50]


def test_update_insider_holdings_db_appends_failure_to_warnings(monkeypatch):
    _insider_env(monkeypatch, have=0)

    def _boom(ids=None, month=None):
        raise RuntimeError("董監持股炸了")

    monkeypatch.setattr(main, "_update_insider_holdings", _boom)
    warnings: list = []

    _update_insider_holdings_db(realtime=False, warnings=warnings, today=date(2026, 12, 20))

    assert "董監持股更新失敗" in warnings


def test_quote_trade_date_takes_most_common_quote_date():
    """休市日即時源回的是前一交易日報價：用報價自己標的日期判斷，避免寫成休市日的複本。"""
    import pandas as pd
    from main import _quote_trade_date
    df = pd.DataFrame({"stock_id": ["2330", "2317", "6488"], "quote_date": ["20260924", "20260924", "20260923"]})
    assert _quote_trade_date(df) == date(2026, 9, 24)


def test_quote_trade_date_none_when_no_usable_date():
    """沒有 quote_date 欄、或欄位是空字串時回 None：呼叫端不寫入。"""
    import pandas as pd
    from main import _quote_trade_date
    assert _quote_trade_date(None) is None
    assert _quote_trade_date(pd.DataFrame({"stock_id": ["2330"], "close": [1.0]})) is None
    assert _quote_trade_date(pd.DataFrame({"stock_id": ["2330"], "quote_date": [""]})) is None


def test_run_decides_market_day_only_from_quote_date():
    """2026-12-28 17:00：2330 平盤（2120），整輪收盤被退回 12/24。是不是今天的行情只看日期，不從股價推測。"""
    source = inspect.getsource(run)
    assert "new_close" not in source and "old_close" not in source and "prev_csv" not in source
    assert "if quote_day is None and prices_df is not None and not prices_df.empty:" in source


def test_run_skips_price_write_when_quote_date_differs():
    """run() 寫行情前要先比對報價日期；端對端成本高，同既有做法用原始碼鎖定這道防呆。"""
    source = inspect.getsource(run)
    assert "_quote_trade_date(prices_df)" in source
    assert "quote_day != trade_date" in source


def test_backtest_recommend_cli_wires_all_strategies():
    """--backtest-recommend 要把載入→特徵→所有策略→交易→報告→案例庫指標串起來（端對端要真 DB，改用原始碼檢查）。"""
    from main import backtest_recommend_cli
    src = inspect.getsource(backtest_recommend_cli)
    for name in ("load_panel", "add_price_features", "add_chip_features", "ALL_STRATEGIES",
                 "run_trades", "report", "winner_episodes", "catch_rate", "blowup_rate", "case_hits"):
        assert name in src


def test_backtest_recommend_cli_has_warmup_and_filters_signals_from_start():
    """hi90 需要 90 天回看：要往前多載預熱期，訊號只取 start 之後（Debugger 2026-10-24 🟡1）。"""
    from main import backtest_recommend_cli
    src = inspect.getsource(backtest_recommend_cli)
    assert "warmup_start" in src and 'sig["date"] >= pd.Timestamp(start)' in src


def test_build_run_summary_includes_recommend_only_in_close_mode():
    started = datetime(2026, 10, 22, 15, 0, 0)
    finished = datetime(2026, 10, 22, 15, 5, 0)
    rec = {"trade_date": "2026-10-22", "new": [], "header": {}, "active": [], "invalid": []}
    common = dict(trade_date=date(2026, 10, 22), market_regime=None, flow_watch=[],
                  html_updated=True, git_pushed=True, started_at=started, finished_at=finished, warnings=[])
    assert _build_run_summary(realtime=False, recommend=rec, **common)["recommend"]["trade_date"] == "2026-10-22"
    assert "recommend" not in _build_run_summary(realtime=True, recommend=rec, **common)


def test_close_run_does_not_publish_recommend():
    """收盤 15:00 當天籌碼還沒公布 → 推薦改由 publish_recommend 在資料到齊後發布（2026-10-27 Cody：時間一定要對齊）。"""
    source = inspect.getsource(run)
    assert "run_daily(" not in source and "generate_recommend_html(" not in source


def test_repair_ex_rights_cli_skips_when_events_unavailable_and_reimports_after_repair(monkeypatch):
    import main as m
    import scrapers.official_prices as op
    import scrapers.twse_events as te
    import screener.database as db
    calls = []
    monkeypatch.setattr(te, "update_events", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("被擋")))
    monkeypatch.setattr(op, "repair_event_changes", lambda refs: calls.append("repair") or {"files": 1, "rows": 2})
    m.repair_ex_rights_cli()
    assert calls == []                                   # 拿不到參考價就不修
    monkeypatch.setattr(te, "update_events", lambda *a, **k: None)
    monkeypatch.setattr(te, "load_event_refs", lambda: {("2021-10-08", "2364"): 24.01})
    monkeypatch.setattr(m, "init_db", lambda: None)
    monkeypatch.setattr(db, "reimport_db", lambda: calls.append("reimport") or 10)
    monkeypatch.setattr(m, "_repair_price_outliers", lambda: calls.append("outliers"))
    m.repair_ex_rights_cli()
    assert calls == ["repair", "reimport", "outliers"]


def test_backfill_official_cli_passes_event_refs():
    import inspect
    from main import backfill_official_cli
    src = inspect.getsource(backfill_official_cli)
    assert "_refresh_twse_events(start)" in src and "event_refs=load_event_refs()" in src


def _publish_env(monkeypatch, tmp_path, prev, waiting=(), sh_asof="2026-10-16", day="2026-10-23"):
    import recommend.publish as pub
    import main as m
    path = tmp_path / "recommend_payload.json"
    if prev is not None:
        path.write_text(json.dumps(prev, ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(m, "RECOMMEND_PAYLOAD_PATH", path)
    calls = []
    monkeypatch.setattr(m, "_update_chips_db", lambda d, ids, warnings=None: calls.append("chips"))
    monkeypatch.setattr(m, "_backfill_shareholder", lambda weeks=4: calls.append("shareholder"))
    monkeypatch.setattr(m, "_refresh_twse_events", lambda start: True)
    monkeypatch.setattr(m, "_ensure_official_close", lambda day: True)
    monkeypatch.setattr(m, "generate_recommend_html", lambda p: calls.append("html"))
    monkeypatch.setattr(m, "generate_report_html", lambda r: None)   # 不能寫真的 docs/report.html（2026-12-09 Debugger 🔴）
    monkeypatch.setattr(m, "_push_html", lambda d, failures=None: calls.append(("push", d.isoformat())) or True)
    monkeypatch.setattr(m, "_taiex_vs_ma20", lambda d, hist=None: {"taiex_above_ma20": False, "taiex_ma20_gap": -0.039})
    monkeypatch.setattr(m, "_taiex_history", lambda d: [{"date": d.isoformat(), "close": 100.0}])   # 有訊號日、不足 60 筆不擋
    monkeypatch.setattr(m, "_sync_weekly", lambda push, failures=None: None)
    monkeypatch.setattr(m, "_save_futures_snapshot", lambda: None)
    monkeypatch.setattr(m, "_index_rows", lambda d: [])
    monkeypatch.setattr(m, "_build_weekly", lambda d, p, final=False: None)
    monkeypatch.setattr(m, "_latest_weekly_date", lambda d: None)
    monkeypatch.setattr(m, "_publish_stock_chips", lambda push, failures=None: False)
    monkeypatch.setattr(m, "_rebuild_chips_page", lambda day: calls.append(("chips_page", day.isoformat())) or True)
    monkeypatch.setattr(pub, "latest_price_date", lambda: date.fromisoformat(day))
    monkeypatch.setattr(pub, "missing_inputs", lambda d, f: list(waiting))
    monkeypatch.setattr(pub, "shareholder_asof", lambda d: sh_asof)
    return m, path, calls


def _prev_payload(**kw):
    card = {"stock_id": "6213", "stock_name": "聯茂"}
    return {"trade_date": "2026-10-23", "shareholder_date": "2026-10-16", "inputs_complete": True,
            "new": [{"sector": "銅箔基板", "count": 1, "cards": [card]}], **kw}


def _fake_run_daily(monkeypatch, days, prev_cards, new_ids=("6213", "6672"), withdrawn=()):
    import recommend.daily as rd
    payload = {"trade_date": "2026-10-23", "shareholder_date": "2026-10-16", "header": {}, "active": [], "invalid": [],
               "new": [{"sector": "銅箔基板", "count": len(new_ids), "cards": [{"stock_id": s} for s in new_ids]}],
               "withdrawn": list(withdrawn)}
    monkeypatch.setattr(rd, "run_daily", lambda day=None, prev_new=None, paused_dates=frozenset():
                        days.append(day) or prev_cards.append(prev_new)
                        or dict(payload))


def test_taiex_ma60_needs_sixty_days(monkeypatch):
    from datetime import date
    import main as m
    rows = [{"date": f"2026-{i:03d}", "close": 100.0} for i in range(59)] + [{"date": "2026-10-30", "close": 90.0}]
    monkeypatch.setattr(m, "fetch_taiex_history", lambda d, months: rows)
    out = m._taiex_vs_ma20(date(2026, 10, 30))
    assert out["taiex_above_ma60"] is False and round(out["taiex_ma60_gap"], 4) == round(90 / 99.8333 - 1, 4)
    monkeypatch.setattr(m, "fetch_taiex_history", lambda d, months: rows[1:])
    out = m._taiex_vs_ma20(date(2026, 10, 30))
    assert out["taiex_above_ma60"] is None and out["taiex_above_ma20"] is False


def test_taiex_ma60_available_early_month_after_lunar_new_year(monkeypatch):
    from datetime import date, timedelta
    import main as m
    from scrapers.taiex import _month_start_offset
    closed = {date(2025, 1, 1), date(2025, 2, 28), date(2025, 4, 3), date(2025, 4, 4)}
    closed |= {date(2025, 1, 23) + timedelta(i) for i in range(9)}              # 農曆年

    def fake_history(end, months):                                              # 跟真的一樣以日曆月為單位
        d, rows = _month_start_offset(end, months - 1), []
        while d <= end:
            if d.weekday() < 5 and d not in closed:
                rows.append({"date": d.isoformat(), "close": 100.0})
            d += timedelta(1)
        rows[-1]["close"] = 80.0
        return rows

    monkeypatch.setattr(m, "fetch_taiex_history", fake_history)
    assert m._taiex_vs_ma20(date(2025, 4, 8))["taiex_above_ma60"] is False


def test_publish_waits_until_inputs_complete(monkeypatch, tmp_path):
    m, path, calls = _publish_env(monkeypatch, tmp_path, None, waiting=["上市三大法人", "集保"])
    monkeypatch.setattr("recommend.publish.past_deadline", lambda *a: False)     # 訊號日是固定舊日期，不然會走暫定發布
    out = m.publish_recommend(summary_path=str(tmp_path / "s.json"))
    assert out["updated"] is False and out["waiting"] == ["上市三大法人", "集保"]
    assert calls == ["chips", "shareholder"] and not path.exists()
    assert json.loads((tmp_path / "s.json").read_text(encoding="utf-8"))["mode"] == "publish"


def test_publish_never_uses_intraday_prices_even_after_deadline(monkeypatch, tmp_path):
    """收盤那輪沒跑成、官方收盤也補不到：過了發布期限一樣不發（11/30、12/01 用了 14:59 的報價）。"""
    m, path, calls = _publish_env(monkeypatch, tmp_path, None)
    monkeypatch.setattr("recommend.publish.past_deadline", lambda *a: True)
    monkeypatch.setattr(m, "_ensure_official_close", lambda day: False)
    monkeypatch.setattr(m, "_publish_stock_chips", lambda push, failures=None: calls.append("stock_chips"))
    out = m.publish_recommend()
    assert out["updated"] is False and out["waiting"] == ["官方收盤"]
    assert calls == ["chips", "shareholder"] and not path.exists()


def test_publish_first_time_for_new_signal_day(monkeypatch, tmp_path):
    days, prev_cards = [], []
    m, path, calls = _publish_env(monkeypatch, tmp_path, _prev_payload(trade_date="2026-10-22"))   # 前一天的版本
    _fake_run_daily(monkeypatch, days, prev_cards)
    out = m.publish_recommend()
    assert out["updated"] and out["first"] and out["added"] == [] and days == ["2026-10-23"] and prev_cards == [None]
    saved = json.loads(path.read_text(encoding="utf-8"))
    assert saved["inputs_complete"] is True and saved["taiex_above_ma20"] is False and saved["taiex_ma20_gap"] == -0.039
    assert calls == ["chips", "shareholder", "html", ("push", "2026-10-23")]


def test_publish_reports_push_failure_for_telegram(monkeypatch, tmp_path):
    """2026-11-04 Debugger 🟡2：preopen 推不上去也要進 summary 的 push_failed（11/03 出事的就是 preopen）。"""
    days, prev_cards = [], []
    m, path, calls = _publish_env(monkeypatch, tmp_path, _prev_payload(trade_date="2026-10-22"))
    _fake_run_daily(monkeypatch, days, prev_cards)
    monkeypatch.setattr(m, "_push_html", lambda d, failures=None: failures.append("逾時") or False)
    monkeypatch.setattr(m, "_sync_weekly",
                        lambda push, failures=None: failures.append("週報逾時") or None)
    out = m.publish_recommend(summary_path=str(tmp_path / "s.json"))
    assert out["git_pushed"] is False and out["push_failed"] == "逾時、週報逾時"
    assert json.loads((tmp_path / "s.json").read_text(encoding="utf-8"))["push_failed"] == "逾時、週報逾時"


def test_publish_skips_when_already_published_with_complete_inputs(monkeypatch, tmp_path):
    m, path, calls = _publish_env(monkeypatch, tmp_path, _prev_payload())
    assert m.publish_recommend()["updated"] is False and calls == ["chips", "shareholder"]


def test_publish_reruns_old_close_version_and_reports_added_withdrawn(monkeypatch, tmp_path):
    """舊版收盤推薦（沒有 inputs_complete，籌碼晚一天）或集保更新 → 同一訊號日重跑，比對新增／撤回。
    舊版 → first=True（Cody 沒看過完整版，發完整訊息，2026-10-27）；集保更新 → first=False（只發差異）。"""
    days, prev_cards = [], []
    withdrawn = [{"stock_id": "3537", "reason": "法人…"}]
    m, path, calls = _publish_env(monkeypatch, tmp_path, _prev_payload(inputs_complete=None))
    _fake_run_daily(monkeypatch, days, prev_cards, withdrawn=withdrawn)
    out = m.publish_recommend()
    assert out["updated"] and out["first"] and out["added"] == ["6672"] and out["withdrawn"] == withdrawn
    assert prev_cards == [[{"stock_id": "6213", "stock_name": "聯茂"}]]
    m2, _, _ = _publish_env(monkeypatch, tmp_path, _prev_payload(), sh_asof="2026-10-23")      # 集保更新
    _fake_run_daily(monkeypatch, days, prev_cards)
    out2 = m2.publish_recommend()
    assert out2["updated"] and not out2["first"]


def test_fundamentals_fetched_once_per_day(monkeypatch, tmp_path):
    """同一天手動重跑 main.py 不再重抓月營收／季報（2026-10-27 Cody）；失敗不寫戳記，下次會重試。"""
    import main as m
    stamp = tmp_path / "fundamentals_last_update.txt"
    monkeypatch.setattr(m, "FUNDAMENTALS_STAMP_PATH", stamp)
    calls = []
    monkeypatch.setattr(m, "_update_fundamentals", lambda: calls.append(1))
    m._update_fundamentals_db(False)
    m._update_fundamentals_db(False)
    assert calls == [1] and stamp.read_text(encoding="utf-8") == date.today().isoformat()
    stamp.write_text("2000-01-01", encoding="utf-8")       # 昨天以前抓的 → 今天要再抓
    m._update_fundamentals_db(False)
    assert calls == [1, 1]
    m._update_fundamentals_db(True)                        # 盤中不抓
    assert calls == [1, 1]


def test_fundamentals_failure_does_not_write_stamp(monkeypatch, tmp_path):
    import main as m
    stamp = tmp_path / "s.txt"
    monkeypatch.setattr(m, "FUNDAMENTALS_STAMP_PATH", stamp)
    monkeypatch.setattr(m, "_update_fundamentals", lambda: (_ for _ in ()).throw(RuntimeError("API 掛了")))
    warnings = []
    m._update_fundamentals_db(False, warnings=warnings)
    assert not stamp.exists() and warnings == ["官方基本面（月營收/季報）更新失敗"]


def test_rerun_of_past_trading_day_uses_saved_close_csv_for_pages():
    """2026-10-30 00:49：盤前重跑時 mis 逾時只拿到 560／1,035 檔 → 族群績效頁一半「無行情」被推上網站。
    報價日期 ≠ 今天時改讀當天已存的完整收盤檔產頁。"""
    source = inspect.getsource(run)
    guard = source[source.index("_quote_trade_date(prices_df)"):]
    block = guard[:guard.index("stale_quotes: dict = {}")]
    assert 'saved_csv = Path(f"data/daily_prices/{trade_date.isoformat()}.csv")' in block
    assert "prices_df = pd.read_csv(saved_csv" in block


def test_push_html_adds_stock_chips_dir_when_present(monkeypatch, tmp_path):
    """個股籌碼 JSON（docs/stocks/）要跟頁面一起 commit（2026-11-30）。"""
    (tmp_path / "docs" / "stocks").mkdir(parents=True)
    monkeypatch.chdir(tmp_path)
    calls = []

    def fake_run(cmd, *args, **kwargs):
        calls.append(cmd)
        return _FakeCompletedProcess(returncode=0)

    monkeypatch.setattr("main.subprocess.run", fake_run)
    monkeypatch.setattr("main.run_tree", fake_run)
    _push_html(date(2026, 11, 30))
    add = next(c for c in calls if c[:2] == ["git", "add"])
    assert "docs/stocks" in add


def test_publish_stock_chips_swallows_errors(monkeypatch):
    import export.stock_chips_data as scd
    import main

    def boom(**kwargs):
        raise RuntimeError("DB locked")

    monkeypatch.setattr(scd, "publish", boom)
    assert main._publish_stock_chips(push=True) is False


def test_publish_stock_chips_pushes_only_when_written(monkeypatch):
    import export.stock_chips_data as scd
    import main

    pushed = []
    monkeypatch.setattr(main, "_push_html", lambda d, f=None: pushed.append(d) or True)
    monkeypatch.setattr(scd, "publish", lambda **k: False)
    assert main._publish_stock_chips(push=True) is False and pushed == []
    monkeypatch.setattr(scd, "publish", lambda **k: True)
    assert main._publish_stock_chips(push=True) is True and len(pushed) == 1
    assert main._publish_stock_chips(push=False) is True and len(pushed) == 1


def test_publish_stock_chips_in_tests_never_touches_real_files(tmp_path):
    """conftest 把 publish() 的預設 DB／輸出導到 tmp：沒有 DB → 例外被吞、回 False、不寫任何檔。"""
    import export.stock_chips_data as scd
    import main
    from pathlib import Path
    assert main._publish_stock_chips(push=False) is False
    assert not Path(scd.OUT_DIR).exists()


def test_run_only_publishes_stock_chips_outside_realtime():
    """盤中（realtime）不產個股籌碼 JSON（2026-11-30 Debugger 🟡：沒有測試）。"""
    import re
    src = inspect.getsource(run)
    # 2026-12-07：同一個 if 裡先補強勢股分點（_update_branch_ranges），個股籌碼 JSON 才帶得到
    assert re.search(r"if not realtime:\s*if prices_are_new:\s*_check_close_quality\(trade_date, set\(unique_ids\), _run_warnings\)\s*_update_branch_ranges\(realtime, fresh_after=fresh_after, warnings=_run_warnings\)[^\n]*\n"
                     r"\s*_update_emerging_db\(trade_date, _run_warnings\)[^\n]*\n\s*_publish_stock_chips\(push=False, scan_day=trade_date, index=taiex\)",
                     src)


def test_close_run_refreshes_events_before_rolling_returns():
    """今天生效的減資、分割要先進事件表，近 N 日漲跌才不會當成大跌（2026-12-30）。"""
    src = inspect.getsource(run)
    assert 0 < src.index("_refresh_twse_events(") < src.index("get_rolling_returns(")


def _stock_chips_calls(monkeypatch, m):
    calls = []
    monkeypatch.setattr(m, "_publish_stock_chips", lambda push, failures=None: calls.append(push) or False)
    return calls


def test_publish_recommend_skips_stock_chips_while_waiting(monkeypatch, tmp_path):
    """推薦發布那幾輪：籌碼還沒到齊、也還沒過期限就不重產個股籌碼 JSON（2026-12-01 Cody：一晚約一次，控制 git 增長）。"""
    m, path, calls = _publish_env(monkeypatch, tmp_path, None, waiting=["上市三大法人"])
    monkeypatch.setattr("recommend.publish.past_deadline", lambda *a: False)
    chips = _stock_chips_calls(monkeypatch, m)
    m.publish_recommend()
    assert chips == []


def test_publish_recommend_builds_stock_chips_when_ready_or_past_deadline(monkeypatch, tmp_path):
    m, path, calls = _publish_env(monkeypatch, tmp_path, _prev_payload(), waiting=["集保"])
    monkeypatch.setattr("recommend.publish.past_deadline", lambda *a: True)        # 過期限：用已到資料產
    chips = _stock_chips_calls(monkeypatch, m)
    monkeypatch.setattr(m, "_run_and_publish", lambda *a, **k: {"mode": "publish", "updated": True})
    m.publish_recommend()
    assert chips == [False]                      # 先不 push，等籌碼分析頁一起
    m, path, calls = _publish_env(monkeypatch, tmp_path, _prev_payload())          # 全部到齊
    chips = _stock_chips_calls(monkeypatch, m)
    m.publish_recommend()
    assert chips == [False]


def test_publish_recommend_rebuilds_chips_page_only_when_chips_data_changed(monkeypatch, tmp_path):
    """當晚籌碼到齊、個股籌碼 JSON 真的重寫了，才重產 chips.html，兩樣一起 push 一次（2026-12-01 Cody）。"""
    m, path, calls = _publish_env(monkeypatch, tmp_path, _prev_payload())
    monkeypatch.setattr(m, "_publish_stock_chips", lambda push, failures=None: True)
    m.publish_recommend()
    assert ("chips_page", "2026-10-23") in calls
    assert calls.index(("chips_page", "2026-10-23")) < calls.index(("push", date.today().isoformat()))
    m, path, calls = _publish_env(monkeypatch, tmp_path, _prev_payload())          # JSON 沒變（同一批資料）
    m.publish_recommend()
    assert not [c for c in calls if isinstance(c, tuple) and c[0] in ("chips_page", "push")]


def _quotes(ids, time="10:20:00"):
    import pandas as pd
    return pd.DataFrame({"stock_id": ids, "close": [100.0] * len(ids), "change_pct": [1.0] * len(ids),
                         "time": [time] * len(ids), "quote_date": ["20261203"] * len(ids)})


def test_carry_forward_keeps_previous_round_quotes(tmp_path):
    """盤中這輪沒抓到的股票沿用今天前一輪報價（2026-12-03 Cody）：12/02 每輪只抓到幾十到幾百檔、又每輪覆蓋行情檔。"""
    saved = tmp_path / "2026-12-03.csv"
    _quotes(["2382", "3231", "2330"], time="10:10:00").to_csv(saved, index=False)
    merged, carried = main._carry_forward_quotes(_quotes(["2330"]), saved)
    assert sorted(merged["stock_id"]) == ["2330", "2382", "3231"]
    assert carried == {"2382": "10:10:00", "3231": "10:10:00"}
    assert merged.set_index("stock_id").loc["2330", "time"] == "10:20:00"      # 這輪有抓到的用新的


def test_carry_forward_label_uses_fetch_time_not_last_trade(tmp_path):
    """time 是 mis 最後成交時間：冷門股 09:22 抓到、最後成交 09:08，標籤要是 09:22（2026-12-03 Debugger 🟡1）。
    舊檔沒有 fetched_at 或空白退回 time。"""
    import pandas as pd
    saved = tmp_path / "2026-12-03.csv"
    prev = _quotes(["6542", "2382", "2330"], time="09:08:47")
    prev["fetched_at"] = ["09:21:58", None, "09:21:00"]
    prev.to_csv(saved, index=False)
    merged, carried = main._carry_forward_quotes(_quotes(["2330"]), saved)
    assert carried == {"6542": "09:21:58", "2382": "09:08:47"}
    assert merged.set_index("stock_id").loc["6542", "time"] == "09:08:47"   # time 欄照留最後成交時間


def test_carry_forward_whole_round_failed(tmp_path):
    saved = tmp_path / "2026-12-03.csv"
    _quotes(["2382", "2330"], time="10:10:00").to_csv(saved, index=False)
    import pandas as pd
    merged, carried = main._carry_forward_quotes(pd.DataFrame(), saved)
    assert sorted(merged["stock_id"]) == ["2330", "2382"] and len(carried) == 2


def test_carry_forward_noop_without_saved_file(tmp_path):
    df = _quotes(["2330"])
    merged, carried = main._carry_forward_quotes(df, tmp_path / "none.csv")
    assert merged is df and carried == {}


def test_run_carries_forward_only_in_realtime():
    import re
    src = inspect.getsource(run)
    assert re.search(r"if realtime and prices_are_new:\s*prices_df, stale_quotes = _carry_forward_quotes\(", src)


def test_publish_passes_taiex_below_ma60_days_to_run_daily(monkeypatch, tmp_path):
    """2026-12-08 Cody「go」：加權季線下的訊號日不推薦——publish 要把季線下日子交給 run_daily。"""
    import recommend.daily as rd
    m, path, calls = _publish_env(monkeypatch, tmp_path, _prev_payload(trade_date="2026-10-22"))
    rows = [{"date": f"2026-07-{i:02d}" if i < 32 else f"2026-08-{i - 31:02d}", "close": 100.0} for i in range(1, 60)]
    rows.append({"date": "2026-10-23", "close": 90.0})
    monkeypatch.setattr(m, "_taiex_history", lambda d: rows)
    seen = []
    monkeypatch.setattr(rd, "run_daily", lambda day=None, prev_new=None, paused_dates=frozenset():
                        seen.append(paused_dates) or {"trade_date": day, "header": {}, "active": [], "invalid": [], "new": []})
    m.publish_recommend()
    assert seen and "2026-10-23" in seen[0]


def test_taiex_has_day():
    import main as m
    assert m._taiex_has_day([{"date": "2026-10-23", "close": 1.0}], date(2026, 10, 23))
    assert not m._taiex_has_day([{"date": "2026-10-22", "close": 1.0}], date(2026, 10, 23))
    assert not m._taiex_has_day(None, date(2026, 10, 23)) and not m._taiex_has_day([], date(2026, 10, 23))


@pytest.mark.parametrize("hist", [None, [{"date": "2026-10-22", "close": 100.0}]])
def test_publish_waits_for_taiex_even_past_deadline(monkeypatch, tmp_path, hist):
    """鐵律 7（2026-12-08 Cody：沒有數據就等，不要拿舊的）：加權抓不到、或還沒有訊號日那天 → 這輪不發，
    過了發布期限也一樣；不沿用前一版判斷、不「不擋照發」。"""
    import recommend.daily as rd
    m, path, calls = _publish_env(monkeypatch, tmp_path, _prev_payload(trade_date="2026-10-22"))
    monkeypatch.setattr("recommend.publish.past_deadline", lambda *a: True)
    monkeypatch.setattr(m, "_taiex_history", lambda d: hist)
    ran = []
    monkeypatch.setattr(rd, "run_daily", lambda **kw: ran.append(kw) or {})
    before = path.read_text(encoding="utf-8")
    out = m.publish_recommend()
    assert ran == [] and out["updated"] is False and "加權指數" in out["waiting"]
    assert path.read_text(encoding="utf-8") == before                     # 前一版原封不動，沒有重發
