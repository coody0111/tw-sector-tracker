"""MACD：Python 參考實作、手算、跟瀏覽器 JS 逐根一致（spec 2026-12-16-macd.md）。"""
import json
import math
import random
import shutil
import subprocess

import pytest

from export.macd_js import MACD_JS
from processors.indicators import ema, macd


def test_ema_seeds_with_simple_average_then_smooths():
    out = ema([1, 2, 3, 4], 3)
    assert out[:2] == [None, None]
    assert out[2] == pytest.approx(2.0)           # (1+2+3)/3
    assert out[3] == pytest.approx(0.5 * 4 + 0.5 * 2.0)  # α = 2/(3+1)


def test_ema_skips_leading_none():
    assert ema([None, None, 3, 3, 3], 3) == [None, None, None, None, 3.0]


def test_macd_warmup_is_slow_plus_signal_minus_two_bars():
    closes = [100 + i for i in range(60)]
    rows = macd(closes)
    first = next(i for i, r in enumerate(rows) if r is not None)
    assert first == 26 + 9 - 2  # 第 34 根（index 33）才有值，前 33 根不畫
    assert all(r is None for r in rows[:first])


def test_macd_constant_price_is_zero_and_osc_is_dif_minus_signal():
    rows = macd([50.0] * 40)
    assert rows[-1] == {"dif": 0.0, "macd": 0.0, "osc": 0.0}
    rows = macd([100 + math.sin(i / 3) * 5 for i in range(80)])
    for r in rows[33:]:
        assert r["osc"] == pytest.approx(r["dif"] - r["macd"])  # 台灣券商口徑，不乘 2


def test_macd_rising_trend_has_positive_dif():
    rows = macd([100 * 1.01 ** i for i in range(60)])
    assert rows[-1]["dif"] > 0 and rows[-1]["macd"] > 0


def test_macd_short_series_is_all_none():
    assert macd([1.0] * 33) == [None] * 33


def test_browser_macd_matches_python_bar_by_bar():
    node = shutil.which("node")
    if not node:
        pytest.skip("沒有 node")
    rng = random.Random(7)
    closes, p = [], 80.0
    for _ in range(242):
        p *= 1 + rng.uniform(-0.04, 0.04)
        closes.append(round(p, 2))
    script = MACD_JS + "\nprocess.stdout.write(JSON.stringify(computeMacd(JSON.parse(process.argv[1]))));"
    js = json.loads(subprocess.run([node, "-e", script, json.dumps(closes)], check=True,
                                   capture_output=True, text=True, encoding="utf-8").stdout)
    py = macd(closes)
    assert len(js) == len(py) == 242
    for a, b in zip(js, py):
        if b is None:
            assert a is None
        else:
            for k in ("dif", "macd", "osc"):
                assert a[k] == pytest.approx(b[k], rel=1e-12, abs=1e-12)


def _node_eval(expr_js):
    node = shutil.which("node")
    if not node:
        pytest.skip("沒有 node")
    script = MACD_JS + "\nprocess.stdout.write(JSON.stringify(" + expr_js + "));"
    return json.loads(subprocess.run([node, "-e", script], check=True, capture_output=True, text=True, encoding="utf-8").stdout)


def test_parse_macd_params_rules():
    """2026-12-17 Cody：參數要能自己調。整數 2～100、快線 < 慢線，不合法回 null（不套用）。"""
    got = _node_eval("""[
      parseMacdParams({fast:6, slow:13, signal:5}),
      parseMacdParams({fast:'12', slow:'26', signal:'9'}),
      parseMacdParams({fast:26, slow:12, signal:9}),
      parseMacdParams({fast:12, slow:12, signal:9}),
      parseMacdParams({fast:1, slow:26, signal:9}),
      parseMacdParams({fast:12, slow:101, signal:9}),
      parseMacdParams({fast:12.5, slow:26, signal:9}),
      parseMacdParams({fast:12, slow:26}),
      parseMacdParams(null)]""")
    assert got == [{"fast": 6, "slow": 13, "signal": 5}, {"fast": 12, "slow": 26, "signal": 9},
                   None, None, None, None, None, None, None]


def test_load_macd_params_falls_back_to_default():
    got = _node_eval("""(() => {
      const store = {};
      global.localStorage = {getItem:k => k in store ? store[k] : null, setItem:(k, v) => { store[k] = v; }};
      const out = [loadMacdParams()];
      saveMacdParams({fast:6, slow:13, signal:5}); out.push(loadMacdParams());
      store[MACD_STORAGE_KEY] = '{壞掉'; out.push(loadMacdParams());
      store[MACD_STORAGE_KEY] = JSON.stringify({fast:30, slow:10, signal:9}); out.push(loadMacdParams());
      delete global.localStorage; out.push(loadMacdParams());
      return out; })()""")
    d = {"fast": 12, "slow": 26, "signal": 9}
    assert got == [d, {"fast": 6, "slow": 13, "signal": 5}, d, d, d]


def test_custom_params_match_python():
    closes = [100 + math.sin(i / 4) * 8 + i * 0.1 for i in range(120)]
    js = _node_eval(f"computeMacd({json.dumps(closes)}, 6, 13, 5)")
    py = macd(closes, 6, 13, 5)
    first = next(i for i, r in enumerate(py) if r is not None)
    assert first == 13 + 5 - 2
    for a, b in zip(js, py):
        assert (a is None) == (b is None)
        if b:
            assert a["dif"] == pytest.approx(b["dif"]) and a["osc"] == pytest.approx(b["osc"])


def test_bar_colors_follow_tradingview_rule():
    """2026-12-17 Cody：柱子照 TradingView 四色。正且比前一根大＝深綠、正但變小＝淺綠、負但往上＝淺紅、負且往下＝深紅；
    第一根沒有前一根算 fall（TradingView 一樣）。"""
    got = _node_eval("[macdBarColor(2,1), macdBarColor(1,2), macdBarColor(-1,-2), macdBarColor(-2,-1),"
                     " macdBarColor(0,-1), macdBarColor(1, undefined), macdBarColor(-1, undefined), MACD_COLORS]")
    *bars, colors = got
    assert bars == ["#FF5A5F", "#FFCDD2", "#BBF7D0", "#22C55E", "#FF5A5F", "#FFCDD2", "#22C55E"]
    assert colors["dif"] == "#2962FF" and colors["signal"] == "#FF6D00"
