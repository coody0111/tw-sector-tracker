"""④ 剛轉強分級。訊號日、交易日序號與前瞻報酬分開驗。"""

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import duckdb
import pandas as pd
import pytest

from recommend.sector_heat import _prepare
from research.chips_backtests import grade_turn as turn


def test_deduplicate_counts_market_days_from_last_kept_per_sector():
    # 跨月，有休市。第 10 日不算，也不得把冷卻期重設到第 20 日。
    days = pd.bdate_range("2026-01-20", periods=24).delete(3)
    events = pd.DataFrame([
        {"date": days[i], "session": i, "sector": sector}
        for i, sector in [(0, "甲"), (1, "乙"), (5, "甲"), (10, "甲"), (11, "甲"),
                          (11, "乙"), (12, "乙"), (21, "甲"), (22, "甲")]
    ])
    result = turn.deduplicate(events)
    assert list(zip(result["session"], result["sector"])) == [
        (0, "甲"), (1, "乙"), (11, "甲"), (12, "乙"), (22, "甲"),
    ]


def market():
    """第 25 日為 11/24。前 10 名均持平，另有低流動性族群只進報酬比較池。"""
    dates = pd.bdate_range(end="2026-11-24", periods=26).append(pd.bdate_range("2026-11-25", periods=20))
    rows = []
    for sector in ["甲", "小"] + [f"平{i}" for i in range(10)]:
        for member in range(5):
            for i, day in enumerate(dates):
                price, amount = 100., 10_000_000 if sector == "小" else 100_000_000
                if sector == "甲":
                    if i == 15:
                        price = 110.
                    if 21 <= i <= 25:
                        amount = 130_000_000
                    if i >= 25:
                        price = 105. if member < 3 else 99.
                    if i > 25:
                        price *= 1.06 if i <= 30 else 1.12 if i <= 35 else 1.04
                rows.append((f"{sector}{member}", day, sector, price, amount / (price * 1000)))
    return pd.DataFrame(rows, columns=["stock_id", "date", "meta_sector", "close", "volume"]).assign(
        foreign_net=0, trust_net=0, total_shares=1e7)


def test_registered_grid_and_signal_day_excess():
    groups = turn.trigger_rows(_prepare(market()))
    assert set(groups) == {(n, b, t) for n in (5, 10) for b in (.5, .6)
                           for t in (100_000_000, 50_000_000, 30_000_000)}
    # 甲從第 11 到第 1，恰好 3/5 上漲，成交值 +30%。t 本身的漲跌不計入報酬。
    for frame in groups.values():
        assert frame["sector"].tolist() == ["甲"]
        row = frame.iloc[0]
        assert row["date"] == pd.Timestamp("2026-11-24")
        assert row["session"] == 25
        assert row[5] == pytest.approx(.055)
        assert row[10] == pytest.approx(.11)  # 12% − (12% + 11 × 0%) / 12
        assert row[20] == pytest.approx(.04 * 11 / 12)


@pytest.mark.parametrize("defect", ["成交值缺日", "舊名次缺值", "成交值不足", "廣度不足", "流動性不足"])
def test_no_signal_if_one_condition_fails(defect):
    data = market()
    dates = sorted(data.date.unique())
    target = data.meta_sector.eq("甲")
    if defect == "成交值缺日":
        # 排在前 20 日基準窗的第一天，仍有足夠行情計算近 5 日漲幅。
        data.loc[target & data.date.eq(dates[1]), "volume"] = float("nan")
    elif defect == "舊名次缺值":
        data.loc[target & data.date.eq(dates[0]), "volume"] = float("nan")
    elif defect == "成交值不足":
        data.loc[target & data.date.eq(dates[25]), "volume"] *= .999
    elif defect == "廣度不足":
        data.loc[data.stock_id.eq("甲2") & data.date.eq(dates[25]), "close"] = 99.
        data.loc[target & data.date.eq(dates[25]), "volume"] *= 1.1
    else:
        data.loc[target, "volume"] *= .8
    result = turn.trigger_rows(_prepare(data))
    assert result[10, .6, 100_000_000].empty
    if defect == "流動性不足":
        assert result[10, .6, 50_000_000]["sector"].tolist() == ["甲"]


def test_sensitivity_can_trigger_without_primary():
    # 只保留 7 個持平族群。甲有 6 檔，3 漲 3 跌，中位數仍為正。
    data = market()
    data = data[data.meta_sector.isin(["甲", "小"] + [f"平{i}" for i in range(7)])]
    extra = data[data.stock_id == "甲4"].assign(stock_id="甲5")
    rows = turn.trigger_rows(_prepare(pd.concat([data, extra], ignore_index=True)))
    hits = {params for params, events in rows.items() if not events.empty}
    assert hits == {(5, .5, 100_000_000), (5, .5, 50_000_000), (5, .5, 30_000_000)}


def test_month_cluster_and_halves_use_each_signal_date():
    # 兩個月各 50 筆，月殘差和為 -0.5、0.5，群集 SE = sqrt(0.5) / 100。
    events = pd.DataFrame({"date": [pd.Timestamp("2026-01-30")] * 50 + [pd.Timestamp("2026-02-02")] * 50,
                           5: 0., 10: [.01] * 50 + [.03] * 50, 20: float("nan")})
    result = turn.summarize(events)
    assert result["10d"] == {"label": "可信", "n": 100, "mean": pytest.approx(.02),
                             "first_half_mean": pytest.approx(.01), "second_half_mean": pytest.approx(.03),
                             "t": pytest.approx(2 / .5**.5)}
    assert result["5d"]["label"] == "沒有證據"
    assert result["20d"]["label"] == "樣本太少"


def test_grade_uses_kept_signal_dates_and_drops_only_missing_horizon():
    events = pd.DataFrame([
        (0, "甲", .3, None, .1),
        (1, "甲", .2, .8, .2),
        (11, "甲", .1, -.1, None),
        (11, "乙", .1, .3, .3),
    ], columns=["session", "sector", 5, 10, 20])
    events["date"] = pd.bdate_range("2026-01-30", periods=12)[events.session]
    # 缺 10 日報酬仍是一次觸發，不把隔日的 .8 當成第一次。
    result = turn.summarize(turn.deduplicate(events))
    assert result["triggers"] == 3
    assert result["5d"]["n"] == 3
    assert result["5d"]["first_half_mean"] == pytest.approx(1 / 6)
    assert result["10d"]["n"] == 2
    assert result["10d"]["mean"] == pytest.approx(.1)
    assert result["10d"]["t"] is None
    assert result["10d"]["label"] == "樣本太少"
    assert result["20d"]["n"] == 2
    assert result["20d"]["mean"] == pytest.approx(.2)


def test_only_registered_ten_day_deduplicated_grade_is_primary():
    days = list(pd.bdate_range(end="2026-11-24", periods=61).append(pd.bdate_range("2026-11-25", periods=45)))
    # 11/24 在位置 60。排除 [40, 80]，不排除前後第 21 日，絕不縮短剩餘交易日曆。
    raw = pd.DataFrame([{"date": days[i], "session": i, "sector": "甲", 5: .05, 10: value, 20: .2}
                        for i, value in [(39, .01), (40, .02), (60, .03), (80, .04), (81, .05)]])
    groups = {(n, b, t): raw.iloc[0:0] for n in (5, 10) for b in (.5, .6)
              for t in (100_000_000, 50_000_000, 30_000_000)}
    groups[10, .6, 100_000_000] = raw
    groups[5, .5, 30_000_000] = raw.copy()
    groups[5, .5, 30_000_000][10] = .9
    report = turn.build_report(groups, days)
    assert report["tried"] == len(report["combinations"]) == 12
    assert report["exclusion"]["eligible_days"] == 41
    assert report["exclusion"]["date"] == "2026-11-24"
    assert report["exclusion"]["radius"] == 20
    assert report["vol_boost"] == .30
    assert report["cooldown"] == 10
    p = report["primary"]
    assert p["parameters"] == {"rank_jump": 10, "up_ratio": .6, "min_turnover": 100_000_000}
    assert p["horizon"] == 10
    assert p["grade"]["n"] == 3
    assert p["grade"]["mean"] == pytest.approx((.01 + .03 + .04) / 3)
    assert p["grade"]["first_half_mean"] == pytest.approx(.02)
    assert p["grade"]["second_half_mean"] == pytest.approx(.04)
    row = next(x for x in report["combinations"] if x["parameters"] == p["parameters"])
    assert p["grade"] == row["deduplicated"]["10d"]
    assert row["raw"]["10d"]["n"] == 5
    assert row["excluded_raw"]["10d"]["n"] == 2
    assert row["excluded_deduplicated"]["10d"]["mean"] == pytest.approx(.03)
    assert row["excluded_deduplicated"]["10d"]["n"] == 2


@pytest.fixture
def inputs(tmp_path):
    data = tmp_path / "input"
    data.mkdir()
    frame = market()
    frame["stock_name"] = frame.stock_id
    frame[["stock_id", "stock_name", "meta_sector"]].drop_duplicates().to_csv(
        data / "stock_universe.csv", index=False)
    # 訊號後遇事件，前瞻報酬仍須使用實際收盤價。
    (data / "corporate_events.csv").write_text(
        "stock_id,date,pre_close,ref\n甲0,2026-11-25,105,100\n", encoding="utf-8")
    with duckdb.connect(str(data / "screener.db")) as db:
        db.execute('CREATE TABLE daily_prices AS SELECT stock_id, date, close AS open, '
                   'close AS high, close AS low, close, volume, 0 AS change FROM frame')
        db.execute("CREATE TABLE institutional AS SELECT stock_id, date, foreign_net, trust_net FROM frame")
        db.execute("CREATE TABLE foreign_holdings AS SELECT stock_id, date, 10 AS foreign_pct FROM frame")
        db.execute("CREATE TABLE shareholder AS SELECT stock_id, date, 10 AS lv12_15_pct, total_shares FROM frame")
    return data


def test_read_only_connection_failure_never_retries(inputs, monkeypatch):
    opened = []

    def locked(path, **kwargs):
        opened.append((Path(path), kwargs.get("read_only")))
        raise duckdb.ConnectionException("locked")

    monkeypatch.setattr(duckdb, "connect", locked)
    with pytest.raises(duckdb.ConnectionException, match="locked"):
        turn.evaluate(inputs)
    assert opened == [(inputs / "screener.db", True)]


def test_no_unadjusted_or_fake_exclusion_report(inputs):
    events = inputs / "corporate_events.csv"
    events.rename(inputs / "absent.csv")
    with pytest.raises(FileNotFoundError, match="corporate_events.csv"):
        turn.evaluate(inputs)
    (inputs / "absent.csv").rename(events)
    with duckdb.connect(str(inputs / "screener.db")) as db:
        db.execute("DELETE FROM daily_prices WHERE date >= '2026-11-24'")
    with pytest.raises(ValueError, match="2026-11-24"):
        turn.evaluate(inputs)


def test_script_markdown_and_json_in_isolated_project(inputs, tmp_path):
    root = Path(turn.__file__).resolve().parents[2]
    scripts = tmp_path / "research" / "chips_backtests"
    scripts.mkdir(parents=True)
    for name in ("_paths.py", "grade_turn.py"):
        shutil.copyfile(root / "research" / "chips_backtests" / name, scripts / name)
    output = tmp_path / "research" / "results" / "turn_strong_grade.json"
    env = dict(os.environ, PYTHONPATH=str(root), TW_DATA_DIR=str(inputs),
               TW_RESEARCH_WORK=str(tmp_path / "work"), PYTHONUTF8="1")
    command = [sys.executable, "-B", str(scripts / "grade_turn.py")]

    def execute():
        return subprocess.run(command, cwd=tmp_path, env=env, capture_output=True, encoding="utf-8")

    before = {f.name: f.read_bytes() for f in inputs.iterdir()}
    result = execute()
    assert result.returncode == 0, result.stderr
    assert {f.name: f.read_bytes() for f in inputs.iterdir()} == before
    assert result.stdout.startswith("# 剛轉強分級｜共試 12 組")
    assert result.stdout.count("(n=") == 12 * 4 * 3
    assert "主設定" in result.stdout and "10 日" in result.stdout and "樣本太少" in result.stdout
    assert "不去重" in result.stdout and "2026-11-24" in result.stdout
    assert "NaN" not in result.stdout and "建議上線" not in result.stdout
    payload = output.read_text(encoding="utf-8")
    assert "NaN" not in payload and "Infinity" not in payload
    report = json.loads(payload)
    assert report["generated"] and report["data_end"] == "2026-12-22"
    assert report["start"] == report["end"] == "2026-11-24"
    assert report["return_unit"] == "fraction"
    assert report["primary"]["grade"]["mean"] == pytest.approx(.11)
    assert report["primary"]["grade"]["t"] is None
    assert report["exclusion"]["eligible_days"] == 1
    assert len(report["combinations"]) == 12
    for row in report["combinations"]:
        for h in ("5d", "10d", "20d"):
            assert row["raw"][h]["n"] == row["deduplicated"][h]["n"] == 1
            assert row["excluded_raw"][h]["n"] == row["excluded_deduplicated"][h]["n"] == 0
            assert row["excluded_deduplicated"][h]["mean"] is None

    (inputs / "corporate_events.csv").rename(inputs / "absent.csv")
    failure = execute()
    assert failure.returncode != 0 and "corporate_events.csv" in failure.stderr
    assert output.read_text(encoding="utf-8") == payload


def test_missing_at_event_read_cannot_replace_grade(inputs, tmp_path, monkeypatch, capsys):
    output = tmp_path / "research/results/turn_strong_grade.json"
    output.parent.mkdir(parents=True)
    output.write_bytes(b'{"previous":true}')
    original = pd.read_csv
    events = inputs / "corporate_events.csv"
    attempts = []

    def interrupted_read(path, *args, **kwargs):
        if Path(path) == events:
            attempts.append(path)
            raise FileNotFoundError(str(events))  # 預檢和事後檢查都看得到檔案
        return original(path, *args, **kwargs)

    monkeypatch.setattr(pd, "read_csv", interrupted_read)
    with pytest.raises(FileNotFoundError, match="corporate_events.csv"):
        turn.main(inputs, tmp_path)
    assert len(attempts) == 1
    assert output.read_bytes() == b'{"previous":true}'
    assert capsys.readouterr().out == ""
    assert list(output.parent.iterdir()) == [output]
