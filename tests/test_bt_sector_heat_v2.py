import subprocess
import sys
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd
import pytest

from recommend.sector_heat import _prepare
from scripts.bt_sector_heat_v2 import (
    _daily_sector_returns, _forward_returns, _ignition_summary, _load_features, adoption_recommendation, render_markdown,
    run_backtest,
)


ROOT = Path(__file__).resolve().parents[1]
DAYS = list(pd.bdate_range("2025-11-03", periods=105))


def _fixture_panel(reverse=False):
    frames = []
    for group in range(4):
        rank = 3 - group if reverse else group
        raw = 100 * (1 + .001 * (group + 1)) ** np.arange(len(DAYS))
        adjusted = 100 * (1 + .001 * (rank + 1)) ** np.arange(len(DAYS))
        for member in range(5):
            frames.append(pd.DataFrame({
                "stock_id": f"{group}{member}", "stock_name": f"股票{group}{member}", "meta_sector": f"S{group}",
                "date": DAYS, "open": raw, "high": raw, "low": raw, "close": raw, "aclose": adjusted,
                "change": .1, "volume": 1.2e5 / raw, "liq": True, "limit_up": False,
                "foreign_net": 20_000 * rank, "trust_net": 0, "total_shares": 1e7, "fpct5": .1, "big1w": .2,
            }))
    return pd.concat(frames, ignore_index=True)


def test_backtest_forward_window_starts_after_day():
    dates = DAYS[:23]
    daily = pd.DataFrame({"S0": [0.0] * len(dates)}, index=dates)
    day = dates[1]
    daily.loc[day, "S0"] = .8
    assert _forward_returns(daily, 20).loc[day, "S0"] == 0
    daily.loc[dates[2], "S0"] = .1
    forward = _forward_returns(daily, 20)
    assert forward.loc[day, "S0"] == pytest.approx(.1)
    assert pd.isna(forward.loc[dates[3], "S0"])


def test_forward_sector_returns_use_raw_price_and_all_members():
    dates = DAYS[:2]
    panel = pd.DataFrame({"date": dates * 2, "stock_id": ["A", "A", "B", "B"], "meta_sector": "S0",
                          "close": [100, 110, 100, 80], "aclose": [100, 100, 100, 100],
                          "liq": [True, True, False, False]})
    assert _daily_sector_returns(panel, dates).loc[dates[1], "S0"] == pytest.approx(-.05)


@pytest.fixture(scope="module")
def positive_result():
    return run_backtest(_prepare(_fixture_panel()), DAYS, DAYS[25])


def test_ic_sign_on_constructed_data(positive_result):
    negative = run_backtest(_prepare(_fixture_panel(reverse=True)), DAYS, DAYS[60])
    for key in ("v1", "v2_100m_default"):
        assert positive_result["mainstream"][key]["ic"] > .9
        assert negative["mainstream"][key]["ic"] < -.9


def test_exclude_window_drops_samples(positive_result):
    isolated = run_backtest(_prepare(_fixture_panel()), DAYS, DAYS[25], exclude=(DAYS[55], 20))
    assert positive_result["sample_count"] - isolated["sample_count"] == 41 * 4
    assert positive_result["mainstream"]["v1"]["count"] - isolated["mainstream"]["v1"]["count"] == 41 * 4
    markdown = render_markdown(isolated)
    assert "最後由 Cody 決定" in markdown and "排除" in markdown and "2025" in markdown and "2026" in markdown


def test_weight_and_ignition_variants_cover_each_turnover_threshold(positive_result):
    assert set(positive_result["mainstream"]) == {"v1"} | {
        f"v2_{threshold}m_{weight}" for threshold in (100, 50, 30) for weight in ("default", "equal", "median_inst")
    }
    assert set(positive_result["ignition"]) == {
        (threshold, jump, breadth) for threshold in (100, 50, 30) for jump in (5, 10) for breadth in (.5, .6)
    }


def test_models_do_not_rank_on_a_partial_sector_market_cap():
    panel = _fixture_panel()
    panel.loc[panel.stock_id == "00", "total_shares"] = np.nan
    result = run_backtest(_prepare(panel), DAYS, DAYS[82])
    assert result["sample_count"] == 12
    assert result["mainstream"]["v1"]["count"] == result["mainstream"]["v2_100m_default"]["count"] == 9


def test_ignition_counts_only_positive_excess_as_wins_per_horizon():
    rows = [{"date": DAYS[0], 5: .02, 10: -.01, 20: .01},
            {"date": DAYS[1], 5: 0, 10: -.02, 20: np.nan}]
    result = _ignition_summary(rows)
    assert result["count"] == 2
    assert result["win_rate"] == {5: .5, 10: 0, 20: 1}


@pytest.mark.parametrize("ic_loss,ret_loss,verdict", [(.009, .0029, "建議採用"), (.011, 0, "不建議"), (0, .0031, "不建議")])
def test_adoption_tolerance(ic_loss, ret_loss, verdict):
    baseline = {"ic": .15, "top20_fwd20": .05}
    variant = {"ic": .15 - ic_loss, "top20_fwd20": .05 - ret_loss}
    base = {**baseline, "by_year": {2025: baseline, 2026: baseline}}
    candidate = {**variant, "by_year": {2025: baseline, 2026: variant}}
    assert adoption_recommendation(base, candidate) == verdict
    assert adoption_recommendation(base, {**candidate, "by_year": {2025: baseline}}) == "不建議"


def test_refuses_output_under_docs(tmp_path):
    result = subprocess.run([sys.executable, str(ROOT / "scripts/bt_sector_heat_v2.py"),
                             "--data-dir", str(tmp_path / "not-opened"), "--out", "docs/x.md"],
                            cwd=tmp_path, text=True, capture_output=True)
    assert result.returncode == 2 and "docs/" in result.stderr
    assert not (tmp_path / "docs").exists() and not (tmp_path / "not-opened").exists()


@pytest.fixture
def data_dir(tmp_path):
    frame = _fixture_panel()
    frame = frame[frame["date"] <= DAYS[49]]
    with duckdb.connect(str(tmp_path / "screener.db")) as database:
        px = frame[["stock_id", "date", "open", "high", "low", "close", "volume", "change"]]
        inst = frame[["stock_id", "date", "foreign_net", "trust_net"]]
        foreign_rows = frame[["stock_id", "date"]].assign(foreign_pct=10.0)
        holders = frame[frame["date"] == DAYS[3]][["stock_id", "date", "total_shares"]].assign(lv12_15_pct=12.0)
        database.execute("CREATE TABLE daily_prices AS SELECT * FROM px")
        database.execute("CREATE TABLE institutional AS SELECT * FROM inst")
        database.execute("CREATE TABLE foreign_holdings AS SELECT * FROM foreign_rows")
        database.execute("CREATE TABLE shareholder AS SELECT * FROM holders")
    frame[["stock_id", "stock_name", "meta_sector"]].drop_duplicates().to_csv(tmp_path / "stock_universe.csv", index=False)
    return tmp_path


def test_db_opened_read_only(data_dir, monkeypatch):
    open_db = duckdb.connect
    calls = []

    def trace(*args, **kwargs):
        calls.append(kwargs.get("read_only"))
        return open_db(*args, **kwargs)

    monkeypatch.setattr(duckdb, "connect", trace)
    path = data_dir / "screener.db"
    before = path.read_bytes()
    result = _load_features(data_dir)
    assert calls == [True] and path.read_bytes() == before
    assert result.loc[result["date"] < DAYS[3], "total_shares"].isna().all()
    assert result.loc[result["date"] == DAYS[3], "total_shares"].eq(1e7).all()


def test_db_connection_error_never_retries_writable(tmp_path, monkeypatch):
    calls = []

    def unavailable(*args, **kwargs):
        calls.append(kwargs.get("read_only"))
        raise duckdb.ConnectionException("read-only connection unavailable")

    monkeypatch.setattr(duckdb, "connect", unavailable)
    with pytest.raises(duckdb.ConnectionException):
        _load_features(tmp_path)
    assert calls == [True]


def test_cli_writes_two_markdown_sections_without_modifying_inputs(data_dir):
    original = {path: path.read_bytes() for path in data_dir.iterdir()}
    output = data_dir / "backtest.md"
    result = subprocess.run([sys.executable, str(ROOT / "scripts/bt_sector_heat_v2.py"),
                             "--data-dir", str(data_dir), "--start", "2025-11-03", "--out", str(output)],
                            cwd=data_dir, text=True, capture_output=True)
    assert result.returncode == 0, result.stderr
    assert {path: path.read_bytes() for path in original} == original
    report = output.read_text(encoding="utf-8")
    assert report.count("## 完整樣本") == report.count("## 排除異常日視窗") == 1
    assert all(f"勝率 {days} 日" in report for days in (5, 10, 20))
