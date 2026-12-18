"""資料來源邊界（2026-11-26）：每日流程只能用 TWSE／TPEx 官方，FinMind／yfinance 只准出現在歷史回補。

CLAUDE.md「資料來源規則」以前只靠人記；這支測試靜態掃全部程式碼（AST），回補來源的名字一出現在白名單外就失敗。
要新增回補功能：放進 scrapers/backfill.py，main.py 的入口函式登記在下面的 BACKFILL_ENTRYPOINTS。
靜態掃描抓不到的寫法：importlib.import_module("yfinance")、getattr 字串取函式——不要這樣寫。
"""
import ast
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SKIP_DIRS = {"tests", "research", "docs", ".claude", ".agents", ".git", "__pycache__", "data",
             ".venv", "venv", "env", "site-packages"}  # venv 建在 repo 裡時別把 yfinance 套件本身掃進來

# 歷史回補才用的資料來源（FinMind 走 requests＋FINMIND_URL，yfinance 是套件）
SOURCE_NAMES = {
    "yfinance", "backfill_yfinance", "backfill_twse_monthly", "_fetch_finmind_history",
    "_fetch_yfinance_one_stock", "FINMIND_URL", "FINMIND_TOKEN",
}
SOURCE_STRINGS = ("finmindtrade.com",)
# main.py 裡呼叫回補來源的函式；它們只能從命令列分派（if __name__ == "__main__"）呼叫
BACKFILL_ENTRYPOINTS = {"backfill_twse", "backfill_yf", "_full_rebuild", "backfill_emerging"}

SOURCE_ALLOWED_FILES = {"scrapers/backfill.py"}

# Yahoo 行情網址（2026-12-06 Cody 同意的例外）：只准在 scrapers/us_market.py 抓美股指數、ADR、匯率，
# 給 08:00 開盤前訊息；台股代號（.TW／.TWO）不准出現在那支檔。
YAHOO_STRINGS = ("finance.yahoo.com",)
YAHOO_ALLOWED_FILES = {"scrapers/us_market.py"}
SOURCE_ALLOWED_DEFS = {"scrapers/chips.py": {"FINMIND_TOKEN"}}  # token 從 .env 讀，定義在這

# 富邦分點（2026-12-07 Cody 同意的例外，規格 2026-12-07-branch-exit.md §7）：只准 scrapers/fubon_branch.py，
# 只抓分點；那支檔不准出現行情欄位（不准拿來抓股價）。只放一個字串：同一網址含兩個字串會被記兩次。
FUBON_STRINGS = ("fbs.com.tw",)
FUBON_ALLOWED_FILES = {"scrapers/fubon_branch.py"}

# 興櫃（2026-12-18 Cody，規格 2026-12-18-emerging-stocks.md §2）：櫃買興櫃網址只准 scrapers/tpex_emerging.py；
# emerging_prices 表只准 storage/emerging.py 碰，上市櫃的計算（只讀 daily_prices）不會混到興櫃。
EMERGING_STRINGS = ("tpex_esb", "/emerging/")
EMERGING_ALLOWED_FILES = {"scrapers/tpex_emerging.py"}
EMERGING_TABLE_STRINGS = ("emerging_prices", "emerging_shareholder")
EMERGING_TABLE_ALLOWED_FILES = {"storage/emerging.py"}


def _py_files():
    for p in sorted(ROOT.rglob("*.py")):
        rel = p.relative_to(ROOT)
        if not SKIP_DIRS & set(rel.parts):
            yield rel.as_posix(), ast.parse(p.read_text(encoding="utf-8"), filename=str(rel))


def _is_main_guard(node) -> bool:
    return (isinstance(node, ast.If) and isinstance(node.test, ast.Compare)
            and isinstance(node.test.left, ast.Name) and node.test.left.id == "__name__")


def _names(node):
    """節點本身引用到的名字（Name、屬性、import、字串常數）。"""
    if isinstance(node, ast.Name):
        yield node.id
    elif isinstance(node, ast.Attribute):
        yield node.attr
    elif isinstance(node, (ast.Import, ast.ImportFrom)):
        if isinstance(node, ast.ImportFrom) and node.module:
            yield from node.module.split(".")
        for a in node.names:
            yield from a.name.split(".")
    elif isinstance(node, ast.Constant) and isinstance(node.value, str):
        for s in SOURCE_STRINGS + YAHOO_STRINGS + FUBON_STRINGS + EMERGING_STRINGS + EMERGING_TABLE_STRINGS:
            if s in node.value:
                yield s


def _refs(tree):
    """(行號, 名字, 所在頂層位置)；位置是頂層函式名、"__main__"（命令列分派）或 "<module>"。"""
    for top in tree.body:
        if isinstance(top, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            where = top.name
        elif _is_main_guard(top):
            where = "__main__"
        else:
            where = "<module>"
        for node in ast.walk(top):
            for name in _names(node):
                yield node.lineno, name, where, isinstance(top, (ast.Import, ast.ImportFrom))


def _violations():
    bad = []
    for rel, tree in _py_files():
        for line, name, where, is_import in _refs(tree):
            if name in YAHOO_STRINGS:
                if rel not in YAHOO_ALLOWED_FILES:
                    bad.append(f"{rel}:{line} 用到 Yahoo 行情（只准 scrapers/us_market.py 抓美股／ADR）")
            elif name in EMERGING_STRINGS:
                if rel not in EMERGING_ALLOWED_FILES:
                    bad.append(f"{rel}:{line} 用到興櫃來源（只准 scrapers/tpex_emerging.py）")
            elif name in EMERGING_TABLE_STRINGS:
                if rel not in EMERGING_TABLE_ALLOWED_FILES:
                    bad.append(f"{rel}:{line} 直接碰 emerging_prices（只准 storage/emerging.py，別讓上市櫃計算讀到興櫃）")
            elif name in FUBON_STRINGS:
                if rel not in FUBON_ALLOWED_FILES:
                    bad.append(f"{rel}:{line} 用到富邦分點來源（只准 scrapers/fubon_branch.py）")
            elif name in SOURCE_NAMES or name in SOURCE_STRINGS:
                if rel in SOURCE_ALLOWED_FILES or name in SOURCE_ALLOWED_DEFS.get(rel, set()):
                    continue
                # main.py 頂層只准 import scrapers.backfill 的函式；頂層 import yfinance 等於每日流程也拿得到 yf
                if rel == "main.py" and (where in BACKFILL_ENTRYPOINTS or (is_import and name != "yfinance")):
                    continue
                bad.append(f"{rel}:{line} 用到回補來源 {name}（在 {where}）")
            elif name in BACKFILL_ENTRYPOINTS:
                if rel == "main.py" and where in BACKFILL_ENTRYPOINTS | {"__main__"}:
                    continue
                bad.append(f"{rel}:{line} 每日流程呼叫回補入口 {name}（在 {where}）")
    return bad


def test_backfill_sources_stay_in_backfill_paths():
    bad = _violations()
    assert not bad, (
        "每日流程只能用 TWSE／TPEx 官方 API，FinMind／yfinance 只准用在歷史回補：\n  "
        + "\n  ".join(bad)
        + "\n→ 回補程式放 scrapers/backfill.py，main.py 的入口函式登記在這支測試的 BACKFILL_ENTRYPOINTS，"
          "只從命令列（if __name__ == '__main__'）呼叫。真的是新回補功能才改這支測試的白名單。"
    )


def test_boundary_detects_violations(tmp_path, monkeypatch):
    # 確認掃描器真的抓得到：每日模組 import yfinance、直接打 FinMind 網址、每日函式呼叫回補入口
    (tmp_path / "scrapers").mkdir()
    (tmp_path / "scrapers" / "twse.py").write_text(
        "import yfinance as yf\nURL = 'https://api.finmindtrade.com/api/v4/data'\n", encoding="utf-8")
    (tmp_path / "main.py").write_text(
        "def backfill_yf():\n    import yfinance\n\n"
        "def run_daily():\n    backfill_yf()\n\n"
        "if __name__ == '__main__':\n    backfill_yf()\n"
        "import yfinance as yf\n", encoding="utf-8")
    monkeypatch.setattr(sys.modules[__name__], "ROOT", tmp_path)
    bad = _violations()
    assert "scrapers/twse.py:1 用到回補來源 yfinance（在 <module>）" in bad
    assert "scrapers/twse.py:2 用到回補來源 finmindtrade.com（在 <module>）" in bad
    assert "main.py:5 每日流程呼叫回補入口 backfill_yf（在 run_daily）" in bad
    assert "main.py:9 用到回補來源 yfinance（在 <module>）" in bad
    assert len(bad) == 4  # backfill_yf 裡的 import、__main__ 的呼叫都是允許的


def test_boundary_detects_yahoo_outside_us_market(tmp_path, monkeypatch):
    (tmp_path / "scrapers").mkdir()
    (tmp_path / "scrapers" / "twse.py").write_text("U = 'https://query1.finance.yahoo.com/v8/finance/chart/2330.TW'\n",
                                                  encoding="utf-8")
    (tmp_path / "scrapers" / "us_market.py").write_text("U = 'https://query1.finance.yahoo.com/v8'\n", encoding="utf-8")
    monkeypatch.setattr(sys.modules[__name__], "ROOT", tmp_path)
    assert _violations() == ["scrapers/twse.py:1 用到 Yahoo 行情（只准 scrapers/us_market.py 抓美股／ADR）"]


def test_us_market_has_no_taiwan_symbols():
    """us_market 只准美股／ADR／匯率：檔案裡任何字串都不能是台股代號（.TW／.TWO）。"""
    tree = ast.parse((ROOT / "scrapers" / "us_market.py").read_text(encoding="utf-8"))
    bad = [n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str)
           and n.value.upper().rstrip().endswith((".TW", ".TWO"))]
    assert not bad, f"scrapers/us_market.py 出現台股代號 {bad}；台股走 TWSE／TPEx 官方"
    from scrapers.us_market import ALLOWED_SYMBOLS
    assert not [s for s in ALLOWED_SYMBOLS if s.upper().endswith((".TW", ".TWO"))]


def test_boundary_detects_fubon_outside_branch_scraper(tmp_path, monkeypatch):
    (tmp_path / "scrapers").mkdir()
    (tmp_path / "scrapers" / "twse.py").write_text("U = 'https://fubon-ebrokerdj.fbs.com.tw/z/zc/zco/zco.djhtm'\n",
                                                  encoding="utf-8")
    (tmp_path / "scrapers" / "fubon_branch.py").write_text("U = 'https://fubon-ebrokerdj.fbs.com.tw/z'\n",
                                                          encoding="utf-8")
    monkeypatch.setattr(sys.modules[__name__], "ROOT", tmp_path)
    assert _violations() == ["scrapers/twse.py:1 用到富邦分點來源（只准 scrapers/fubon_branch.py）"]


def test_fubon_scraper_fetches_no_prices():
    """fubon_branch 只抓分點：檔案裡不能有行情欄位名稱（close／open／high／low／volume）。"""
    tree = ast.parse((ROOT / "scrapers" / "fubon_branch.py").read_text(encoding="utf-8"))
    names = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)} | {
        n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str)}
    bad = names & {"close", "open", "high", "low", "volume", "daily_prices"}
    assert not bad, f"scrapers/fubon_branch.py 出現行情欄位 {bad}；股價只走 TWSE／TPEx 官方"


def test_boundary_detects_emerging_source_and_table_outside_allowed(tmp_path, monkeypatch):
    """興櫃網址、emerging_prices 表、回補入口放錯地方都要被抓到。"""
    (tmp_path / "processors").mkdir()
    (tmp_path / "processors" / "x.py").write_text(
        'URL = "https://www.tpex.org.tw/openapi/v1/tpex_esb_latest_statistics"\n'
        'SQL = "SELECT * FROM emerging_prices"\n', encoding="utf-8")
    (tmp_path / "main.py").write_text("def run():\n    backfill_emerging(24)\n", encoding="utf-8")
    monkeypatch.setattr(sys.modules[__name__], "ROOT", tmp_path)
    bad = "\n".join(_violations())
    assert "processors/x.py:1 用到興櫃來源" in bad
    assert "processors/x.py:2 直接碰 emerging_prices" in bad
    assert "main.py:2 每日流程呼叫回補入口 backfill_emerging" in bad
