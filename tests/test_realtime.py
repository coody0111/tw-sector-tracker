import scrapers.realtime as rt_mod
# tests/test_realtime.py
"""即時行情（mis.twse.com.tw）解析測試。

回歸來源（2026-08-31 全庫稽核）：76 筆 close 落在同一列的 [low, high] 之外，
全部是 volume ≤ 14 的冷門股。成因是 `_best_price()` 在 z="-"（無最近成交）時
退而取買賣五檔的**掛單價**——對漲停鎖死正確，對「當天幾乎沒成交」則會拿掛單價
當收盤價，跟 OHLC 不同源，change_pct 因此失真。
"""
from unittest.mock import MagicMock, patch

from scrapers.realtime import (
    _best_price,
    _clamp_to_day_range,
    _field,
    fetch_realtime_prices,
)


def test_clamp_pulls_price_back_into_day_range():
    """本回歸的主角：8101 當天唯一 1 張成交在 12.4，掛單價 11.55 不該當成收盤價。"""
    assert _clamp_to_day_range(11.55, high=12.4, low=12.4) == 12.4
    assert _clamp_to_day_range(13.0, high=12.4, low=12.0) == 12.4   # 高於當日最高
    assert _clamp_to_day_range(11.0, high=12.4, low=12.0) == 12.0   # 低於當日最低


def test_clamp_leaves_normal_price_untouched():
    """價格本來就在區間內時不能被動到。"""
    assert _clamp_to_day_range(12.2, high=12.4, low=12.0) == 12.2
    assert _clamp_to_day_range(12.4, high=12.4, low=12.0) == 12.4   # 邊界
    assert _clamp_to_day_range(12.0, high=12.4, low=12.0) == 12.0


def test_clamp_noop_when_no_trades_that_day():
    """完全沒成交時 h/l 是 None，維持原本的掛單價 fallback，不能亂夾。"""
    assert _clamp_to_day_range(11.55, high=None, low=None) == 11.55
    assert _clamp_to_day_range(11.55, high=12.4, low=None) == 11.55
    assert _clamp_to_day_range(11.55, high=None, low=12.0) == 11.55


def test_clamp_ignores_inverted_range():
    """high < low 代表來源資料本身異常，不要據此改動價格。"""
    assert _clamp_to_day_range(11.55, high=10.0, low=12.0) == 11.55


def test_field_parses_and_rejects_placeholders():
    item = {"o": "1,234.5", "h": "-", "l": "", "z": "abc"}
    assert _field(item, "o") == 1234.5
    assert _field(item, "h") is None
    assert _field(item, "l") is None
    assert _field(item, "z") is None
    assert _field(item, "missing") is None


def _patch_session(msg_array):
    """patch 掉 requests.Session()——realtime.py 用的是 session.get，
    不是 requests.get；patch 錯目標會讓測試真的打 mis.twse.com.tw。"""
    resp = MagicMock()
    resp.json.return_value = {"msgArray": msg_array}
    session = MagicMock()
    session.get.return_value = resp
    return patch("scrapers.realtime.requests.Session", return_value=session)


def test_fetch_realtime_prices_clamps_close_and_keeps_change_consistent():
    """端到端：無成交價（z="-"）＋ 買方掛單低於當日區間時，
    寫出的 close 要是 12.4（當日成交價），change_pct 要跟著一起修正。"""
    item = {
        "c": "8101", "n": "測試股",
        "z": "-",                      # 無最近成交 → 會走五檔 fallback
        "b": "11.55_11.50_11.45",      # 買方掛單（低於當日成交區間）
        "o": "12.4", "h": "12.4", "l": "12.4",
        "y": "12.0",                   # 昨收
        "v": "1", "t": "13:30:00",
    }
    with _patch_session([item]), patch("scrapers.realtime.time.sleep"):
        df = fetch_realtime_prices(["8101"])

    assert len(df) == 1
    row = df.iloc[0]
    assert row["close"] == 12.4, "收盤價應夾回當日成交區間，不是買方掛單 11.55"
    assert row["low"] <= row["close"] <= row["high"], "close 必須落在 [low, high] 內"
    # change 要用夾回後的價格算：12.4 - 12.0 = 0.4
    assert row["change"] == 0.4
    assert row["change_pct"] == 3.33


def test_fetch_realtime_prices_keeps_limit_up_lock_behaviour():
    """漲停鎖死（z="-"、買方掛在漲停價）仍要取得漲停價——這是 _best_price
    五檔 fallback 存在的理由，不能被這次的夾取修掉。"""
    item = {
        "c": "2330", "n": "台積電",
        "z": "-",
        "b": "1100.0_1099.0",          # 買方掛在漲停價
        "o": "1050.0", "h": "1100.0", "l": "1045.0",
        "y": "1000.0",
        "v": "50000", "t": "13:30:00",
    }
    with _patch_session([item]), patch("scrapers.realtime.time.sleep"):
        df = fetch_realtime_prices(["2330"])

    row = df.iloc[0]
    assert row["close"] == 1100.0, "漲停價仍應取得，夾取不該影響這條路徑"
    assert row["change_pct"] == 10.0


def test_best_price_prefers_last_trade():
    """有最近成交價時直接用它，不走五檔。"""
    assert _best_price({"z": "12.35", "b": "11.55_11.50"}) == 12.35


def test_best_price_skips_zero_and_falls_back():
    """price=0 表示尚未開盤/停牌，要繼續往下 fallback。"""
    assert _best_price({"z": "0", "b": "11.55_11.50"}) == 11.55
    assert _best_price({"z": "-", "b": "-", "a": "-", "h": "12.4"}) == 12.4
    assert _best_price({"z": "-", "b": "-", "a": "-", "h": "-", "o": "12.0"}) == 12.0
    assert _best_price({"z": "-", "b": "-", "a": "-", "h": "-", "o": "-"}) is None


def _item(sid="2330"):
    return {"c": sid, "n": "測試", "z": "100", "o": "99", "h": "101", "l": "98", "y": "98",
            "v": "10", "t": "13:30:00", "d": "20261030"}


def test_failed_batch_is_retried_then_succeeds():
    """2026-10-30：mis 逾時變多，失敗批次要重試（原本直接跳過，少抓一批就少 ~80 檔）。"""
    import requests
    resp = MagicMock()
    resp.json.return_value = {"msgArray": [_item()]}
    session = MagicMock()
    session.get.side_effect = [MagicMock(), requests.exceptions.ReadTimeout("slow"), resp]   # 初始化、逾時、成功
    with patch("scrapers.realtime.requests.Session", return_value=session), \
         patch("scrapers.realtime.time.sleep") as slept:
        df = fetch_realtime_prices(["2330"])
    assert list(df["stock_id"]) == ["2330"] and slept.call_args_list[0].args[0] == 2


def test_batch_gives_up_after_retries():
    import requests
    session = MagicMock()
    session.get.side_effect = ([MagicMock()] + [requests.exceptions.ReadTimeout("slow")] * 3
                               + [MagicMock(), requests.exceptions.ReadTimeout("slow")])
    with patch("scrapers.realtime.requests.Session", return_value=session), patch("scrapers.realtime.time.sleep"):
        df = fetch_realtime_prices(["2330"])
    # 初始化＋1 次＋重試 2 次；最後補抓一輪：重新暖身＋1 次（2026-12-02）
    assert df.empty and session.get.call_count == 1 + 3 + 2


def test_failed_batch_recovered_in_second_pass():
    """第 1 批最常失敗（股票池前 80 檔＝AI伺服器／IC封裝／AI晶片），全部抓完後重新暖身再補抓一次（2026-12-02）。"""
    import requests
    ok = MagicMock()
    ok.json.return_value = {"msgArray": [_item("2330")]}
    second = MagicMock()
    second.json.return_value = {"msgArray": [_item("2317")]}
    session = MagicMock()
    session.get.side_effect = ([MagicMock()] + [ValueError("Expecting value")] * 3   # 初始化、第 1 批 3 次都不是 JSON
                               + [second]                                             # 第 2 批成功
                               + [MagicMock(), ok])                                   # 重新暖身、補抓第 1 批成功
    ids = [f"{i:04d}" for i in range(rt_mod._BATCH)] + ["2317"]
    with patch("scrapers.realtime.requests.Session", return_value=session), patch("scrapers.realtime.time.sleep"):
        df = fetch_realtime_prices(ids, slot=0)
    assert sorted(df["stock_id"]) == ["2317", "2330"]


def test_batch_order_rotates_so_every_batch_leaves_the_failing_slots():
    """12/02～12/03 送出順序最前 3 批、最後 3 批幾乎輪輪失敗：每輪換起點，連續幾輪內每一批都要輪到中間（2026-12-03）。"""
    from scrapers.realtime import _batch_order
    for total in (1, 2, 13, 14):
        for slot in range(5):
            assert sorted(_batch_order(total, slot)) == list(range(1, total + 1))
    assert _batch_order(14, 0)[0] == 1
    starts = {_batch_order(14, s)[0] for s in range(14)}
    assert starts == set(range(1, 15))                                  # 14 輪走過每個起點
    bad = lambda order: set(order[:3]) | set(order[-3:])                # 會失敗的送出位置
    for b in range(1, 15):                                              # 每一批連續 3 輪內至少一次在中間
        assert any(b not in bad(_batch_order(14, s)) for s in range(3)), b


def test_fetch_follows_rotated_order_and_stamps_fetched_at(caplog):
    """送批次照 _batch_order；每列帶 fetched_at（實際抓的時間），time 照樣是 mis 的最後成交時間。"""
    import json as _json
    sent = []

    def fake_get(url, params=None, **kw):
        resp = MagicMock()
        if params:
            sid = params["ex_ch"].split("|")[0][4:-3]
            sent.append(sid)
            resp.json.return_value = {"msgArray": [{**_item(sid), "t": "09:08:47"}]}
        return resp
    session = MagicMock()
    session.get.side_effect = fake_get
    B = rt_mod._BATCH
    ids = [f"{i:04d}" for i in range(B * 3)]                            # 3 批
    with patch("scrapers.realtime.requests.Session", return_value=session), patch("scrapers.realtime.time.sleep"), \
         caplog.at_level("INFO", logger="scrapers.realtime"):
        df = fetch_realtime_prices(ids, slot=1)
    assert sent == [f"{2 * B:04d}", "0000", f"{B:04d}"]                 # 3 批步長 2：起點第 3 批
    assert "slot 1，送出順序 3、1、2" in caplog.text
    row = df.iloc[0]
    assert row["time"] == "09:08:47" and len(row["fetched_at"]) == 8 and row["fetched_at"] != row["time"]


def test_warm_up_retries_once():
    import requests
    from scrapers.realtime import _warm_up
    session = MagicMock()
    session.get.side_effect = [requests.exceptions.ConnectionError("x"), MagicMock()]
    with patch("scrapers.realtime.time.sleep"):
        _warm_up(session)
    assert session.get.call_count == 2


def test_no_more_retries_after_budget_used_up():
    """整輪超過 RETRY_BUDGET_SEC 後失敗批次不再重試（Debugger 2026-10-30：最壞耗時 481 秒）。"""
    import requests
    session = MagicMock()
    session.get.side_effect = [MagicMock()] + [requests.exceptions.ReadTimeout("slow")] * 10
    clock = _clock([0.0, 150.0])          # 開始 → 第一批時已超過重試預算 90 秒（還沒到整體期限 220 秒）
    with patch("scrapers.realtime.requests.Session", return_value=session), \
         patch("scrapers.realtime.time.sleep"), patch("scrapers.realtime.time.monotonic", side_effect=clock):
        fetch_realtime_prices(["2330"])
    assert session.get.call_count == 1 + 1                          # 初始化＋只試 1 次


def test_fetch_realtime_prices_skips_stock_with_no_trade_at_all():
    """整天沒成交（z、o、h、l 都是 -，量 0）：不寫列，不能拿買方掛單 13.20 當收盤（2026-11-03 3064 泰偉）。"""
    item = {
        "c": "3064", "n": "泰偉", "z": "-", "b": "13.20_", "a": "14.60_",
        "o": "-", "h": "-", "l": "-", "y": "14.60", "v": "0", "t": "13:30:00",
    }
    traded = {"c": "2330", "n": "台積電", "z": "1000.0", "o": "990.0", "h": "1001.0", "l": "985.0",
              "y": "995.0", "v": "30000", "t": "13:30:00"}
    with _patch_session([item, traded]), patch("scrapers.realtime.time.sleep"):
        df = fetch_realtime_prices(["3064", "2330"])
    assert list(df["stock_id"]) == ["2330"]


def test_second_pass_skipped_when_first_round_slow_and_stops_at_deadline():
    """補抓算進總預算：第一輪超過 120 秒不補；補抓途中超過 220 秒就停（Debugger 2026-12-02：最壞貼著 540 秒）。"""
    import requests
    import scrapers.realtime as rt
    session = MagicMock()
    session.get.side_effect = [MagicMock()] + [requests.exceptions.ReadTimeout("slow")] * 2
    clock = _clock([0.0, 150.0])          # 第一輪就超過 120 秒 → 不補抓
    ids = [f"{i:04d}" for i in range(2 * rt_mod._BATCH)]
    with patch("scrapers.realtime.requests.Session", return_value=session), patch("scrapers.realtime.time.sleep"),          patch("scrapers.realtime.time.monotonic", side_effect=clock):
        rt.fetch_realtime_prices(ids)
    assert session.get.call_count == 1 + 2                          # 初始化＋兩批各 1 次，不補抓

    session = MagicMock()
    session.get.side_effect = ([MagicMock()] + [requests.exceptions.ReadTimeout("slow")] * 2
                               + [MagicMock(), requests.exceptions.ReadTimeout("slow")])
    clock = _clock([0.0] + [100.0] * 6 + [300.0])   # 第一輪 100 秒（每批：期限判斷＋重試判斷）→ 補第 1 批 → 第 2 批前已 300 秒
    with patch("scrapers.realtime.requests.Session", return_value=session), patch("scrapers.realtime.time.sleep"),          patch("scrapers.realtime.time.monotonic", side_effect=clock):
        rt.fetch_realtime_prices(ids)
    assert session.get.call_count == 1 + 2 + 2                      # 重新暖身＋只補 1 批


def test_known_exchange_sends_single_prefix_and_reasks_unanswered_with_both():
    """12/22：mis 盤中擋大請求。知道市場只帶一個前綴；成功批次裡 API 沒回的股票（市場欄過期）最後兩個前綴都帶重問。"""
    sent = []

    def fake_get(url, params=None, **kw):
        resp = MagicMock()
        if params:
            sent.append(params["ex_ch"])
            codes = [x.split("_")[1][:-3] for x in params["ex_ch"].split("|")]
            items = [_item(c) for c in dict.fromkeys(codes) if c != "6488" or "tse_6488.tw" in params["ex_ch"]]
            resp.json.return_value = {"msgArray": items}
        return resp
    session = MagicMock()
    session.get.side_effect = fake_get
    exch = {"2330": "TWSE", "8069": "TPEx", "6488": "TPEx"}            # 6488 假裝已轉上市，otc_ 問不到
    with patch("scrapers.realtime.requests.Session", return_value=session), patch("scrapers.realtime.time.sleep"):
        df = fetch_realtime_prices(["2330", "8069", "6488", "9999"], exchanges=exch)
    assert sent[0] == "tse_2330.tw|otc_8069.tw|otc_6488.tw|tse_9999.tw|otc_9999.tw"
    assert sent[1] == "tse_6488.tw|otc_6488.tw"
    assert sorted(df["stock_id"]) == ["2330", "6488", "8069", "9999"]


def test_first_pass_stops_sending_after_deadline():
    """小批次變多：全逾時時第一輪也不能超過 FETCH_DEADLINE_SEC。"""
    import requests
    session = MagicMock()
    session.get.side_effect = [MagicMock()] + [requests.exceptions.ReadTimeout("slow")] * 50
    clock = _clock([0.0, 1000.0])
    ids = [f"{i:04d}" for i in range(5 * rt_mod._BATCH)]
    with patch("scrapers.realtime.requests.Session", return_value=session), patch("scrapers.realtime.time.sleep"),          patch("scrapers.realtime.time.monotonic", side_effect=clock):
        df = fetch_realtime_prices(ids)
    assert df.empty and session.get.call_count == 1                   # 只有暖身，一批都沒送


def _clock(values):
    """time.monotonic 假時鐘：照順序回，用完一直回最後一個。"""
    it = iter(values)
    last = [values[-1]]

    def tick():
        try:
            last[0] = next(it)
        except StopIteration:
            pass
        return last[0]
    return tick
