# tests/test_patterns_generator.py
from datetime import date
from bs4 import BeautifulSoup

from export.patterns_generator import _gap_badge, generate

_SAMPLE = [
    {
        "stock_id": "2330", "stock_name": "台積電", "meta_sector": "半導體",
        "change_pct": 2.1, "vol_ratio": 2.3, "score": 6,
        "patterns": ["雙底", "60日突破"],
        "inst_streak_foreign": 3, "inst_streak_trust": 1,
    },
    {
        "stock_id": "3034", "stock_name": "聯詠", "meta_sector": "IC設計",
        "change_pct": -1.5, "vol_ratio": 1.1, "score": -4,
        "patterns": ["雙頂"],
        "inst_streak_foreign": -2, "inst_streak_trust": 0,
    },
    {
        "stock_id": "2454", "stock_name": "聯發科", "meta_sector": "IC設計",
        "change_pct": 0.3, "vol_ratio": 0.9, "score": 1,
        "patterns": ["箱型整理"],
        "inst_streak_foreign": 1, "inst_streak_trust": 0,
    },
]

def test_generate_creates_file(tmp_path):
    out = tmp_path / "patterns.html"
    generate(date(2026, 6, 27), _SAMPLE, str(out))
    assert out.exists()
    html = out.read_text(encoding="utf-8")
    assert "台積電" in html
    assert "2330" in html


def test_generate_sections_present(tmp_path):
    out = tmp_path / "patterns.html"
    generate(date(2026, 6, 27), _SAMPLE, str(out))
    html = out.read_text(encoding="utf-8")
    assert "做多候選" in html
    assert "避開清單" in html
    assert "箱型整理" in html or "盤整觀察" in html


def test_generate_screener_only_shows_bullish(tmp_path):
    out = tmp_path / "patterns.html"
    generate(date(2026, 6, 27), _SAMPLE, str(out))
    html = out.read_text(encoding="utf-8")
    # Screener tab div should contain 台積電 (bullish, score 6)
    screener_section = html.split("id='tab-screener'")[1].split("id='tab-patterns'")[0]
    assert "2330" in screener_section


def test_gap_badge_renders_percent_volume_and_fill_state():
    html = _gap_badge({
        "gap_direction": "up",
        "gap_pct": 3.25,
        "gap_volume_confirmed": True,
        "gap_intraday_fill": "盤中未回補",
    })
    assert "向上跳空 3.25%" in html
    assert "量能確認" in html
    assert "盤中未回補" in html


def test_tab_init_does_not_rewrite_url(tmp_path):
    """開頁就把網址改成預設分頁，瀏覽器載完會捲到那個分頁、一進來就往下跳（2026-11-30）。"""
    out = tmp_path / "patterns.html"
    generate(date(2026, 6, 27), _SAMPLE, str(out))
    html = out.read_text(encoding="utf-8")
    assert "switchTab(_tabs.includes(_h)?_h:_part?'tab-overview':'tab-ready',true);" in html
    assert "if(!keepHash)history.replaceState" in html


def test_stock_lists_have_headers_for_sorting(tmp_path):
    """形態清單原本沒有表頭，全站自動排序點不到（2026-12-03）。"""
    out = tmp_path / "patterns.html"
    generate(date(2026, 6, 27), _SAMPLE, str(out))
    html = out.read_text(encoding="utf-8")
    assert "<th style='padding:2px 8px 4px 0;font-weight:600'>代號</th>" in html
    assert "<table style='width:100%;border-collapse:collapse'><tr" not in html


def test_overview_tables_have_local_scroll_regions(tmp_path):
    out = tmp_path / "patterns.html"
    generate(date(2026, 6, 27), _SAMPLE, str(out))
    overview = BeautifulSoup(out.read_text(encoding="utf-8"), "html.parser").select_one(".pattern-overview")
    tables = overview.select("table")
    assert {table.select_one("th").get_text() for table in tables} == {"代號", "形態"}
    for table in tables:
        assert "pt-scroll" in table.parent.get("class", [])
        assert table.parent["tabindex"] == "0"
        assert table.parent["aria-label"]


def test_paused_patterns_say_paused_not_no_match():
    from export.patterns_generator import _section
    assert "暫停偵測" in _section("VCP", [], pattern="VCP突破") and "目前沒有符合" not in _section("VCP", [], pattern="VCP突破")
    assert "目前沒有符合" in _section("雙底", [], pattern="雙底") and "暫停偵測" not in _section("雙底", [])
