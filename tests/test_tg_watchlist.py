import datetime
from pathlib import Path

import pytest
from notifications import stock_lookup
from scripts.telegram_bot import reply_for
from storage import tg_watchlist as wl


def test_commands(tmp_path, monkeypatch):
    path = tmp_path / "data" / "watchlist.csv"
    uni = tmp_path / "universe.csv"
    uni.write_text("stock_id,stock_name\n0050,A&B\n2330,台積電\n", encoding="utf8")
    monkeypatch.setattr(wl, "PATH", path)
    monkeypatch.setattr(stock_lookup.duckdb, "connect", lambda *a, **kw: pytest.fail("DB"))
    def answer(text):
        return stock_lookup.handle(text, universe_path=uni)
    assert "空" in answer("自選") and not path.exists()
    msg = answer(" +0050  2330\n0050 9999 <a> ")
    assert "找不到" in msg and "&lt;a&gt;" in msg
    assert list(wl.load(path)) == ["0050", "2330"]
    msg = answer("自選")
    assert msg.count("0050") == 1 and "A&amp;B" in msg and "台積電" in msg
    assert str(datetime.date.today()) in msg
    assert "已在" in answer("+2330")
    assert "不在" in answer("-9999")
    assert "移除" in answer("-0050") and list(wl.load(path)) == ["2330"]
    assert "代號" in answer("+")


def test_authorization(tmp_path, monkeypatch):
    monkeypatch.setattr(wl, "PATH", tmp_path / "watchlist.csv")
    for cmd in ("+2330", "-2330", "自選"):
        assert reply_for({"message": {"chat": {"id": 17}, "text": cmd}}, "19") is None
    assert not wl.PATH.exists()


def test_atomic_write_and_no_date_reset(tmp_path, monkeypatch):
    path = tmp_path / "watchlist.csv"
    wl.add(path, ["0050"], "2026-12-01")
    wl.add(path, ["0050"], "2026-12-02")
    assert wl.load(path) == {"0050": "2026-12-01"}
    files = set(tmp_path.iterdir())
    data = path.read_bytes()
    def interrupt(self, other):
        assert self.parent == path.parent and other == path
        raise OSError()
    monkeypatch.setattr(Path, "replace", interrupt)
    with pytest.raises(OSError):
        wl.remove(path, ["0050"])
    assert path.read_bytes() == data and set(tmp_path.iterdir()) == files


def test_fullwidth_plus_minus_and_digits(tmp_path, monkeypatch):
    """12-18 Debugger 🟡3：注音全形模式打「＋2454」會被當查股、回找不到（跟 12-17 頁首搜尋全形同類）。"""
    path = tmp_path / "data" / "watchlist.csv"
    uni = tmp_path / "universe.csv"
    uni.write_text("stock_id,stock_name\n2330,台積電\n2454,聯發科\n", encoding="utf8")
    monkeypatch.setattr(wl, "PATH", path)
    monkeypatch.setattr(stock_lookup.duckdb, "connect", lambda *a, **kw: pytest.fail("DB"))
    def answer(text):
        return stock_lookup.handle(text, universe_path=uni)
    assert "已加入" in answer("＋2454") and list(wl.load(path)) == ["2454"]
    assert "已加入" in answer("＋２３３０　２４５４") and list(wl.load(path)) == ["2454", "2330"]
    assert "已移除" in answer("－2454") and list(wl.load(path)) == ["2330"]
    assert "已移除" in answer("−2330") and list(wl.load(path)) == []
    assert "空" in answer("　自選　")
