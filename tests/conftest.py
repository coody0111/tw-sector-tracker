import pytest


@pytest.fixture(autouse=True)
def _isolate_fundamentals_stamp(tmp_path, monkeypatch):
    """main._update_fundamentals_db 的「今天抓過」戳記一律寫到 tmp，不能寫進真的 data/
    （2026-10-27 Debugger：舊測試沒 patch，在 master 跑 pytest 會讓當天收盤跳過月營收／季報）。"""
    import main
    import recommend.data
    monkeypatch.setattr(main, "FUNDAMENTALS_STAMP_PATH", tmp_path / "fundamentals_last_update.txt")
    # 強勢股分點：publish_recommend／run() 會呼叫 _update_branch_ranges，不能寫真的 DB、連富邦（2026-12-07）
    monkeypatch.setattr(main, "BRANCH_DB_PATH", str(tmp_path / "no_branch_screener.db"))
    # 還原價事件表：測試不能讀到真的 data/corporate_events.csv（要用的測試自己傳 events_path）
    monkeypatch.setattr(recommend.data, "EVENTS_PATH", str(tmp_path / "no_events.csv"))
    # 個股籌碼 JSON：沒給路徑的 publish() 一律讀 tmp 裡不存在的 DB、寫 tmp（2026-11-30 Debugger 🔴：
    # 測試會真的讀工作目錄的 data/screener.db，把一千多個 JSON 寫進 docs/stocks/）
    import export.stock_chips_data as stock_chips_data
    monkeypatch.setattr(stock_chips_data, "DB_PATH", str(tmp_path / "no_screener.db"))
    monkeypatch.setattr(stock_chips_data, "OUT_DIR", tmp_path / "stocks")
    # 頁首換新（_push_html 會呼叫）：不能改到工作目錄的 docs/（2026-12-05）
    import export.page_shell as page_shell
    monkeypatch.setattr(page_shell, "DOCS_DIR", tmp_path / "docs")
