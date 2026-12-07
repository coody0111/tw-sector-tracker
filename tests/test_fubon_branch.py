"""富邦分點頁解析（fixture 是 2026-12-07 抓的真頁面，Big5）。"""
from datetime import date
from pathlib import Path

import pytest

from scrapers import fubon_branch as fb

FIX = Path(__file__).resolve().parent / "fixtures"


def _html(name):
    return (FIX / name).read_bytes().decode("big5", errors="replace")


def test_parse_7717_rally_top15_both_sides():
    rows = fb.parse_page(_html("fubon_zco_7717_rally.html"))
    buy = [r for r in rows if r["side"] == "buy"]
    sell = [r for r in rows if r["side"] == "sell"]
    assert len(buy) == 15 and len(sell) == 15
    assert buy[0] == {"side": "buy", "rank": 1, "broker": "美商高盛", "buy": 1151, "sell": 481, "net": 670}
    assert sell[0]["broker"] == "凱基-中港" and sell[0]["net"] == -149
    assert all(r["buy"] - r["sell"] == r["net"] for r in rows)
    assert [r["rank"] for r in buy] == list(range(1, 16))


def test_parse_empty_page_returns_no_rows():
    assert fb.parse_page(_html("fubon_zco_empty.html")) == []


def test_parse_layout_change_raises():
    with pytest.raises(fb.FubonLayoutError):
        fb.parse_page("<html><body>維護中</body></html>")


def test_range_url_uses_unpadded_dates():
    assert fb.range_url("7717", date(2026, 11, 7), date(2026, 12, 2)).endswith("?a=7717&e=2026-11-7&f=2026-12-2")


def test_fetch_range_rejects_non_200(monkeypatch):
    class R:
        status_code = 503
        content = b""
    monkeypatch.setattr(fb, "_throttle", lambda: None)
    sess = type("S", (), {"get": lambda self, url, timeout: R()})()
    with pytest.raises(fb.FubonFetchError):
        fb.fetch_range("7717", date(2026, 12, 3), date(2026, 12, 7), session=sess)
