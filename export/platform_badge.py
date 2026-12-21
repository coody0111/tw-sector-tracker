"""形態與推薦共用的創波段高帶量標示，數據見 2026-12-13 B2 季線上覆核。"""


def platform_badge(card):
    if not card.get("platform_breakout"):
        return ""
    return (
        '<details class="platform-breakout" style="font-size:.8125rem;line-height:1.6">'
        '<summary style="cursor:pointer;min-height:44px;padding:12px 0;font-weight:600">'
        '創波段高帶量（可信，回測 20 日）</summary>'
        '還原收盤漲逾 3%，突破前 120 日最高價。量為前 20 日有成交均量的 2 倍以上（至少 15 日），'
        '前 20 日均成交值 ≥ 1 億元，收盤高低幅度 &gt; 15%，前 60 日漲幅 &lt; 30%。'
        '同股 28 日內只計首次，再篩加權收盤高於含當日 60 日均線。'
        '<p>創波段高帶量在 2020 年 7 月至 2026 年的回測中，20 日超額報酬按月群集 t 2.69。</p></details>'
    )
