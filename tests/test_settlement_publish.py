"""結算日行事曆的產出、Telegram 提醒、頁首細列（spec 2026-12-16-settlement-calendar）。"""
import json
from datetime import date

import pytest

from export import settlement_data
from export.ui_theme import topbar_html
from tests.test_settlement_calendar import MSCI_CSV, TWSE_ROWS


def test_publish_writes_both_files(tmp_path):
    d, w = tmp_path / "data.json", tmp_path / "docs" / "settlement.json"
    assert settlement_data.publish(date(2026, 12, 16), lambda: TWSE_ROWS, lambda: MSCI_CSV, d, w, extra_holidays=set())
    cal = json.loads(w.read_text(encoding="utf-8"))
    assert d.read_text(encoding="utf-8") == w.read_text(encoding="utf-8")
    assert cal["events"][0] == {"date": "2026-12-16", "kind": "tw_month", "label": "台指月結", "prev_business_day": "2026-12-15"}
    # 同一天再跑一次內容一樣 → 不重寫
    assert not settlement_data.publish(date(2026, 12, 16), lambda: TWSE_ROWS, lambda: MSCI_CSV, d, w, extra_holidays=set())


@pytest.mark.parametrize("bad", ["holidays", "msci"])
def test_publish_failure_keeps_previous_files(tmp_path, bad):
    """鐵律 7：抓不到就這輪不更新，上一版留著。"""
    d, w = tmp_path / "data.json", tmp_path / "settlement.json"
    d.write_text("old", encoding="utf-8"); w.write_text("old", encoding="utf-8")

    def boom():
        raise ConnectionError("down")
    with pytest.raises((ConnectionError, ValueError)):
        settlement_data.publish(date(2026, 12, 16), boom if bad == "holidays" else (lambda: TWSE_ROWS),
                                boom if bad == "msci" else (lambda: MSCI_CSV), d, w, extra_holidays=set())
    assert d.read_text(encoding="utf-8") == "old" and w.read_text(encoding="utf-8") == "old"


def test_load_missing_returns_none(tmp_path):
    assert settlement_data.load(tmp_path / "nope.json") is None


def test_telegram_lines(tmp_path):
    import scripts.run_scheduled as sr
    d = tmp_path / "cal.json"
    settlement_data.publish(date(2026, 12, 16), lambda: TWSE_ROWS, lambda: MSCI_CSV, d, tmp_path / "w.json",
                            extra_holidays={date(2026, 12, 25)})
    morning = sr.with_line_after_title("台股開盤前｜12/16（三）\n\n夜盤…", sr.settlement_line("today", date(2026, 12, 16), d))
    lines = morning.split("\n")
    assert lines[0] == "台股開盤前｜12/16（三）" and lines[1] == "" and lines[2].startswith("今天結算：台指月結 13:30")
    assert "夜盤…" in morning
    close = sr.with_line_after_title("台股收盤摘要｜2026-12-17", sr.settlement_line("tomorrow", date(2026, 12, 17), d))
    assert "結算提醒｜下個交易日 12/18（五）：週五選 13:30、美股月選擇權到期" in close
    assert sr.settlement_line("today", date(2026, 12, 17), d) is None
    assert sr.with_line_after_title("abc", None) == "abc"


def test_telegram_line_missing_calendar_is_skipped(tmp_path):
    import scripts.run_scheduled as sr
    assert sr.settlement_line("today", date(2026, 12, 16), tmp_path / "nope.json") is None


def test_topbar_has_settle_strip_with_root():
    html = topbar_html("t", "index.html", "", root="../")
    assert '<div class="ui-settle" hidden data-src="../settlement.json"' in html
    assert "ui-settle" in html.split("</header>")[0]          # 在頁首裡面
    assert "settlement.json" not in html.split("<script>")[0].replace('data-src="../settlement.json"', "")
