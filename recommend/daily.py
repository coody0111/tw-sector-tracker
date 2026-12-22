"""每日推薦：跑所有策略、記成績單、組推薦頁／Telegram 用的 payload（規格 §10）。"""
import duckdb
import pandas as pd

from recommend.cards import build_cards, group_by_sector
from recommend.data import DB_PATH, load_panel
from recommend.features import add_chip_features, add_price_features
from recommend.leaders import leaders
from recommend.market import market_header
from recommend.one_word import ALERT as ONE_WORD_ALERT, locked_keys, one_word_list
from recommend.scorecard import detail, ensure_table, record_signals, refresh, summary
from recommend.backtest import run_trades
from recommend.strategy_pause import month_stats, paused_signal_dates, same_period, status as pause_status
from recommend.streak_watch import streak_watch
from recommend.sector_heat import sector_heat
from recommend.strategies import ALL_STRATEGIES
from recommend.withdraw import mark_withdrawn, withdraw_reasons
from storage.duck import connect_rw

KEEP_DAYS = 3        # C16：推薦在頁面保留 3 個交易日
WARMUP_DAYS = 400    # 日曆天；hi90、MA60、籌碼視窗的預熱
SOLO_ALERT = "族群獨漲"   # 13.13：同族群同日只有 1 檔訊號 +0.34R（PF 1.30），2 檔以上 +1.35～+1.99R；只提醒、不擋


def _sector_counts(features: pd.DataFrame, signals: pd.DataFrame) -> dict:
    """{(訊號日 ISO, 族群): 當天同族群的訊號檔數}。"""
    sector = features.drop_duplicates("stock_id", keep="last").set_index("stock_id")["meta_sector"]
    keys = [(pd.Timestamp(d).date().isoformat(), sector.get(s)) for s, d in zip(signals["stock_id"], signals["date"])]
    return pd.Series(keys, dtype=object).value_counts().to_dict() if keys else {}


def build_payload(features: pd.DataFrame, day: pd.Timestamp, keep_days: int = KEEP_DAYS,
                  paused_dates=frozenset()) -> dict:
    """純函式：new（當天、有效，依族群分組）、active（第 2～N 天有效）、invalid（已失效）、header、
    leaders（近 21 天最強，§10.1）、one_word（近 10 天一字鎖）、signals。卡片在近 21 天個股前 20 名時標 top21，
    推薦日或今天一字鎖時加提醒「一字鎖」。
    paused_dates：加權在季線下的日子（ISO，recommend.regime）：那天的訊號不推薦、不記成績單，頁首照算；
    paused_n＝今天被擋的檔數。"""
    day = pd.Timestamp(day)
    trade_days = sorted(features.loc[features["date"] <= day, "date"].unique())
    window = trade_days[-keep_days:]
    day_n = {pd.Timestamp(d): len(window) - i for i, d in enumerate(window)}
    all_signals = pd.concat([s.scan(features) for s in ALL_STRATEGIES], ignore_index=True)
    paused = all_signals["date"].map(lambda x: pd.Timestamp(x).date().isoformat() in paused_dates).astype(bool)
    # 突破策略暫停（recommend.strategy_pause）：回測用全部訊號（不套季線濾網），最近 3 個已過完的月份都轉正才推薦
    # 只擋暫停那幾天的新訊號；之前已推薦的照樣出卡片（Debugger 12/22 🔴2）
    bt = run_trades(features, all_signals[all_signals["date"] <= day])
    pause = pause_status(month_stats(bt, day))
    stopped = all_signals["date"].isin(paused_signal_dates(bt, all_signals["date"].unique()))
    strategy_paused_n = int(((all_signals["date"] == day) & ~paused & stopped).sum())
    signals = all_signals[~paused & ~stopped]
    recent = signals[signals["date"].isin(window)]
    cards = build_cards(features, recent, day)
    lead = leaders(features, day)
    alone = _sector_counts(features, recent)
    top_ids = {r["stock_id"] for r in lead["stocks"]}
    locked = locked_keys(features, day, keep_days)
    for c in cards:
        c["day_n"] = day_n[pd.Timestamp(c["signal_date"])]
        c["top21"] = c["stock_id"] in top_ids
        if alone.get((c["signal_date"], c["meta_sector"])) == 1:
            c["alerts"].append(SOLO_ALERT)
        if {(c["stock_id"], c["signal_date"]), (c["stock_id"], day.date().isoformat())} & locked:
            c["alerts"].append(ONE_WORD_ALERT)
    valid = [c for c in cards if c["status"] == "有效"]
    return {
        "trade_date": day.date().isoformat(),
        "header": market_header(features, all_signals, day),
        "paused_n": int((paused & (all_signals["date"] == day)).sum()),
        "strategy_pause": pause,
        "strategy_paused_n": strategy_paused_n,
        "new": group_by_sector([c for c in valid if c["day_n"] == 1]),
        "active": sorted([c for c in valid if c["day_n"] > 1], key=lambda c: (c["day_n"], c["stock_id"])),
        "invalid": [c for c in cards if c["status"] == "失效"],
        "leaders": lead,
        "one_word": one_word_list(features, day),
        "streak_watch": streak_watch(features, day),   # 族群連漲觀察名單（不記成績單）
        "heat": sector_heat(features, day),          # 族群熱度（族群績效頁最上方、Telegram 前 5、族群績效排序）
        "signals": signals,
        "bt_trades": bt,                            # 回測同期（成績單比較用，只取實盤有記錄的那幾筆）
    }


def run_daily(day=None, db_path: str = DB_PATH, keep_days: int = KEEP_DAYS, prev_new: list | None = None,
              paused_dates=frozenset()) -> dict:
    """收盤流程用：載入（含預熱）→ 特徵 → payload → 寫成績單。回傳可 JSON 序列化的 payload（含 scorecard）。
    prev_new：集保更新時傳收盤版的今日新訊號卡片；這次已不在訊號裡的列進 payload["withdrawn"]（附理由）、成績單標撤回。"""
    start = None
    if day is not None:
        start = (pd.Timestamp(day) - pd.Timedelta(days=WARMUP_DAYS)).date().isoformat()
    feats = add_chip_features(add_price_features(load_panel(db_path=db_path, start=start)))
    day = pd.Timestamp(day) if day is not None else feats["date"].max()
    payload = build_payload(feats, day, keep_days, paused_dates)
    con = connect_rw(db_path)
    try:
        ensure_table(con)
        signals = payload.pop("signals")
        bt_trades = payload.pop("bt_trades")
        # 記保留期內所有訊號（已存在的會跳過）：某天收盤失敗時，隔天還能補記那天的訊號
        window = sorted(feats.loc[feats["date"] <= day, "date"].unique())[-keep_days:]
        record_signals(con, signals[signals["date"].isin(window)], feats)
        if prev_new:
            still = set(signals.loc[signals["date"] == day, "stock_id"])
            gone = [c for c in prev_new if c["stock_id"] not in still]
            payload["withdrawn"] = withdraw_reasons(feats, day, gone)
            mark_withdrawn(con, gone, day)
        refresh(con, feats)
        payload["scorecard"] = {s.name: summary(con, s.name) for s in ALL_STRATEGIES}
        for s in ALL_STRATEGIES:
            keys = con.execute("SELECT stock_id, CAST(signal_date AS VARCHAR) FROM recommendations WHERE strategy = ?",
                               [s.name]).fetchall()
            mine = bt_trades[bt_trades["strategy"] == s.name] if "strategy" in bt_trades.columns else bt_trades
            payload["scorecard"][s.name]["backtest_same_period"] = same_period(mine, keys)
        big = feats.loc[feats["date"] <= day, "big_date"].max()
        payload["shareholder_date"] = None if pd.isna(big) else pd.Timestamp(big).date().isoformat()   # 集保更新比對用
        names = feats.drop_duplicates("stock_id", keep="last").set_index("stock_id")["stock_name"]
        payload["scorecard_rows"] = {s.name: [{**r, "stock_name": names.get(r["stock_id"], "")}
                                              for r in detail(con, s.name)] for s in ALL_STRATEGIES}
    finally:
        con.close()
    return json_safe(payload)


def json_safe(obj):
    """NaN／numpy 數字轉成 JSON 合法值（NaN → None），瀏覽器 JSON.parse 才不會報錯。"""
    if isinstance(obj, dict):
        return {k: json_safe(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [json_safe(v) for v in obj]
    if isinstance(obj, float) or hasattr(obj, "item"):
        v = obj.item() if hasattr(obj, "item") else obj
        return None if isinstance(v, float) and v != v else v
    return obj
