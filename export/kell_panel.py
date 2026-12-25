"""形態頁的收盤篩選。只嵌入圖卡欄位，走勢沿用圖牆延遲載入。"""
from html import escape

from export.pattern_wall import card
from processors.kell_scan import RULES


RULE_DESCRIPTIONS = {
    "爆量": "成交量超過前 20 日均量 3 倍，並採用 Kell 提過的選配，只留上漲股。",
    "跳空": "開盤比前收高至少 3%，除權息、減資日改比參考價。",
    "強勢": "加權指數下跌，個股當日上漲。",
    "翻倍": "還原收盤較去年最後交易日上漲超過 100%。",
    "52 週新高": "當日還原最高價達近 52 週新高。",
    "符合 2 套以上（本專案加的）": "同時符合至少兩套篩選。Kell 分開看各套名單。",
}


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
      波幅以還原真實波幅除以前收，與前 20 日平均比較。週線距 10 週 EMA 達 7% 算延伸。</p>
    </details>
    <div class="wall-grid">{''.join(cards)}</div>"""
