"""個股籌碼頁「分點」區塊（export/stock_chips_view.py::_skvBranch，規格 2026-12-07-branch-exit.md §9）。
用 node 實際跑那段 JS；沒有 node 就跳過字串以外的檢查。"""
import json
import shutil
import subprocess

import pytest

import export.stock_chips_view as v

PAYLOAD = {
    "v": 1, "source": "富邦證券（非官方）", "low": {"date": "2026-11-06", "price": 323.0},
    "high": {"date": "2026-12-02", "price": 739.0}, "gain": 128.8, "from_high": -10.7, "up_days": 18,
    "pullback_low_date": "2026-12-05", "asof": "2026-12-07",
    "periods": {"base": ["2026-10-09", "2026-11-06"], "rally": ["2026-11-07", "2026-12-02"],
                "after": ["2026-12-03", "2026-12-07"]},
    "bottom": [{"broker": "凱基-台北", "base": 28, "rally": 48, "after": -75, "status": "離場"}],
    "pushers": [{"broker": "美商高盛", "rally": 670, "after": None, "status": "進出不大", "also_bottom": False},
                {"broker": "凱基-台北", "rally": 48, "after": -75, "status": "離場", "also_bottom": True},
                {"broker": "<b>x</b>", "rally": 5, "after": 3, "status": "續抱", "also_bottom": False}],
    "summary": {"bottom": {"離場": 1, "減碼": 0, "續抱": 0, "進出不大": 0},
                "pushers": {"離場": 1, "減碼": 0, "續抱": 1, "進出不大": 1}},
}


def _branch_js() -> str:
    src = v.STOCK_VIEW_JS
    start = src.index("const _SKV_BRANCH_COLOR")
    return v.CHIPS_RENDER_JS + src[start:src.index("function _skvInsider", start)]


def _render(payload) -> str:
    node = shutil.which("node")
    if not node:
        pytest.skip("沒有 node")
    script = _branch_js() + "\nprocess.stdout.write(_skvBranch({branch: JSON.parse(process.argv[1])}));"
    r = subprocess.run([node, "-e", script, json.dumps(payload, ensure_ascii=False)],
                       capture_output=True, text=True, encoding="utf-8", check=True)
    return r.stdout


def test_render_stock_view_calls_branch_after_inst():
    assert "${_skvInst(p)}${_skvBranch(p)}${_skvInsider(p)}" in v.STOCK_VIEW_JS


def test_branch_block_tables_and_summary():
    html = _render(PAYLOAD)
    assert "觀察用 · 未回測" in html and "富邦證券（非官方）" in html
    assert "底部 10/09～11/06" in html and "上漲段 11/07～12/02（+128.8%，18 日" in html
    assert "底部收籌碼 1 家：離場 1；上漲段推升 3 家：離場 1、續抱 1、進出不大 1" in html
    assert html.count("<thead>") == 2                                   # 兩張表都有表頭（站上排序規則）
    assert "−75" in html and "也是底部收籌碼" in html
    assert "<b>x</b>" not in html and "&lt;b&gt;x&lt;/b&gt;" in html    # 分點名稱要跳脫


def test_branch_status_and_bottom_note_keep_neutral_text():
    row = {**PAYLOAD["pushers"][1], "after": -10, "status": "減碼"}
    html = _render({**PAYLOAD, "pushers": [row]})
    assert '<b style="color:var(--ui-muted)">減碼</b>' in html
    assert '<small style="color:var(--ui-muted)">也是底部收籌碼</small>' in html


def test_branch_block_absent_and_error_and_empty_bottom():
    assert _render(None) == ""                                           # 不是強勢股：沒有 branch
    err = _render({**PAYLOAD, "error": "分點資料暫時抓不到"})
    assert "分點資料暫時抓不到（12/07）" in err and "<table" not in err
    none = _render({**PAYLOAD, "bottom": [], "summary": {**PAYLOAD["summary"],
                                                         "bottom": {"離場": 0, "減碼": 0, "續抱": 0, "進出不大": 0}}})
    assert "底部與上漲段都買超的分點：無" in none and "底部收籌碼 0 家：—" in none
