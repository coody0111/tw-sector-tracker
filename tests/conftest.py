import socket
from pathlib import Path

import pytest

# ── 測試不准連外部網路（2026-12-09 harness：12/08 一支測試真的去抓 TWSE）。本機（127.0.0.1／localhost）照常。──
_LOCAL = {"127.0.0.1", "localhost", "::1", "0.0.0.0", None, ""}
_real_getaddrinfo, _real_connect = socket.getaddrinfo, socket.socket.connect


def _host(address):
    return address[0] if isinstance(address, tuple) else address


def _guard_getaddrinfo(host, *a, **k):
    if host not in _LOCAL:
        raise RuntimeError(f"測試不能連外部網路：{host}（請 patch 抓資料的函式）")
    return _real_getaddrinfo(host, *a, **k)


def _guard_connect(self, address):
    if _host(address) not in _LOCAL:
        raise RuntimeError(f"測試不能連外部網路：{address}（請 patch 抓資料的函式）")
    return _real_connect(self, address)


socket.getaddrinfo = _guard_getaddrinfo
socket.socket.connect = _guard_connect

# ── 測試不准改 repo 的 docs/（2026-12-09 Debugger 🔴：一支測試寫了真的 docs/report.html，在 master 跑會蓋掉正式網站） ──
_DOCS = Path(__file__).resolve().parent.parent / "docs"


def docs_snapshot(root: Path) -> dict:
    if not root.exists():
        return {}
    return {f.relative_to(root).as_posix(): (f.stat().st_size, f.stat().st_mtime_ns) for f in root.rglob("*") if f.is_file()}


def docs_changes(before: dict, after: dict) -> list:
    return sorted(k for k in set(before) | set(after) if before.get(k) != after.get(k))   # 新增、改動、刪除


# data/ 同理（2026-12-18：一支興櫃測試的預設路徑沒 patch 到，寫了真的 data/emerging_universe.csv；在 master 跑會蓋掉興櫃清單）。
# master 排程跑的時候本來就會寫 data/，有 scheduler.lock 就只提醒不擋
_DATA = _DOCS.parent / "data"
_SCHED_LOCK = _DOCS.parent / "logs" / "scheduler.lock"


def pytest_sessionstart(session):
    session.config._docs_before = docs_snapshot(_DOCS)
    session.config._data_before = docs_snapshot(_DATA)


def pytest_sessionfinish(session, exitstatus):
    changed = docs_changes(getattr(session.config, "_docs_before", {}), docs_snapshot(_DOCS))
    if changed:
        print("\n\n[docs 防護] 測試改了 repo 的 docs/（" + str(len(changed)) + " 個檔，請找出沒 patch 的產生器）："
              + "、".join(changed[:10]))
        session.exitstatus = 1
    changed = docs_changes(getattr(session.config, "_data_before", {}), docs_snapshot(_DATA))
    if changed:
        print("\n\n[data 防護] 測試改了 repo 的 data/（" + str(len(changed)) + " 個檔，請找出沒 patch 的路徑）："
              + "、".join(changed[:10]))
        if not _SCHED_LOCK.exists():
            session.exitstatus = 1



@pytest.fixture(autouse=True)
def _isolate_fundamentals_stamp(tmp_path, monkeypatch):
    """main._update_fundamentals_db 的「今天抓過」戳記一律寫到 tmp，不能寫進真的 data/
    （2026-10-27 Debugger：舊測試沒 patch，在 master 跑 pytest 會讓當天收盤跳過月營收／季報）。"""
    import main
    import recommend.data
    monkeypatch.setattr(main, "FUNDAMENTALS_STAMP_PATH", tmp_path / "fundamentals_last_update.txt")
    # 強勢股分點：publish_recommend／run() 會呼叫 _update_branch_ranges，不能寫真的 DB、連富邦（2026-12-07）
    monkeypatch.setattr(main, "BRANCH_DB_PATH", str(tmp_path / "no_branch_screener.db"))
    monkeypatch.setattr(main, "NIGONG_DB_PATH", str(tmp_path / "no_nigong_screener.db"))   # 逆轟持有追蹤（2026-12-09）
    # 加權指數：測試不能真的連 TWSE（2026-12-08 漏 patch 的測試真的去抓了）；要用的測試自己 patch fetch_taiex_history／_taiex_history
    def _no_taiex(*a, **k):
        raise RuntimeError("測試不能連 TWSE 抓加權指數，請 patch main.fetch_taiex_history 或 main._taiex_history")
    monkeypatch.setattr(main, "fetch_taiex_history", _no_taiex)
    # 盤中跑了幾輪：不能寫真的 logs/intraday_runs.json；預設今天已跑滿、收盤不發漏跑警告（要測的自己傳 path）
    import json as _json
    from datetime import date as _date
    import scripts.run_scheduled as _sr
    runs = tmp_path / "intraday_runs.json"
    runs.write_text(_json.dumps({"date": _date.today().isoformat(), "count": 99}), encoding="utf-8")
    monkeypatch.setattr(_sr, "_INTRADAY_RUNS_PATH", runs)
    # 還原價事件表：測試不能讀到真的 data/corporate_events.csv（要用的測試自己傳 events_path）
    monkeypatch.setattr(recommend.data, "EVENTS_PATH", str(tmp_path / "no_events.csv"))
    # 個股籌碼 JSON：沒給路徑的 publish() 一律讀 tmp 裡不存在的 DB、寫 tmp（2026-11-30 Debugger 🔴：
    # 測試會真的讀工作目錄的 data/screener.db，把一千多個 JSON 寫進 docs/stocks/）
    import export.stock_chips_data as stock_chips_data
    monkeypatch.setattr(stock_chips_data, "DB_PATH", str(tmp_path / "no_screener.db"))
    monkeypatch.setattr(stock_chips_data, "OUT_DIR", tmp_path / "stocks")
    # 頁首換新（_push_html 會呼叫）：不能改到工作目錄的 docs/（2026-12-05）
    import export.page_shell as page_shell
    monkeypatch.setattr(page_shell, "DOCS_DIR", tmp_path / "docs")
    # 興櫃（2026-12-18）：清單、DB、json 一律在 tmp
    import export.emerging_data as emerging_data
    import storage.emerging as emerging_store
    monkeypatch.setattr(emerging_store, "UNIVERSE_PATH", tmp_path / "no_emerging_universe.csv")
    monkeypatch.setattr(emerging_data, "DB_PATH", str(tmp_path / "no_screener.db"))
    monkeypatch.setattr(emerging_data, "OUT_DIR", tmp_path / "stocks")
    monkeypatch.setattr(main, "_EMERGING_DB_PATH", str(tmp_path / "no_emerging_screener.db"))
