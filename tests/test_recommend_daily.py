import pandas as pd

from recommend.daily import build_payload

import pytest

@pytest.fixture(autouse=True)
def _strategy_not_paused(monkeypatch):
    """這支測試的假資料沒有 3 個月歷史；突破策略暫停另外在 test_strategy_pause／test_recommend_daily 測。"""
    monkeypatch.setattr("recommend.daily.pause_status", lambda months: {"paused": False, "months": months})



class _FakeStrategy:
    name = "測試策略"

    def __init__(self, hits):
        self.hits = hits

    def scan(self, features):
        rows = [{"stock_id": sid, "date": d, "strategy": self.name, "type": "整理", "routes": "法人", "n_routes": 1}
                for sid, d in self.hits]
        return pd.DataFrame(rows, columns=["stock_id", "date", "strategy", "type", "routes", "n_routes"])


def _feat():
    d = pd.bdate_range("2026-01-01", periods=70)
    rows = []
    for sid, sector, tail in (("A", "銅箔基板", [100, 101, 102]), ("B", "散熱", [100, 90, 90]),
                              ("C", "銅箔基板", [100, 100, 100])):
        closes = [100.0] * 67 + [float(x) for x in tail]
        for dt, c in zip(d, closes):
            rows.append({"stock_id": sid, "stock_name": sid, "meta_sector": sector, "date": dt, "open": c, "close": c,
                         "change": 0.0, "volume": 1000.0, "limit_up": False, "liq": True,
                         "one_word": False})
    return pd.DataFrame(rows), d


def test_build_payload_splits_new_active_invalid(monkeypatch):
    f, d = _feat()
    strat = _FakeStrategy([("C", d[-1]), ("A", d[-3]), ("B", d[-3]), ("A", d[-10])])
    monkeypatch.setattr("recommend.daily.ALL_STRATEGIES", [strat])
    p = build_payload(f, d[-1])
    assert [(g["sector"], g["count"]) for g in p["new"]] == [("銅箔基板", 1)]
    assert [(c["stock_id"], c["day_n"]) for c in p["active"]] == [("A", 3)]
    assert [c["stock_id"] for c in p["invalid"]] == ["B"]           # 100 → 90 失效
    assert set(p["header"]) >= {"above_ma20_pct", "limit_up", "limit_down", "fail_rate"}
    assert [r["stock_id"] for r in p["leaders"]["stocks"]][0] == "A"   # 近 21 天漲最多
    assert p["new"][0]["cards"][0]["top21"] is True                     # C 也在前 20 名內
    assert "族群獨漲" in p["new"][0]["cards"][0]["alerts"]              # C 當天是銅箔基板唯一一檔


def test_solo_alert_only_when_sector_has_one_signal_that_day(monkeypatch):
    f, d = _feat()
    strat = _FakeStrategy([("A", d[-1]), ("C", d[-1]), ("B", d[-1])])   # 銅箔基板 2 檔、散熱 1 檔
    monkeypatch.setattr("recommend.daily.ALL_STRATEGIES", [strat])
    p = build_payload(f, d[-1])
    alerts = {c["stock_id"]: c["alerts"] for g in p["new"] + [{"cards": p["invalid"]}] for c in g["cards"]}
    assert "族群獨漲" not in alerts["A"] and "族群獨漲" not in alerts["C"]
    assert "族群獨漲" in alerts["B"]


def test_json_safe_turns_nan_and_numpy_into_json_values():
    import json
    import numpy as np
    from recommend.daily import json_safe
    out = json_safe({"a": float("nan"), "b": [np.float64(1.5), np.int64(2), np.bool_(True)], "c": "x"})
    assert out == {"a": None, "b": [1.5, 2, True], "c": "x"}
    json.dumps(out, allow_nan=False)


def test_strategy_pause_blocks_only_new_signals(monkeypatch):
    """暫停只擋暫停起那幾天的新訊號，之前已推薦的照樣出卡片（Debugger 12/22 🔴2）。"""
    f, d = _feat()
    strat = _FakeStrategy([("C", d[-1]), ("A", d[-3])])
    monkeypatch.setattr("recommend.daily.ALL_STRATEGIES", [strat])
    monkeypatch.setattr("recommend.daily.pause_status", lambda months: {"paused": True, "months": months})
    monkeypatch.setattr("recommend.strategy_pause.status", lambda months: {"paused": True, "months": months})
    monkeypatch.setattr("recommend.strategy_pause.PAUSE_START", d[-1].date().isoformat())
    p = build_payload(f, d[-1])
    assert p["new"] == [] and [c["stock_id"] for c in p["active"]] == ["A"]   # A 是暫停前推薦的，照樣顯示
    assert list(p["signals"]["stock_id"]) == ["A"]
    assert p["strategy_pause"]["paused"] is True and p["strategy_paused_n"] == 1   # 今天 C 被擋
    assert [m["month"] for m in p["strategy_pause"]["months"]] == ["2026-01", "2026-02", "2026-03"]
