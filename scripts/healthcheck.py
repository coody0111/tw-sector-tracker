"""資料健康檢查（2026-11-26，harness 第 4 步：給 agent 用的指令，取代 CLAUDE.md「📊 定期確認資料是否正常」的手抄程式）。

只讀 DB（read_only），不抓資料、不寫檔。每項回 ok／warn／fail，有問題時附上「下一步跑什麼」。
- 行情：缺交易日、只抓到一部分的日子、最新一天落後（18 點前今天的行情還不算該有）
- 收盤來源：近 60 個收盤檔都要是官方收盤，資料庫跟收盤檔一致（2026-12-29：即時報價的買價被當成收盤）
- 籌碼：三大法人／融資／外資持股，上市上櫃各自落後 > 1 個交易日（當天的晚上才公布）
- 集保：落後 > 14 天；月營收：落後 > 2 個月，或 2 個月且已過 12 號
- 董監持股：該到齊的月份（過 15 號是上個月）要有股票池 90% 以上
- 頁面日期：收盤那輪產的頁面與 Kell 掃描，資料日期要跟得上行情（2026-12-28 行情已更新、頁面停在前一交易日）
- 頁首版本：docs/ 底下（含 reports／weekly 歷史存檔）每一頁的共用頁首都是目前版本（2026-12-05）

用法（dev 資料夾沒有 data/，用 --data-dir 指 master 的）：
    python scripts/healthcheck.py
    python scripts/healthcheck.py --json --data-dir C:\\Users\\Cody\\Desktop\\tw-sector-tracker\\data
exit code：0 全部正常、1 有 warn、2 有 fail、3 DB 正被排程寫入（稍後再跑）。
"""
import argparse
import json
import re
import sys
from datetime import date, datetime, timedelta
from functools import partial
from pathlib import Path

import duckdb
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from scrapers.insider_holdings import COMPLETE_RATIO, is_complete, target_month  # noqa: E402
from scrapers.trading_calendar import calendar_status  # noqa: E402
from scrapers.official_prices import is_official_csv  # noqa: E402
from screener.data_integrity import check_price_continuity, chips_freshness  # noqa: E402
from storage.duck import _is_lock_error  # noqa: E402

PRICE_READY_HOUR = 18          # 收盤行情 13:30 後才完整；收盤排程 17:00 那輪才寫進當天（2026-12-06 從 15:00 改）
SHAREHOLDER_MAX_LAG_DAYS = 14  # 集保每週五資料、週六公布
MONTHLY_MAX_LAG_MONTHS = 2     # 10 月的資料 12 月 12 號後還沒有就算落後（月營收 10 號前公布）
MONTHLY_DUE_DAY = 12
OFFICIAL_BACKFILL_MAX_DAYS = 2  # 只缺一兩天優先官方來源（CLAUDE.md「資料跑掉時」）
# 某天行情 < 近期每日筆數中位數 × 95% 就算只抓到一部分（2026-12-01 Cody：11/30、12/01 各少 81 檔＝92%，80% 抓不到）。
# 只用在這裡；main.py 盤中體檢會把今天寫到一半的行情算進去，維持 data_integrity.PARTIAL_RATIO（80%）免得每輪都警告。
PRICE_PARTIAL_RATIO = 0.95
CLOSE_SOURCE_DAYS = 60         # 收盤來源往回看幾個收盤檔
CLOSE_PAGES = ("index.html", "watchlist.html", "patterns.html", "momentum.html", "chips.html")   # 收盤那輪一定會重產


def _result(name: str, status: str, detail: str, next_step: str | None = None) -> dict:
    return {"name": name, "status": status, "detail": detail, "next_step": next_step}


def _latest(con, table: str, col: str) -> date | None:
    v = con.execute(f"SELECT max({col}) FROM {table}").fetchone()[0]
    return pd.Timestamp(v).date() if v is not None else None


def check_prices(con, now: datetime, is_trading=calendar_status) -> dict:
    as_of = now.date() if now.hour >= PRICE_READY_HOUR else now.date() - timedelta(days=1)
    r = check_price_continuity(con, today=as_of, is_trading=is_trading, partial_ratio=PRICE_PARTIAL_RATIO)
    if r["ok"]:
        # 日曆還沒收今天（排程整輪沒跑時也不會更新）→ _stale_days 不算今天；平日 18 點後沒行情要提醒
        today = now.date()
        if (as_of == today and today.weekday() < 5 and is_trading(today) is None
                and r["latest"] is not None and r["latest"] < today):
            return _result("行情", "warn", f"最新 {r['latest']}，今天（平日）還沒有行情；日曆也還沒確認今天有沒有開盤",
                           "先查排程有沒有跑（logs/run.log、Get-ScheduledTaskInfo）；真的有開盤再 --backfill-official 今天")
        return _result("行情", "ok", f"最新 {r['latest']}，連續")
    parts = []
    if r["missing"]:
        parts.append("缺 " + "、".join(map(str, r["missing"])))
    elif r["gaps"]:
        parts.append("有斷層 " + "、".join(f"{a}→{b}" for a, b in r["gaps"]))
    if r["stale"]:
        parts.append(f"最新只到 {r['latest']}，之後缺 " + "、".join(map(str, r["stale"])))
    if r["partial"]:
        parts.append("只抓到一部分 " + "、".join(f"{d}（{n} 筆）" for d, n in r["partial"]))
    bad_days = sorted(set(r["missing"]) | set(r["stale"]) | {d for d, _ in r["partial"]})
    if bad_days and len(bad_days) <= OFFICIAL_BACKFILL_MAX_DAYS:
        step = f"python main.py --backfill-official {bad_days[0]}"
    else:
        step = ("python main.py --backfill-yf 20 --workers 3"
                "（20 個月，整段換成 Yahoo 資料，先看 CLAUDE.md「資料跑掉時」；要 Cody 同意）")
    return _result("行情", "fail", "；".join(parts), step)


def check_chips(con, now: datetime, ids_by_market: dict, is_trading=calendar_status) -> dict:
    msgs = chips_freshness(con, now.date(), ids_by_market, is_trading=is_trading)
    if not msgs:
        return _result("籌碼", "ok", "三大法人／融資／外資持股都在 1 個交易日內")
    return _result("籌碼", "fail", "；".join(msgs), "python main.py --backfill-chips 14")


def check_shareholder(con, today: date) -> dict:
    latest = _latest(con, "shareholder", "date")
    if latest is None:
        return _result("集保", "fail", "shareholder 沒有資料", "python main.py --backfill-shareholder 4")
    lag = (today - latest).days
    if lag > SHAREHOLDER_MAX_LAG_DAYS:
        return _result("集保", "warn", f"最新 {latest}（{lag} 天前）", "python main.py --backfill-shareholder 4")
    return _result("集保", "ok", f"最新 {latest}")


def _months_behind(latest: date, today: date) -> int:
    return (today.year - latest.year) * 12 + today.month - latest.month


def check_monthly(con, today: date, name: str, table: str, col: str, step: str) -> dict:
    latest = _latest(con, table, col)
    if latest is None:
        return _result(name, "fail", f"{table} 沒有資料", step)
    behind = _months_behind(latest, today)
    if behind > MONTHLY_MAX_LAG_MONTHS or (behind == MONTHLY_MAX_LAG_MONTHS and today.day > MONTHLY_DUE_DAY):
        return _result(name, "warn", f"最新 {latest:%Y-%m}（落後 {behind} 個月）", step)
    return _result(name, "ok", f"最新 {latest:%Y-%m}")


def check_insider(con, today: date, universe_ids: set) -> dict:
    """董監持股看「該到齊的月份」有幾檔，不只看最新月份（2026-11：10 月只有 17 檔，只看最新月份會判成正常）。"""
    month = target_month(today)
    have = {r[0] for r in con.execute(
        "SELECT DISTINCT stock_id FROM insider_holdings WHERE report_date = ?", [month]).fetchall()} & universe_ids
    if not is_complete(len(have), len(universe_ids)):
        return _result("董監持股", "warn",
                       f"{month:%Y-%m} 只有 {len(have)} 檔（股票池 {len(universe_ids)}，要 {COMPLETE_RATIO:.0%}）",
                       "python main.py --update-insider-holdings（只補缺的股票，約每檔 1～2 秒）")
    return _result("董監持股", "ok", f"{month:%Y-%m} 有 {len(have)} 檔")


def check_close_source(con, now: datetime, data_dir: Path) -> dict:
    """收盤檔是不是官方收盤、資料庫有沒有跟收盤檔不同。今天 18 點前還是盤中報價，不算。"""
    as_of = now.date() if now.hour >= PRICE_READY_HOUR else now.date() - timedelta(days=1)
    files = sorted(p for p in (Path(data_dir) / "daily_prices").glob("????-??-??.csv")
                   if p.stem <= as_of.isoformat())[-CLOSE_SOURCE_DAYS:]
    if not files:
        return _result("收盤來源", "ok", "沒有收盤檔可比對，略過")
    unofficial = [p.stem for p in files if not is_official_csv(p)]
    differs = []
    for p in files:
        saved = pd.read_csv(p, dtype={"stock_id": str}, usecols=["stock_id", "close"])
        db = con.execute("SELECT stock_id, close AS db_close FROM daily_prices WHERE date = ?", [p.stem]).df()
        both = saved.merge(db, on="stock_id", how="outer")      # 只有一邊有的也算不同（盤中殘留、漏匯）
        n = int((~((both["close"] - both["db_close"]).abs() <= 1e-6)).sum())
        if n:
            differs.append(f"{p.stem}（{n} 檔）")
    parts = []
    if unofficial:
        parts.append(f"{len(unofficial)} 天存的不是官方收盤：" + "、".join(unofficial[:3]) + ("…" if len(unofficial) > 3 else "")
                     + f"（最近 {unofficial[-1]}）")
    if differs:
        parts.append("資料庫跟收盤檔不同：" + "、".join(differs[:5]))
    if parts:
        step = (f"python main.py --backfill-official {unofficial[0]}（改正式資料，要 Cody 同意）" if unofficial
                else "python main.py --reimport（要 Cody 同意）")
        return _result("收盤來源", "fail", "；".join(parts), step)
    return _result("收盤來源", "ok", f"近 {len(files)} 個收盤檔都是官方收盤，資料庫一致")


def _page_day(path: Path) -> date | None:
    """頁首標的資料日期（Kell 掃描讀 date 欄）；讀不到回 None。"""
    try:
        text = path.read_text(encoding="utf-8")
        if path.suffix == ".json":
            return date.fromisoformat(json.loads(text)["date"])
        found = re.search(r'class="ui-date"><strong>[^<]*</strong><span>(\d{4}-\d{2}-\d{2})', text)
        return date.fromisoformat(found.group(1)) if found else None
    except (OSError, ValueError, KeyError, TypeError):
        return None


def check_page_dates(con, now: datetime, docs: Path) -> dict:
    """行情有更新、頁面卻停在前一交易日（2026-12-28）。18 點前收盤那輪還沒跑完，只要求到前一天。"""
    if not Path(docs).exists():
        return _result("頁面日期", "ok", f"找不到 {docs}，略過")
    as_of = now.date() if now.hour >= PRICE_READY_HOUR else now.date() - timedelta(days=1)
    expected = con.execute("SELECT max(date) FROM daily_prices WHERE date <= ?", [as_of]).fetchone()[0]
    if expected is None:
        return _result("頁面日期", "ok", "沒有行情可比對，略過")
    expected = pd.Timestamp(expected).date()
    days = {name: _page_day(Path(docs) / name) for name in (*CLOSE_PAGES, "stocks/_kell.json")}
    behind = [f"{name}（{day or '讀不到日期'}）" for name, day in days.items() if day is None or day < expected]
    if behind:
        return _result("頁面日期", "fail", f"行情已到 {expected}，這些還沒跟上：" + "、".join(behind),
                       "先看 logs/run.log 收盤那輪為什麼沒產，再重跑 python main.py（要 Cody 同意）")
    return _result("頁面日期", "ok", f"收盤頁面都到 {expected}")


def check_page_shell(docs: Path) -> dict:
    """已經上線的頁面頁首是不是最新版：12/01 修好頁首，每週籌碼頁跟歷史存檔不會重產，一直是舊的（2026-12-05 Cody）。
    驗收要看實際檔案，不是只看產生器測試。"""
    from export.page_shell import stale_pages
    if not Path(docs).exists():
        return _result("頁首版本", "ok", f"找不到 {docs}，略過")
    stale = stale_pages(docs)
    if stale:
        names = "、".join(str(p.relative_to(docs)) for p in stale[:5]) + ("…" if len(stale) > 5 else "")
        return _result("頁首版本", "warn", f"{len(stale)} 頁頁首不是最新版：{names}",
                       "python scripts/refresh_page_shell.py（只換頁首與共用樣式，內容不動）")
    return _result("頁首版本", "ok", "全部頁面都是最新版")


def load_ids_by_market(universe_path: Path) -> dict:
    df = pd.read_csv(universe_path, dtype={"stock_id": str}, encoding="utf-8-sig")
    return {ex: set(g["stock_id"]) for ex, g in df.groupby("exchange")}


def run(data_dir: Path, now: datetime, universe_path: Path = ROOT / "data" / "stock_universe.csv") -> list[dict]:
    is_trading = partial(calendar_status, path=data_dir / "trading_calendar.csv")
    con = duckdb.connect(str(data_dir / "screener.db"), read_only=True)
    try:
        today = now.date()
        ids_by_market = load_ids_by_market(universe_path)
        return [
            check_prices(con, now, is_trading),
            check_close_source(con, now, data_dir),
            check_chips(con, now, ids_by_market, is_trading),
            check_shareholder(con, today),
            check_monthly(con, today, "月營收", "monthly_revenue", "revenue_month",
                          "python main.py --update-fundamentals"),
            check_insider(con, today, set().union(*ids_by_market.values())),
            check_page_dates(con, now, data_dir.parent / "docs"),
            check_page_shell(data_dir.parent / "docs"),
        ]
    finally:
        con.close()


def exit_code(results: list[dict]) -> int:
    statuses = {r["status"] for r in results}
    return 2 if "fail" in statuses else 1 if "warn" in statuses else 0


def main(argv: list[str] | None = None) -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    p = argparse.ArgumentParser(description="資料健康檢查（只讀）")
    p.add_argument("--json", action="store_true", help="輸出 JSON（給 agent）")
    p.add_argument("--data-dir", type=Path, default=ROOT / "data", help="放 screener.db 的資料夾")
    args = p.parse_args(argv)
    if not (args.data_dir / "screener.db").exists():
        print(f"找不到 {args.data_dir / 'screener.db'}；dev 資料夾沒有 data/，"
              r"請加 --data-dir C:\Users\Cody\Desktop\tw-sector-tracker\data")
        return 2
    try:
        results = run(args.data_dir, datetime.now())
    except duckdb.IOException as exc:
        if not _is_lock_error(exc):
            raise
        print("DB 正被排程寫入（盤中一輪約 2.5 分鐘），稍後再跑。")
        return 3
    code = exit_code(results)
    if args.json:
        print(json.dumps({"exit_code": code, "checks": results}, ensure_ascii=False, indent=2))
        return code
    icon = {"ok": "✅", "warn": "⚠️", "fail": "❌"}
    for r in results:
        print(f"{icon[r['status']]} {r['name']}：{r['detail']}")
        if r["next_step"]:
            print(f"   → {r['next_step']}")
    return code


if __name__ == "__main__":
    sys.exit(main())
