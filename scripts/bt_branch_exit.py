"""強勢股分點離場回測（規格 docs/superpowers/specs/2026-12-07-branch-exit.md §8）。

問題：底部收籌碼分點／上漲段推升分點「離場」的強勢股，之後 20 個交易日報酬是不是比沒離場的差。
樣本：2024～2026（2026-12-07 Cody）每週最後一個交易日，用跟頁面同一套 processors/branch_exit 規則。
分點：富邦（scrapers/fubon_branch.py），抓到的存進 branch_ranges，抓過不重抓；--max-requests 用完就停，
再跑一次會從快取續抓。

Cody 在 master 資料夾跑（會寫 data/screener.db 的 branch_ranges）：
    python scripts/bt_branch_exit.py --max-requests 3000
結果寫 notes/<今天>-branch-exit-backtest.md（本機筆記，不進網站）。
"""
import argparse
import logging
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

import duckdb
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from research.verdict import grade, grade_diff  # noqa: E402
from processors.branch_exit import BASE_DAYS, LOOKBACK_DAYS, PERIODS, classify, find_swing  # noqa: E402
from recommend.data import EVENTS_PATH, adj_multiplier, event_factors  # noqa: E402
from scrapers.fubon_branch import FubonFetchError, FubonLayoutError, fetch_range  # noqa: E402
from storage import branch_ranges as br  # noqa: E402
from storage.duck import connect_rw  # noqa: E402

logger = logging.getLogger(__name__)

FORWARD_DAYS = 20                 # 之後幾個交易日的報酬
WINDOW_ROWS = LOOKBACK_DAYS + BASE_DAYS + 20   # 每個樣本只取這麼多列行情給 find_swing（夠切底部）
MAX_CONSECUTIVE_FAILS = 5
FUBON_EARLIEST = date(2021, 11, 15)   # 2026-12-07 實測富邦最早有資料的日子（2021-11-01 已經查無）
FUBON_MEASURED_ON = date(2026, 12, 7)
BACKTEST_START = date(2024, 1, 1)     # 2026-12-07 Cody：回測只看 2024～2026


def history_start(today: date | None = None) -> date:
    """富邦分點最早查得到哪天。看起來是滾動保留，所以從實測那天起每過一天往後推一天。
    DB 行情比這早（2020 起），早於這天的樣本不算，不然「查無」會被當成沒有分點。"""
    today = today or date.today()
    return FUBON_EARLIEST + max(today - FUBON_MEASURED_ON, timedelta(0))


def week_ends(days) -> list:
    """交易日 → 每週（ISO 週）最後一個交易日。"""
    s = pd.Series(sorted(set(days)))
    keys = s.map(lambda d: d.isocalendar()[:2])
    return list(s.groupby(keys).max().sort_values())


def forward_return(closes: pd.Series, i: int, n: int = FORWARD_DAYS):
    """第 i 列收盤之後 n 個交易日的報酬；資料不夠回 None。"""
    if i + n >= len(closes):
        return None
    return round(float(closes.iloc[i + n] / closes.iloc[i] - 1), 6)


def _load_prices(db_path: str, events_path: str | None = None) -> dict:
    """股號 → 行情（date, high, low, close, volume, aclose）。篩強勢股用原始 high/low/close（跟頁面一致）；
    之後的報酬用還原價 aclose（Debugger 🟡2：除權息那 20 天用原始收盤會低估），算法同個股籌碼／推薦。"""
    con = duckdb.connect(db_path, read_only=True)
    try:
        px = con.execute("SELECT stock_id, date, high, low, close, volume FROM daily_prices").df()
    finally:
        con.close()
    px["date"] = pd.to_datetime(px["date"])
    px = px.sort_values(["stock_id", "date"]).reset_index(drop=True)
    try:
        events = pd.read_csv(events_path or EVENTS_PATH, dtype={"stock_id": str})
        px["aclose"] = px["close"] * adj_multiplier(px, event_factors(events, px))
    except FileNotFoundError:
        logger.warning("沒有除權息事件表 %s，報酬用原始收盤", events_path or EVENTS_PATH)
        px["aclose"] = px["close"]
    px["date"] = px["date"].dt.date
    return {sid: g.reset_index(drop=True) for sid, g in px.groupby("stock_id")}


class _Fetcher:
    """branch_ranges 快取＋富邦請求額度。每段抓到就寫進 DB（中斷也不白抓）。"""

    def __init__(self, db_path: str, max_requests: int):
        self.db_path, self.max_requests = db_path, max_requests
        self.requests = self.streak = 0
        con = connect_rw(db_path)
        try:
            br.ensure_table(con)
            cached = br.load(con)
        finally:
            con.close()
        for c in ("start_date", "end_date"):
            cached[c] = pd.to_datetime(cached[c]).dt.date
        self.cache = {k: [r for r in g.to_dict("records") if r["side"] != "none"]
                      for k, g in cached.groupby(["stock_id", "start_date", "end_date"])}

    @property
    def stopped(self) -> bool:
        return self.requests >= self.max_requests or self.streak >= MAX_CONSECUTIVE_FAILS

    def get(self, sid: str, start, end):
        """快取有就回快取；沒有就抓（額度用完或失敗回 None）。"""
        key = (sid, start, end)
        if key in self.cache:
            return self.cache[key]
        if self.stopped:
            return None
        self.requests += 1
        try:
            rows = fetch_range(sid, start, end)
        except (FubonFetchError, FubonLayoutError) as exc:
            self.streak += 1
            logger.warning("分點 %s %s～%s 抓不到：%s", sid, start, end, exc)
            return None
        self.streak = 0
        con = connect_rw(self.db_path)
        try:
            br.save_range(con, sid, start, end, rows, datetime.now())
        finally:
            con.close()
        self.cache[key] = rows
        return rows


def _sample(sid: str, g: pd.DataFrame, i: int, fetcher: _Fetcher, earliest: date):
    """單檔單週 → 樣本 dict；不是強勢股或底部早於富邦資料（earliest）回 False；分點沒抓齊回 None。"""
    swing = find_swing(g.iloc[max(0, i + 1 - WINDOW_ROWS):i + 1])
    if swing is None or swing["periods"]["base"][0] < earliest:
        return False
    ranges = {p: fetcher.get(sid, *swing["periods"][p]) for p in PERIODS}
    if any(v is None for v in ranges.values()):
        return None
    out = classify(ranges["base"], ranges["rally"], ranges["after"])
    return {"date": g.at[i, "date"], "stock_id": sid,
            "bottom_n": len(out["bottom"]), "bottom_exit": out["summary"]["bottom"]["離場"],
            "bottom_hold": out["summary"]["bottom"]["續抱"],
            "pushers_n": len(out["pushers"]), "pushers_exit": out["summary"]["pushers"]["離場"],
            "pushers_hold": out["summary"]["pushers"]["續抱"],
            "ret": forward_return(g["aclose"], i)}


def run(db_path: str, max_requests: int = 3000, start: date | None = None, events_path: str | None = None,
        fubon_earliest: date | None = None) -> dict:
    """start：樣本日最早（預設 2024-01-01，Cody）；fubon_earliest：底部起日最早（預設富邦資料起點）。
    回傳 {"samples": [...], "requests": 這次打富邦幾次, "incomplete": 分點沒抓齊而略過的樣本數}。"""
    prices = _load_prices(db_path, events_path)
    fetcher = _Fetcher(db_path, max_requests)
    start = start or BACKTEST_START
    earliest = fubon_earliest or history_start()
    all_days = sorted({d for g in prices.values() for d in g["date"]})
    samples, incomplete = [], 0
    for t in (d for d in week_ends(all_days) if d >= start):
        for sid, g in prices.items():
            idx = g.index[g["date"] == t]
            if not len(idx) or idx[0] + 1 < LOOKBACK_DAYS:
                continue
            s = _sample(sid, g, int(idx[0]), fetcher, earliest)
            if s is None:
                incomplete += 1
            elif s:
                samples.append(s)
    return {"samples": samples, "requests": fetcher.requests, "incomplete": incomplete}


def _fmt_t(t: float) -> str:
    return "—" if pd.isna(t) else f"{t:.2f}"


def summarize(rows: pd.DataFrame, title: str, diff: tuple[str, str] | None = None) -> str:
    """rows：date, group, ret → 逐年＋全部的 n／平均／中位數／t／等級表（research.verdict，鐵律 8）。
    t＝平均 ≠ 0 的按月群集 t（原始 20 日報酬，不是超額；大盤漲的年份每組都會偏正）。
    diff=(A, B)：表下面多一行「A − B」差距的等級（全部年份，同一條迴歸的按月群集 t）。"""
    rows = rows.dropna(subset=["ret"]).assign(year=lambda d: d["date"].map(lambda x: str(x.year)))
    lines = [f"### {title}", "", "| 年 | 組 | n | 平均 | 中位數 | t | 等級 |", "|---|---|---|---|---|---|---|"]
    for year, part in [*rows.groupby("year"), ("全部", rows)]:
        for grp, g in part.groupby("group"):
            v = grade(g["ret"], g["date"])
            lines.append(f"| {year} | {grp} | {len(g)} | {g['ret'].mean():.2%} | {g['ret'].median():.2%} "
                         f"| {_fmt_t(v['t'])} | {v['label']} |")
    if diff is not None:
        a, b = diff
        v = grade_diff(rows["ret"], rows["date"], rows["group"] == a)
        if v["n_a"] and v["n_b"]:
            lines += ["", f"- **{a} − {b}**（全部年份）：差 {v['mean']:.2%}，t={_fmt_t(v['t'])}，"
                          f"前半 {v['first_half_mean']:.2%}／後半 {v['second_half_mean']:.2%}，等級：**{v['label']}**"
                          f"（n 取較少那組 {v['n']}）"]
    return "\n".join(lines) + "\n"


def report(result: dict) -> str:
    df = pd.DataFrame(result["samples"])
    head = [f"# 強勢股分點離場回測（{date.today()}）", "",
            f"- 樣本 {len(df)} 個（每週最後一個交易日 × 符合強勢股篩選的股票），之後 {FORWARD_DAYS} 個交易日報酬。",
            f"- 這次打富邦 {result['requests']} 次；分點沒抓齊、略過 {result['incomplete']} 個樣本"
            + ("（**未完成**：再跑一次會從快取續抓）" if result["incomplete"] else "") + "。",
            "- t 是按月群集 t（同月樣本殘差先加總，同一檔連續幾週重疊不會灌大 t）；等級照 research/verdict.py："
            "只有「可信」能說有用，其他只能說「方向一致、沒證實」或「沒有證據」。", ""]
    if df.empty:
        return "\n".join(head) + "沒有樣本。\n"
    bottom = df[df["bottom_n"] > 0].assign(group=lambda d: d["bottom_exit"].map(lambda n: "離場≥1家" if n else "沒離場"))
    push = df[df["pushers_n"] > 0].assign(
        group=lambda d: (d["pushers_exit"] / d["pushers_n"]).map(lambda r: "離場過半" if r >= 0.5 else "未過半"))
    return ("\n".join(head) + summarize(bottom, "① 底部收籌碼分點", ("離場≥1家", "沒離場"))
            + "\n" + summarize(push, "② 上漲段推升分點", ("離場過半", "未過半"))
            + "\n" + summarize(_literal(df, "bottom"), "③ 照 §8 字面：離場 vs 續抱（底部收籌碼分點）", ("離場", "續抱"))
            + "\n" + summarize(_literal(df, "pushers"), "④ 照 §8 字面：離場 vs 續抱（上漲段推升分點）", ("離場", "續抱")))


def _literal(df: pd.DataFrame, who: str) -> pd.DataFrame:
    """規格 §8 字面（Cody 12/07 決定跟另外兩種分組一起列）：有離場、沒有續抱 → 離場；有續抱、沒有離場 → 續抱；
    兩種都有或都沒有的樣本不算。"""
    ex, hold = df[f"{who}_exit"] > 0, df[f"{who}_hold"] > 0
    return pd.concat([df[ex & ~hold].assign(group="離場"), df[hold & ~ex].assign(group="續抱")])


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--db", default="data/screener.db")
    ap.add_argument("--out", default=f"notes/{date.today()}-branch-exit-backtest.md")
    ap.add_argument("--start", type=date.fromisoformat, default=None,
                    help=f"樣本日最早（預設 {BACKTEST_START}）；底部早於富邦資料起點的樣本一律不算")
    ap.add_argument("--max-requests", type=int, default=3000, help="這次最多打富邦幾次（約 1 秒一次）")
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    result = run(args.db, args.max_requests, args.start)
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(report(result), encoding="utf-8")
    print(f"樣本 {len(result['samples'])}、打富邦 {result['requests']} 次、未抓齊 {result['incomplete']} → {args.out}")


if __name__ == "__main__":
    from keep_awake import keep_awake  # 跑好幾個小時，中途睡著會卡住（2026-12-08）
    with keep_awake():
        main()
