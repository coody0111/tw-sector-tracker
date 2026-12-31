"""形態頁的收盤篩選。只嵌入圖卡欄位，走勢沿用圖牆延遲載入。"""
from html import escape

from export.formatting import format_price
from export.pattern_wall import card, number
from processors.kell_plan import NO, PLAIN, TOO_WIDE, WIDE
from processors.kell_scan import RULES


RULE_DESCRIPTIONS = {
    "爆量": "成交量超過前 20 日均量 3 倍，並採用 Kell 提過的選配，只留上漲股。",
    "跳空": "開盤比前收高至少 3%，除權息、減資日改比參考價。",
    "強勢": "加權指數下跌，個股當日上漲。",
    "翻倍": "還原收盤較去年最後交易日上漲超過 100%。",
    "52 週新高": "當日還原最高價達近 52 週新高。",
    "符合 2 套以上（本專案加的）": "同時符合至少兩套篩選。Kell 分開看各套名單。",
}


# 進場階段：先說發生什麼，再說關鍵價。名稱沿用 kell_plan.PLAIN
STAGES = {"楔形突破": ("wedge", PLAIN["楔形突破"], "回檔後先窄幅整理，再站回均線。"),
          "EMA 回抽站回": ("retest", PLAIN["EMA 回抽站回"], "站回均線後第一次拉回，守住了。"),
          "底部突破 1": ("base", PLAIN["底部突破"], "在均線附近整理後，第一次往上突破。")}


def _md(day):
    return day[5:10].replace("-", "/")


def _say(pivot, close):
    state = pivot["state"] if pivot else None
    if state in (None, "expired"):
        return "還沒有關鍵價，等縮量小 K 棒出現。"
    if state == "stopped":
        return f"{_md(pivot['stop_day'])} 盤中碰到停損，這次不算了。"
    key, stop = f"{pivot['key']:g}", f"{pivot['stop']:g}"
    where = "關鍵價是整理區最高價" if pivot["kind"] == "base" else "關鍵價是縮量小 K 棒最高價"
    if pivot["distance"] <= 0:
        return f"{where} {key}。停損 {stop} 不低於現價，算不出風險，先等。"
    if state == "broken":
        return f"{where} {key}，{_md(pivot['break_day'])} 收盤已突破{'，目前又跌回它下面' if close is not None and close < pivot['key'] - 1e-9 else ''}。跌到 {stop}{'（突破當天低點）' if pivot['raised'] else ''} 就是看錯了。"
    return f"{where} {key}，收盤突破才看。跌到 {stop} 就是看錯了。"


def _warnings(row):
    pivot, items = row["pivot"], row["items"]
    out = ["漲太遠"] if items.get("延伸") == NO else []
    if pivot and pivot["state"] in ("wait", "broken"):
        distance = pivot["distance"]
        if distance > TOO_WIDE + 1e-9:
            out.append("停損太寬，先等")
        elif distance > WIDE + 1e-9:
            out.append("停損比 Kell 常用的寬")
        if items.get("型態與關鍵價") == NO:
            out.append("已離開關鍵價，不追")
    elif pivot and pivot["state"] == "stopped":
        out.append("已碰停損")
    if row["below"]:
        out.append("還在 10 週線下")
    if not row["liquid"]:
        out.append("成交少" if row["liquid"] is False else "成交量資料 —")
    return out


def _ready_card(row, warnings, live):
    group, name, story = STAGES[row["stage"]]
    sid, change = str(row["stock_id"]), number(row.get("change_pct"))
    tone = "up" if change and change > 0 else "down" if change else "text"
    search = " ".join(escape(str(row.get(k) or "—")) for k in ("stock_id", "stock_name", "meta_sector"))
    return f"""<article class="pattern-card" data-id="{escape(sid)}" data-search="{search}" data-lines="[]"
      data-exchange="{escape(row.get('exchange') or '')}" data-ready="{group}{' key' if live else ''}">
      <a class="wall-open" href="chips.html#stock={escape(sid)}">
        <div class="wall-name"><b>{escape(row.get('stock_name') or '—')}</b> {escape(sid)}
        <strong>{format_price(number(row.get('close_price'))) or '—'}</strong>
        <span style="color:var(--ui-{tone})">{f'{change:+.2f}%' if change is not None else '—'}</span></div>
        <div class="wall-stage"><b>{name}</b><span>{_md(row['stage_day'])}</span><span>{escape(row.get('meta_sector') or '')}</span></div>
        <p class="wall-say">{story}{_say(row['pivot'], number(row.get('close_price')))}</p>
        <div class="wall-plot">讀取走勢中…</div>
        <div class="wall-warn">{''.join(f'<span>{w}</span>' for w in warnings)}</div>
        <div class="wall-sector"><span data-asof></span></div>
      </a></article>"""


def ready_panel(snapshot):
    """Kell 進場階段：名單由 kell_scan.add_stock 依「階段」列挑好，這裡只排序與顯示。"""
    if not snapshot:
        return '<p class="wall-info">Kell 收盤資料 —</p>'
    cards = []
    for row in snapshot["ready"]:
        warnings = _warnings(row)
        live = bool(row["pivot"]) and row["pivot"]["state"] in ("wait", "broken")
        order = (not row["liquid"], not live, len(warnings), -(number(row.get("change_pct")) or 0), str(row["stock_id"]))
        cards.append((order, _ready_card(row, warnings, live)))
    cards.sort(key=lambda c: c[0])
    buttons = "".join(f'<button type="button" value="{value}" aria-pressed="{str(not value).lower()}">{label}<small></small></button>'
                      for value, label in (("", "全部"), ("key", "有關鍵價"), *(s[:2] for s in STAGES.values())))
    name, status, text = snapshot["market_item"]
    body = "".join(c[1] for c in cards) or "<div class='ui-empty'><strong>今天沒有</strong>沒有股票走到 Kell 的進場階段</div>"
    return f"""<p class="wall-market"><b>{escape(name)}</b>　{escape(text)}</p>
    <div class="wall-controls" id="kell-ready"><div role="group" aria-label="進場階段">{buttons}</div></div>
    <p class="wall-info">算到 {escape(_md(snapshot['date']))} 收盤。這些股票走到 Kell 的進場階段，<b>不是買進名單</b>；還沒回測，門檻是本專案定義。成交夠的排前面。</p>
    <details class="wall-info kell-method"><summary>關鍵價怎麼來</summary>
      <p><b>縮量小 K 棒</b>　上升趨勢中靠近均線（2% 內），整根落在前一根範圍內、量比前一天少，它的最高價就是關鍵價。</p>
      <p><b>整理區</b>　沒有可用的小 K 棒、又剛「{PLAIN["楔形突破"]}」時，用站回前 5 天的最高價當關鍵價，最低價再往下一檔當停損。5 天是本專案定義。</p>
      <p>兩種都只有效 5 個交易日。停損距離超過 5% 算寬、超過 8% 先等；高於關鍵價 5% 不追。</p></details>
    <div class="wall-grid">{body}</div>"""


def panel(snapshot):
    if not snapshot:
        return '<p class="wall-info">Kell 收盤資料 —</p>'
    market = snapshot["market"]
    status = ("加權指數 — · 強勢 —" if market is None else
              "今天大盤上漲，不跑強勢篩選" if market > 0 else
              "今天大盤平盤，不跑強勢篩選" if market == 0 else "加權指數下跌")
    date = escape(snapshot["date"][5:].replace("-", "/"))
    buttons = "".join(
        f'<button value="{i}" data-description="{escape(RULE_DESCRIPTIONS[label]) if i else ""}" '
        f'aria-pressed="{str(i == 0).lower()}">{label}</button>'
        for i, label in enumerate(("等整理", *RULES, "符合 2 套以上（本專案加的）")))
    cards = []
    for row in snapshot["rows"]:
        hits = row["patterns"]
        groups = [str(i) for i, rule in enumerate(RULES, 1) if rule in hits]
        if len(hits) >= 2:
            groups.append("6")
        extra = "".join(f"<small>{escape(note)}</small>" for note in row["notes"])
        if row["trigger"]:
            groups.append("all")
            if row["quiet"]:
                groups.append("quiet")
            if row["settling"]:
                groups.append("settling")
            day, age, reason = row["trigger"]
            if age == 0:
                text = f"今天剛{reason}，先觀察"
            else:
                label = "縮量整理 · " if row["quiet"] else ""
                text = f"{label}{day[5:].replace('-', '/')} {reason} {age} 個交易日前"
            extra += f'<span class="kell-trigger">{escape(text)}</span>'
        cards.append(card(row, extra, groups=" ".join(groups)))
    return f"""<p class="wall-info">Kell 算到 {date} 收盤 · {status}</p>
    <div class="wall-controls" id="kell-filters">
      <div id="kell-rules" role="group" aria-label="符合條件">{buttons}</div>
      <div id="kell-layers" role="group" aria-label="等整理分層">
        <button value="quiet" aria-pressed="true">今日縮量整理</button>
        <button value="settling" aria-pressed="false">正在整理</button>
        <button value="all" aria-pressed="false">全部</button>
      </div>
      <button id="kell-week" aria-pressed="false">10 週線上、未延伸</button>
      <strong aria-live="polite" id="kell-count"></strong>
    </div>
    <p class="wall-info" id="kell-description"></p>
    <details class="wall-info kell-method"><summary>篩選條件與來源 · 還沒回測</summary>
      <p><b>Kell 的做法</b>　分開看各套名單，爆量或跳空後持續觀察，留意量縮內縮 K 棒與波動收縮。
      日線約 5%、週線約 7% 是他留意延伸的心理門檻。</p>
      <p><b>Kell 提過的選配</b>　爆量只留當日上漲股。</p>
      <p><b>本專案定義</b>　五套均要求收盤高於 20 元、前 20 日均量大於 500 張。爆量須超過均量 3 倍。
      等整理保留近 40 個交易日最近一次爆量或跳空。前兩層至少隔一個交易日，排除收盤跌停，量低於前 20 日均量，收盤不低於 20 日 EMA。
      內縮 K 棒要靠近均線（2% 內）。
      波幅以還原真實波幅除以前收，與前 20 日平均比較。週線距 10 週 EMA 達 7% 算延伸。</p>
    </details>
    <div class="wall-grid">{''.join(cards)}</div>"""
