"""每日報告的「本週籌碼」段落（集保資料日那份報告才有）＋舊版每週籌碼頁的連結維護。

2026-12-06 Cody：每週籌碼不再單獨出頁，併進週五（集保資料日）的每日報告。
- docs/weekly/*.html 舊版週報（2026-10-30～12-04）原封不動；對應那天的每日報告放「當週籌碼（舊版）→」。
  那幾份報告已經產好、不會重產，由 sync_weekly_links() 每次推薦發布時補上（冪等）。
- docs/weekly.html 改成轉到最新一份週報所在的每日報告（reports/<日期>.html#weekly）。
"""
import re
from pathlib import Path

from export.formatting import format_price
from export.recommend_generator import _e
from export.report_generator import _dir
from recommend.weekly_chips import DANGER, WATCH

SECTION_ID = "weekly"         # 報告裡本週籌碼段落的錨點；週一～四的「最新週報 →」連到這裡


def _signed(v, fmt: str = "+.2f", suffix: str = "") -> str:
    if v is None:
        return '<td class="r">—</td>'
    return f'<td class="r {_dir(v)}">{format(v, fmt).replace("-", "−")}{suffix}</td>'


def _minus(v: float) -> str:
    return f"{v:.2f}".replace("-", "−")


def _plain(v: int) -> str:
    return f'<td class="r">{v}</td>'.replace("-", "−")


def _table(head: list, rows: list, left: int = 1, nosort: bool = False) -> str:
    th = "".join(("<th>" if i < left else '<th class="r">') + f"{_e(h)}</th>" for i, h in enumerate(head))
    body = "".join(f"<tr>{r}</tr>" for r in rows)
    return f'<div class="tw"><table{" data-nosort" if nosort else ""}><thead><tr>{th}</tr></thead><tbody>{body}</tbody></table></div>'


def index_table(indices: list) -> str:
    """加權、櫃買：收盤、當日、本週（對上週最後收盤）、距季線（60 日線）。每日報告的大盤段落用。"""
    rows = [f'<th>{_e(r["name"])}</th><td class="r">{format_price(r["close"])}</td>{_signed(r["day_pct"], suffix="%")}'
            f'{_signed(r["week_pct"], suffix="%")}{_signed(r["ma60_pct"], suffix="%")}' for r in indices]
    return _table(["指數", "收盤", "當日", "本週", "距季線"], rows) if rows else '<div class="empty">指數資料未到。</div>'


def _futures(w: dict) -> str:
    f = w["futures"]
    head = '<h3 class="sub">台指期</h3>'
    if not f:
        return head + '<div class="empty">台指期資料未到。</div>'
    change = "" if w["futures_oi_change"] is None else f'，比上週 {w["futures_oi_change"]:+,} 口'.replace("-", "−")
    rows = [f'<th>{name}</th>{_signed(int(f[key]), "+,d")}' for name, key in
            (("外資及陸資", "foreign_net"), ("投信", "trust_net"), ("自營商", "dealer_net"))]
    move = f'{int(f["change"]):+,}'.replace("-", "−")
    return (f'{head}{_table(["三大法人", "未平倉淨額（口）"], rows)}<p class="note">外資淨額{_e(change)}。</p>'
            f'<p class="note">{_e(f["contract"])} 一般盤收 {format_price(f["close"])}，漲跌 {move}，'
            f'成交 {int(f["volume"]):,} 口，未平倉 {int(f["open_interest"]):,} 口。</p>')


def _ratio_rows(rows: list) -> list:
    return [f'<th>{_e(r["stock_id"])} {_e(r["stock_name"])}</th><td class="r">{r["balance"]:,.0f}</td><td class="r">{format_price(r["close"])}</td>'
            f'<td class="r">{r["avg"]:,.1f}</td><td class="r">{r["ratio"]:.1f}%</td>' for r in rows]


def _maintenance(m: dict) -> tuple[str, str]:
    """（整體維持率、維持率最低名單）：整體只有三列，跟台指期並排，不然名稱和數字隔太遠。"""
    pct = lambda v: "—" if v is None else f"{v:.1f}%"
    head = ["股票", "融資張數", "收盤", "20 日均價", "維持率（估）"]
    scopes = [f'<th>{n}</th><td class="r">{pct(m[k])}</td>' for n, k in (("全部", "all"), ("上市", "twse"), ("上櫃", "tpex"))]
    lowest = m.get("lowest") or []
    return (f'<h3 class="sub">融資維持率（估）</h3>{_table(["範圍", "維持率（估）"], scopes)}'
            f'<p class="note">{m["n"]} 檔有融資的股票，用融資市值加權；{m["below_watch"]} 檔低於 {WATCH}%，'
            f'{m["below_danger"]} 檔低於 {DANGER}%。</p>',
            f'<h3 class="sub in">維持率最低 {len(lowest)} 檔</h3>'
            + (_table(head, _ratio_rows(lowest)) if lowest else '<div class="empty">沒有融資資料。</div>')
            + '<p class="note">這是估計值，只適合看相對風險，不是真實維持率。官方沒有公布這個數字；公式假設融資成本等於 20 日均價，'
            '成本較低的舊融資實際上會比這裡安全。近 20 日有除權息的股票也會偏低。</p>')


def _holders(title: str, rows: list) -> str:
    body = [f'<th>{_e(r["stock_id"])} {_e(r["stock_name"])}</th><td>{_e(r["meta_sector"])}</td><td class="r">{r["lv12_15_pct"]:.2f}</td>'
            f'{_signed(r["week_chg"])}{_plain(int(r["streak"]))}' for r in rows]
    return f'<h3 class="sub in">{title}</h3>{_table(["股票", "族群", "大戶持股%", "本週增減", "連續週數"], body, left=2)}'


def _pairs(left_title: str, left: list, right_title: str, right: list, key: str, fmt: str) -> str:
    rows = []
    for i in range(max(len(left), len(right))):
        cell = lambda xs, name: (f'<th>{_e(xs[i][name])}</th>{_signed(xs[i][key], fmt)}' if i < len(xs) else '<th></th><td></td>')
        rows.append(cell(left, _name(left)) + cell(right, _name(right)))
    # 左右兩半是兩份各自的名單，整列排序會把另一半打亂（2026-12-05 Debugger 🟡，Cody 選不排序）
    return _table([left_title, "增減", right_title, "增減"], rows, nosort=True)


def _name(xs: list) -> str:
    return "sector" if xs and "sector" in xs[0] else "name"


def _big(w: dict) -> str:
    sectors = (_pairs("族群增加最多", w["sectors_up"], "族群減少最多", w["sectors_down"], "big_chg", "+.2f")
               if w["sectors_up"] or w["sectors_down"] else "")
    return (f'<h3 class="sub">大戶增減</h3><p class="note">大戶是持股 400 張以上，增減單位是百分點；'
            f'連續週數為正代表連增，為負代表連減。</p>{_holders("增加最多 10 檔", w["holders_up"])}'
            f'{_holders("減少最多 10 檔", w["holders_down"])}{"<h3 class=sub>族群大戶增減</h3>" + sectors if sectors else ""}')


def _margin(w: dict) -> str:
    verb = "增加" if w["margin_total"] >= 0 else "減少"
    return (f'<h3 class="sub">本週融資增減</h3><p class="lead">股票池本週{verb} {abs(w["margin_total"]):,} 張。</p>'
            f'{_pairs("融資增加", w["margin_up"], "融資減少", w["margin_down"], "chg", "+,d")}')


def _crash_list(data):
    if not data:
        return ""
    from recommend.weekly_chips import CRASH_GRADE
    grade = CRASH_GRADE
    rows = [f'<th>{_e(r["stock_id"])} {_e(r["stock_name"])}</th>'
            f'<td class="r">{r["lv12_15_pct"]:.2f}%</td>{_signed(r["cum4"])}'
            f'<td class="r" data-v="{r["turn20"]}">{r["turn20"]/10000:,.0f}</td>'
            for r in data["rows"]]
    head = ["個股", "大戶持股", "4 週增幅（百分點）", "20 日均成交值（萬）"]
    more = (f'<details class="crash-rest"><summary style="cursor:pointer;min-height:44px;padding:12px 0">其餘 {len(rows)-20} 檔</summary>'
            f'{_table(head, rows[20:])}</details>') if len(rows) > 20 else ""
    return (f'<div class="crash-week"><h3 class="sub">崩跌週大戶增幅前 10%<br>'
            f'{_e(grade["grade"])}（崩跌週 {grade["weeks"]} 週樣本）</h3>'
            f'<p class="note">截至集保日，{data["pool"]} 檔的 5 日還原報酬中位數 {_minus(data["median_pct"])}%。'
            '大戶持有超過 400 張。股本週變動不超過 0.3%，20 日均成交值至少 3,000 萬元。'
            f'回測日期 {_e(grade["date"])}。</p>'
            f'{_table(head, rows[:20]) if rows else "無符合條件的股票"}{more}</div>')


def weekly_section(w: dict) -> str:
    """集保資料日那份每日報告的「本週籌碼」段落（指數放在大盤段落，這裡不重複）。"""
    end = f'（截至 {_e(w["date"])}）' if w.get("date") else ""
    scope = "上述" if w.get("crash_week") else ""
    points = "".join(f"<li>{_e(p)}</li>" for p in w["points"])
    overall, lowest = _maintenance(w["maintenance"])
    return (f'<section id="{SECTION_ID}" aria-labelledby="rp-wk"><h2 id="rp-wk">本週籌碼{end}</h2>'
            f'<ul class="points">{points}</ul><div class="cols"><div>{_futures(w)}</div><div>{overall}</div></div>{lowest}{_big(w)}{_margin(w)}'
            '<p class="note">指數與融資從本週一起算，大戶是集保資料日對上一個資料日。'
            f'融資與大戶都是股票池合計（約 1,036 檔），不是全市場官方總額。{scope}排行沒有過濾流動性，'
            '小型股可能因為總股數少而變動較大。本段只描述籌碼變化，沒有回測過是否能當買賣依據。</p>'
            f'{_crash_list(w.get("crash_week"))}</section>')


def legacy_section(day: str) -> str:
    """舊版週報（單獨一頁）那幾週：報告裡只放連結。"""
    return (f'<section id="{SECTION_ID}" aria-labelledby="rp-wk"><h2 id="rp-wk">本週籌碼（截至 {_e(day)}）</h2>'
            f'<p><a href="weekly/{day}.html">當週籌碼（舊版）→</a></p></section>')


def latest_line(day: str) -> str:
    """週一～四的報告最下面：連到最新一份週報所在的報告。"""
    return (f'<p class="note" id="latest-weekly">最新週報：'
            f'<a href="reports/{day}.html#{SECTION_ID}">{int(day[5:7])}/{int(day[8:10])} →</a></p>')


_WATCH_SECTION = '<section aria-labelledby="rp-w">'   # 明日觀察；本週籌碼段落插在它前面，跟 report_generator.render 的順序一樣
_REPORT_DATE = re.compile(r"<title>每日報告 (\d{4}-\d{2}-\d{2})</title>")


def redirect_html(day: str) -> str:
    url = f"reports/{day}.html#{SECTION_ID}"
    return ('<!doctype html><html lang="zh-Hant"><head><meta charset="utf-8">'
            f'<meta http-equiv="refresh" content="0; url={url}"><title>每週籌碼</title></head>'
            f'<body><p>每週籌碼已併進每日報告：<a href="{url}">{day} 每日報告</a></p></body></html>')


def sync_weekly_links(docs: Path, latest: str | None = None) -> list[Path]:
    """舊版週報那幾天的每日報告補「當週籌碼（舊版）→」；weekly.html 轉到最新週報。冪等，回傳改了哪些檔。
    latest＝新版最新週報的資料日（data/weekly_chips.json），跟舊版週報日期取較新的。"""
    docs = Path(docs)
    legacy = sorted(p.stem for p in (docs / "weekly").glob("*.html"))
    changed = []
    for page in [docs / "report.html", *sorted((docs / "reports").glob("*.html"))]:
        if not page.exists():
            continue
        html = page.read_text(encoding="utf-8")
        m = _REPORT_DATE.search(html)
        if not m or m[1] not in legacy or f'id="{SECTION_ID}"' in html or _WATCH_SECTION not in html:
            continue
        page.write_text(html.replace(_WATCH_SECTION, legacy_section(m[1]) + _WATCH_SECTION, 1), encoding="utf-8")
        changed.append(page)
    newest = max([d for d in (*legacy, latest) if d], default=None)
    if newest:
        target = docs / "weekly.html"
        html = redirect_html(newest)
        if not target.exists() or target.read_text(encoding="utf-8") != html:
            target.write_text(html, encoding="utf-8")
            changed.append(target)
    return changed
