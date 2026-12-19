"""日報、推薦頁及其存檔共用的相對日期註記。"""
from datetime import date, timedelta
import re

from config import is_trading_day


def dated_copy(html: str, day: str) -> str:
    """只替換報告模板的固定詞組，不更動個股名稱、腳本或已加日期的文案。"""
    try:
        d = date.fromisoformat(str(day))
    except ValueError:
        return html
    tomorrow = d + timedelta(days=1)
    nxt = tomorrow
    while not is_trading_day(nxt.isoformat()):
        nxt += timedelta(days=1)
    today = f"（{d:%m/%d}）"
    following = f"（{nxt:%m/%d}）"
    opening = ("明天" if nxt == tomorrow else "次一交易日") + following
    watch = ("明日" if nxt == tomorrow else "次一交易日") + following
    html = html.replace('明天開盤', opening + '開盤').replace('明日觀察', watch + '觀察')
    html = html.replace('id="rp-wk">本週籌碼</h2>', f'id="rp-wk">本週籌碼（截至 {d}）</h2>')
    return re.sub(r"(今天|今日)(?=新訊號|沒有|漲停|收漲|收盤|漲幅|量 ÷|的價位|</(?:span|th)>|重點)",
                  lambda m: m[0] + today, html)
