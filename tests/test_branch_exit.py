from datetime import date, timedelta

import pandas as pd

from processors import branch_exit as be


def _px(closes, vol=5000):
    d0 = date(2026, 5, 1)
    return pd.DataFrame({"date": [d0 + timedelta(days=i) for i in range(len(closes))],
                         "close": closes, "high": [c * 1.01 for c in closes], "low": [c * 0.99 for c in closes],
                         "volume": vol})


def _strong():
    # 100 天橫盤 100 → 低點 80 → 15 天漲到 161 → 拉回到 130；共 121 天（find_swing 至少要 120 天）
    return [100] * 100 + [90, 85, 80] + [80 + 5.4 * i for i in range(1, 16)] + [150, 140, 130]


def test_find_swing_strong_stock():
    s = be.find_swing(_px(_strong()))
    assert s is not None
    px = _px(_strong())
    assert s["low_date"] == px["date"][102] and s["high_date"] == px["date"][117]
    assert s["periods"]["base"] == (px["date"][83], px["date"][102])     # 低點前 20 個交易日（含低點）
    assert s["periods"]["rally"] == (px["date"][103], px["date"][117])
    assert s["periods"]["after"] == (px["date"][118], px["date"][120])
    assert s["up_days"] == 15 and round(s["gain"], 4) == round(161 * 1.01 / (80 * 0.99) - 1, 4)


def test_find_swing_rejects_weak_or_illiquid():
    assert be.find_swing(_px([100] * 130)) is None                       # 沒漲
    assert be.find_swing(_px(_strong()[-119:])) is None                  # 不到 120 天
    assert be.find_swing(_px(_strong(), vol=1)) is None                  # 成交值不到 3,000 萬
    still_high = _strong()[:-3] + [160, 161, 161]
    assert be.find_swing(_px(still_high)) is None                        # 沒拉回 10%


R = lambda side, rank, broker, b, s: {"side": side, "rank": rank, "broker": broker, "buy": b, "sell": s,  # noqa: E731
                                      "net": b - s}

BASE_7717 = [R("buy", 1, "第一金", 82, 2), R("buy", 4, "凱基-台北", 441, 413), R("buy", 8, "台灣摩根士丹利", 181, 166),
             R("sell", 1, "統一-敦南", 6, 105)]
RALLY_7717 = [R("buy", 1, "美商高盛", 1151, 481), R("buy", 2, "新加坡商瑞銀", 699, 307),
              R("buy", 3, "台灣摩根士丹利", 740, 361), R("buy", 12, "凱基-台北", 1169, 1121),
              R("sell", 1, "凱基-中港", 14, 163)]
AFTER_7717 = [R("buy", 1, "凱基-永和", 105, 2), R("sell", 1, "新加坡商瑞銀", 104, 280),
              R("sell", 3, "台灣摩根士丹利", 101, 203), R("sell", 5, "凱基-台北", 206, 281)]


def test_classify_7717():
    out = be.classify(BASE_7717, RALLY_7717, AFTER_7717)
    bottom = {r["broker"]: r for r in out["bottom"]}
    assert set(bottom) == {"台灣摩根士丹利", "凱基-台北"}               # 第一金只有底部買，不算
    assert bottom["凱基-台北"]["status"] == "離場"                       # 先前 28+48=76，賣 75
    assert bottom["台灣摩根士丹利"]["status"] == "減碼"                  # 15+379=394，賣 102
    pushers = {r["broker"]: r for r in out["pushers"]}
    assert pushers["新加坡商瑞銀"]["status"] == "減碼"                   # 392，賣 176
    assert pushers["美商高盛"]["status"] == "進出不大"                   # 拉回前 15 沒有它
    assert pushers["台灣摩根士丹利"]["also_bottom"] is True
    assert out["summary"] == {"bottom": {"離場": 1, "減碼": 1, "續抱": 0, "進出不大": 0},
                              "pushers": {"離場": 1, "減碼": 2, "續抱": 0, "進出不大": 1}}


def test_classify_holding_when_still_buying():
    out = be.classify([R("buy", 1, "A", 10, 0)], [R("buy", 1, "A", 20, 0)], [R("buy", 1, "A", 5, 0)])
    assert out["bottom"][0]["status"] == "續抱" and out["bottom"][0]["after"] == 5


def test_build_payload_ok_and_error():
    swing = be.find_swing(_px(_strong()))
    ok = be.build_payload(swing, {"base": BASE_7717, "rally": RALLY_7717, "after": AFTER_7717})
    assert ok["source"] == "富邦證券（非官方）" and "error" not in ok
    assert ok["periods"]["after"][1] == ok["asof"] and ok["up_days"] == 15
    assert ok["summary"]["bottom"]["離場"] == 1
    bad = be.build_payload(swing, {"base": BASE_7717, "rally": RALLY_7717, "after": None})
    assert bad["error"] == "分點資料暫時抓不到" and "bottom" not in bad


def test_branch_backtest_matches_report_for_complete_and_missing_ranges():
    swing = be.find_swing(_px(_strong()))
    for after in (AFTER_7717, None):
        payload = be.build_payload(swing, {"base": BASE_7717, "rally": RALLY_7717, "after": after})
        assert payload["backtest"] == be.BACKTEST
    result = be.BACKTEST
    assert result["date"] == "2026-12-13" and result["days"] == 20
    assert result["report"] == "research/2026-12-13-branch-exit-backtest.md"
    assert [(row["diff"], row["t"], row["grade"]) for row in result["rows"]] == [
        (-1.70, -3.32, "可信"), (-1.90, -2.78, "可信"), (-3.71, -2.94, "可信"),
        (-1.07, -1.19, "方向一致、沒證實"),
    ]
