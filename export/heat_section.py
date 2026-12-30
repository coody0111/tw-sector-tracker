"""族群績效頁（docs/index.html）最上方的「族群熱度」區（2026-11-02 Cody：熱度頁整合進族群績效，重複的丟掉）。

輸入是 recommend.sector_heat.sector_heat 的結果（推薦 payload 的 "heat"）。留下熱度排行表（可展開成員）與進榜／掉出；
原熱度頁的前 3 名卡片跟排行表前 3 列重複，拿掉。「轉熱／退燒」改叫「進榜／掉出」，免得跟方塊上依 5 日報酬算的「增溫／退燒」混在一起。
樣式用 index 自己的 token（--up、--panel…），class 一律 hx- 開頭，不跟 index 既有樣式衝突。
推薦發布（20:00 後）只重寫標記之間這一段與 Top 10 方塊的熱度（patch_index），不重產整個 index。
2026-12-03 Cody「重複的東西不要再造」：原本下方另有一張「族群漲幅」表（今日／3／5／7／14／21 日），跟這張的 5／21 日重疊、
算法又不同。合併成這一張全部族群的表：熱度欄沿用熱度，漲幅欄一律用等權（processors.performance.calc_cumulative_meta）；
展開成員拿掉（跟點族群名稱開的側欄重複），排序交給全站自動排序（ui_theme.SORTABLE_TABLE_JS）。"""
import json
import logging
import re
from datetime import date
from html import escape
from math import isfinite
from pathlib import Path
from decimal import Decimal, ROUND_HALF_UP

from processors.performance import VOLUME_DAYS

START, END = "<!--heat-section:start-->", "<!--heat-section:end-->"
TILE_HEAT_SLOT = "<!--tile-heat--><!--/tile-heat-->"
_TILE_RE = re.compile(r'(<article class="heat-tile"[^>]*? data-meta-name="([^"]*)"[^>]*? data-heat=")[^"]*'
                      r'(".*?<!--tile-heat-->).*?(<!--/tile-heat-->)', re.S)
_HEAT_OPTION_RE = re.compile(r'(<option value="heat">)[^<]*(</option>)')
HEAT_GRADE_PATH = Path(__file__).resolve().parents[1] / "research" / "results" / "heat_v2_grade.json"

# 頁首說明與 Top 10 方塊提示共用這一句
HEAT_FORMULA = "法人買超占比 50%＋21 日漲幅中位數 25%＋上漲家數比例 25%"

HEAT_SECTION_CSS = r"""
.hx .section-head{padding:0 0 8px;align-items:flex-end}
.hx .up{color:var(--up)}.hx .down{color:var(--down)}.hx .muted{color:var(--ink-3)}
.hx-table td[style] .up{color:color-mix(in srgb,var(--up) 88%,var(--ui-text))}
.hx-brief{display:grid;gap:8px;margin:0 0 12px;padding:12px 16px;background:var(--panel);border:1px solid var(--border);border-radius:var(--ui-radius);font-size:.8125rem;color:var(--ink-2);line-height:1.5}
.hx-lead{margin:0;color:var(--ink)}.hx-lead b{font-weight:700}
.hx-mv{display:flex;flex-wrap:wrap;align-items:center;gap:6px}
.hx-mv-k{min-width:4.5em;color:var(--ink-3);font-size:.75rem}
.hx-chip{padding:1px 8px;border:1px solid var(--border-2);border-radius:999px;color:var(--ink);white-space:nowrap}
.hx-chip small{margin-left:4px;color:var(--ink-3);font-size:.75rem}
.hx-how summary{cursor:pointer;color:var(--ink-3);font-size:.75rem;width:max-content}
.hx-how summary:hover,.hx-how summary:focus-visible{color:var(--ink)}
.hx-how ul{margin:6px 0 0;padding-left:1.2em}
.hx-wrap{overflow-x:auto;scroll-padding-inline-start:11rem;background:var(--panel);border:1px solid var(--border);border-radius:var(--ui-radius)}
.table-dates{margin:8px 0;color:var(--ink-2);font-size:.8125rem}
.hx-table :is(th,td):nth-child(2){position:sticky;left:0;z-index:2;background:var(--panel);box-shadow:1px 0 var(--border)}
.hx-table thead th:nth-child(2){z-index:3;background:var(--panel-2)}
.hx-table .hx-name{display:inline-block;width:7.5rem;white-space:normal;overflow-wrap:anywhere;vertical-align:top}
.hx-table .hx-name .muted{white-space:nowrap}
.hx-table{width:100%;border-collapse:separate;border-spacing:0;font-size:.875rem;line-height:1.5;white-space:nowrap}
.hx-table th{padding:8px 7px;background:var(--panel-2);color:var(--ink-2);font-weight:500;text-align:left;border-bottom:1px solid var(--border)}
.hx-table td{padding:7px;border-bottom:1px solid var(--border)}
.hx-table .r{text-align:right}
.hx-table tbody tr:hover>td{background:var(--panel-2)}
.hx-score{color:var(--ink)}
.hx-score[tabindex]{position:relative}
.hx-score:focus-visible{outline:2px solid var(--ui-muted);outline-offset:-2px;z-index:4}
.hx-score:focus-visible::after{content:attr(title);position:absolute;inset-block-start:100%;inset-inline-end:0;width:14rem;max-width:50vw;padding:8px 10px;border:1px solid var(--border-2);border-radius:var(--ui-radius);background:var(--panel-2);color:var(--ink);text-align:left;white-space:normal;font-size:.75rem;font-weight:400;box-shadow:var(--shadow-2)}
.hx-table tr:nth-last-child(-n+2) .hx-score:focus-visible::after{inset-block:auto 100%}
/* 短表上下都放不下完整提示時，讓提示在儲存格內撐開該列。 */
.hx-table tr:nth-child(-n+2):nth-last-child(-n+2) .hx-score:focus-visible::after{position:static;display:block;margin-inline-start:auto}
.hx-name{all:unset;cursor:pointer;font-weight:700;color:var(--ink);white-space:nowrap}
button.hx-name:hover,button.hx-name:focus-visible{color:var(--ink);text-decoration:underline}
.hx-name.off{cursor:default;color:var(--ink-2)}
.hx-name.off small{display:block;white-space:nowrap;color:var(--ink-3);font-size:.75rem;font-weight:400}
.hx-pull{color:var(--ink-2)}
.hx-empty{padding:18px;color:var(--ink-3);background:var(--panel);border:1px solid var(--border);border-radius:var(--ui-radius)}
/* 表格左右捲動的外框會讓 th 的 sticky 失效，改用 HEAT_PIN_JS 複製一列表頭，固定在頁首下緣。 */
.hx-pin{position:sticky;top:max(0px,calc(var(--ui-sticky-top) - 1px));z-index:5;height:0}
.hx-pin-row{display:none;overflow:hidden;background:var(--panel-2);border-bottom:1px solid var(--border-2);font-size:.875rem;line-height:1.5;white-space:nowrap}
.hx-pin.on .hx-pin-row{display:flex}
.hx-pin-cell{flex:none;padding:8px 7px;overflow:hidden;background:var(--panel-2);color:var(--ink-2);font-weight:500;cursor:pointer}
.hx-pin-cell:hover{color:var(--ink);text-decoration:underline}
.hx-pin-cell:nth-child(2){position:sticky;left:0;z-index:1;box-shadow:1px 0 var(--border)}
.hx-pin-cell[data-sort$=ending]{color:var(--ink)}
.hx-pin-cell[data-sort$=ending]::after{content:" ▼";font-size:.75rem}.hx-pin-cell[data-sort=ascending]::after{content:" ▲"}
.hx-name,.hx-score{scroll-margin-top:calc(var(--ui-sticky-top) + 48px)}
@media(min-width:1440px){.hx-table .hx-name{width:auto;white-space:nowrap}.hx-table .hx-name.off small{display:inline;margin-left:4px}}
"""

HEAT_PIN_JS = r"""
// 主表表頭固定：複本只給滑鼠用（aria-hidden），點了轉給原本表頭的排序按鈕；鍵盤與報讀走原表頭。
(function() {
  const box = document.querySelector('.hx-scroller');
  if (!box) return;
  const wrap = box.querySelector('.hx-wrap'), head = box.querySelector('thead');
  const pin = document.createElement('div'), row = document.createElement('div');
  pin.className = 'hx-pin'; pin.setAttribute('aria-hidden', 'true');
  row.className = 'hx-pin-row'; pin.append(row); box.prepend(pin);
  function build() {
    row.style.width = wrap.clientWidth + 'px';
    row.style.marginLeft = wrap.clientLeft + 'px';
    row.replaceChildren(...[...head.rows[0].cells].map(th => {
      const cell = document.createElement('span');
      cell.className = 'hx-pin-cell' + (th.classList.contains('r') ? ' r' : '');
      cell.textContent = th.textContent;
      cell.title = th.title;
      cell.dataset.sort = th.getAttribute('aria-sort') || '';
      cell.style.width = th.getBoundingClientRect().width + 'px';
      cell.style.textAlign = getComputedStyle(th).textAlign;
      cell.onclick = () => { const b = th.querySelector('button'); if (b) b.click(); };
      return cell;
    }));
  }
  function place() {
    const top = parseFloat(getComputedStyle(pin).top) || 0;
    const h = head.getBoundingClientRect(), on = h.top < top && wrap.getBoundingClientRect().bottom > top + h.height * 2;
    if (on && !pin.classList.contains('on')) build();
    pin.classList.toggle('on', on);
    if (on) row.scrollLeft = wrap.scrollLeft;
  }
  const refresh = () => { build(); place(); };
  head.addEventListener('click', () => requestAnimationFrame(refresh));
  wrap.addEventListener('scroll', place, {passive: true});
  window.addEventListener('scroll', place, {passive: true});
  new ResizeObserver(refresh).observe(wrap.querySelector('table'));
  new ResizeObserver(refresh).observe(wrap);
})();
"""

def _e(v) -> str:
    return escape("" if v is None else str(v))


def _signed(v, suffix: str = "%", nd: int = 1, color: bool = True) -> str:
    if v is None:
        return '<span class="muted">—</span>'
    v = float(v)
    if nd == 0:
        v = Decimal(str(v)).to_integral_value(rounding=ROUND_HALF_UP)
    cls = "up" if v > 0 else "down" if v < 0 else "muted"
    text = f'{"+" if v > 0 else "−" if v < 0 else ""}{abs(v):.{nd}f}{suffix}'
    return f'<span class="{cls}">{text}</span>' if color else text


def _ratio(v) -> str:
    return "—" if v is None else f"{v:.0f}%"


def _change_label(s: dict) -> tuple[str, str]:
    """主表與抽屜共用 21 日排名變化文字，顏色只用在主表。"""
    if not s.get("rank") or not s.get("compare_date"):
        return "", "—"
    if s.get("prev_rank") is None:
        return "muted", "新進"
    delta = s["prev_rank"] - s["rank"]
    if delta > 0:
        return "up", f"▲{delta}"
    if delta < 0:
        return "down", f"▼{-delta}"
    return "muted", "持平"


def _change(s: dict) -> str:
    color, label = _change_label(s)
    return f'<span class="{color}">{label}</span>' if color else label


def _status(s: str) -> str:
    return f'<span class="hx-pull">{_e(s)}</span>' if s == "拉回中" else f'<span class="muted">{_e(s)}</span>'


RETURN_COLUMNS = (("pct", "今日"), ("cum3", "3 日"), ("cum5", "5 日"), ("cum7", "7 日"), ("cum14", "14 日"), ("cum21", "21 日"))
HEAT_TINT_CAPS = {"pct": 4, "cum3": 7, "cum5": 9, "cum7": 11, "cum14": 15, "cum21": 18}
HEAT_TINT_RGB = {"up": "255,90,95", "down": "34,197,94", "flat": "138,150,163"}


def returns_rows(today_pct: dict, cum_data: list | None, member_counts: dict | None = None,
                 volume=None, up_counts=None) -> list:
    """族群漲幅列：{meta_name, pct, cum3…cum21, clickable}。today_pct＝族群卡片的今日漲跌（盤中即時），
    卡片沒有的族群（今天沒行情）用 cum1、而且點了打不開側欄（clickable False）。"""
    cum = {r["meta_name"]: r for r in (cum_data or [])}
    counts = member_counts or {}
    # 即使整群沒有今日行情和累積列，也要在快照中保留現有檔數與不可點狀態。
    names = dict.fromkeys([*today_pct, *cum, *counts])

    def value(name, key):
        row = cum.get(name, {})
        return row.get(key) if row.get("confirmed_days", 26) >= int(key[3:]) else None

    def today(name):
        if name in today_pct:
            return today_pct[name]
        row = cum.get(name, {})
        return row.get("cum1") if row.get("current_quote", True) else None

    return [{"meta_name": n, "pct": today(n), "clickable": n in today_pct,
             "n_all": counts.get(n), "up_count": (up_counts or {}).get(n, cum.get(n, {}).get("up_count")),
             "prev_cum21": cum.get(n, {}).get("prev_cum21"), "compare_date": cum.get(n, {}).get("compare_date"),
             "volume": volume.sectors.get(n, {}) if volume else {}, "volume_date": volume.date if volume else None,
             **{k: value(n, k) for k, _ in RETURN_COLUMNS[1:]}} for n in names]


def table_dates(quote_date, volume_date):
    """表外顯示實際報價日與量窗截止日，橫向捲動時仍可見。"""
    def label(day):
        return f"{day[5:7]}/{day[8:10]}" if re.fullmatch(r"\d{4}-\d{2}-\d{2}", day or "") else "—"

    return f"漲幅 {label(quote_date)}・量能算到 {label(volume_date)}"


def drawer_rank_labels(rows):
    labels = {}
    for name, row in _rank_returns(rows).items():
        if row.get("rank"):
            _, change = _change_label(row)
            labels[name] = f'#{row["rank"]} {change}'
    return labels


def _rank_returns(rows):
    """同分按族群名固定順序，兩期只排有完整 21 日資料的族群。"""
    data = {r["meta_name"]: dict(r, sector=r["meta_name"]) for r in rows}
    for key, rank in (("cum21", "rank"), ("prev_cum21", "prev_rank")):
        valid = [r for r in data.values() if r.get(key) is not None and isfinite(r[key])]
        for i, row in enumerate(sorted(valid, key=lambda r: (-r[key], r["sector"])), 1):
            row[rank] = i
    return data


def heat_tint(v, cap: float) -> str:
    """固定上限讓不同日期的相同漲幅使用相同底色。"""
    if v is None or not isfinite(v):
        return ""
    a = 0.03 + 0.22 * min(abs(v) / cap, 1)
    direction = "up" if v > 0 else "down" if v < 0 else "flat"
    return f"rgba({HEAT_TINT_RGB[direction]},{a:.2f})"


def _cell_style(v, cap: float) -> str:
    tint = heat_tint(v, cap) if v != 0 else ""
    return f' style="background:{tint}"' if tint else ""


def _name_cell(name: str, n, clickable: bool, n_all=None) -> str:
    display = f"{n}／{n_all}" if n and n_all else n_all
    count = f' <span class="muted">{_e(display)} 檔</span>' if display else ""
    if clickable:
        return (f'<button type="button" class="hx-name" data-meta-name="{_e(name)}" '
                f'onclick="selectGroup(this.dataset.metaName)">{_e(name)}{count}</button>')
    return (f'<span class="hx-name off" data-meta-name="{_e(name)}" title="今天沒有行情，族群詳情暫時打不開">'
            f'{_e(name)}{count}<small>今日無行情</small></span>')


def _score_hint(h: dict, heat_date: str) -> str:
    liquid, total, ret21 = h.get("n"), h.get("n_all"), h.get("ret21")
    if not (liquid and total and isinstance(ret21, (int, float)) and isfinite(ret21)):
        return ""
    try:
        period = date.fromisoformat(h.get("date") or heat_date).strftime("%m/%d")
    except (ValueError, TypeError):
        return ""
    up = h.get("up_ratio21")
    up_text = f"、上漲 {up:.0f}%" if isinstance(up, (int, float)) and isfinite(up) else ""
    return f"只算成交值 3,000 萬以上的成分股（{liquid}／{total} 檔），21 日中位數 {ret21:+.2f}%{up_text}（{period}）"


def _row(name: str, h: dict | None, r: dict | None, heat_date: str, member_counts: dict) -> str:
    r = r or {}
    na = '<td class="r muted">—</td>'
    has_heat = bool(h and h.get("score") is not None)
    liquid = None
    total = r.get("n_all") or member_counts.get(name)
    heat_cells = na
    if has_heat:
        score = f'{h["score"]:.0f}'
        hint = _score_hint(h, heat_date)
        attrs = f' tabindex="0" title="{_e(hint)}"' if hint else ""
        heat_cells = (f'<td class="r tabular hx-score" data-sort-value="{score}"{attrs}>{score}</td>')
        # 跨分類版本時，舊分母只保留在有日期的熱度提示。
        if h.get("n_all") and (not total or h["n_all"] == total):
            liquid, total = h.get("n"), h["n_all"]
    up, members = r.get("up_count"), r.get("n_all")
    breadth = (f'<td class="r tabular" data-sort-value="{up / members}">{up}／{members}</td>'
               if members and up is not None else na)
    ret = [f'<td class="r tabular"{_cell_style(r.get(k), HEAT_TINT_CAPS[k])}>{_signed(r.get(k), nd=2)}</td>'
           for k, _ in RETURN_COLUMNS]
    ret.insert(1, breadth)
    # 共用排序器只讀十進位數字，微幅變化也不能輸出科學記號。
    volumes = "".join(
        f'<td class="r tabular" data-sort-value="{Decimal(str(v)):f}">{_signed(v, nd=0, color=False)}</td>'
        if v is not None else na for v in (r.get("volume", {}).get(n) for n in VOLUME_DAYS)
    )
    chip_cells = (
        # 12/21 Cody：買超家數、站上 MA20、漲停「沒有用」，拿掉（不計入熱度，只是顯示）
        f'<td class="r tabular">{_signed(h.get("inst_ratio"), "%", 2)}</td>'
        f'<td class="r tabular">{_signed(h.get("foreign_chg"), " pp", 2)}</td>'
        f'<td class="r tabular">{_signed(h.get("big_chg"), " pp", 2)}</td><td>{_status(h.get("status") or "—")}</td>'
        if h else na * 3 + '<td class="muted">—</td>')
    rank = r.get("rank", "—")
    clickable = r.get("clickable", True)
    return (f'<tr><td class="tabular">{rank}</td><td>{_name_cell(name, liquid, clickable, n_all=total)}</td>'
            f'<td class="r">{_change(r)}</td>{"".join(ret)}{volumes}{heat_cells}{chip_cells}</tr>')


def _chips(items: list, label) -> str:
    chips = "".join(f'<span class="hx-chip">{_e(x["sector"])}<small>{label(x)}</small></span>' for x in items)
    return chips or '<span class="hx-mv-k">沒有</span>'


def _movers(rows):
    since = next((r.get("compare_date") for r in rows if r.get("compare_date")), None)
    if not since or not any(r.get("rank") for r in rows):
        return '<div class="hx-mv-k">前期資料不足，暫無進出榜比較</div>'
    since = _e(since[5:10].replace("-", "/"))
    current = sorted((r for r in rows if r.get("rank", 11) <= 10), key=lambda r: r["rank"])
    previous = sorted((r for r in rows if r.get("prev_rank", 11) <= 10), key=lambda r: r["prev_rank"])
    entered = _chips([r for r in current if r.get("prev_rank", 11) > 10], lambda x: f'#{x["rank"]}')
    left = _chips([r for r in previous if r.get("rank", 11) > 10],
                  lambda x: f'#{x["prev_rank"]} → {"#" + str(x["rank"]) if x.get("rank") else "不在排行"}')
    return (f'<div class="hx-mv"><span class="hx-mv-k">進榜前 10</span>{entered}</div>'
            f'<div class="hx-mv"><span class="hx-mv-k">掉出前 10</span>{left}<span class="hx-mv-k">（跟 {since} 比）</span></div>')


HOW = ('<details class="hx-how"><summary>怎麼算</summary><ul>'
       '<li>三項各取百分位再加權成 0～100；只算前 20 日平均成交值 3,000 萬以上的成分股（族群至少 5 檔），用還原價。</li>'
       '<li>用中位數：一兩檔大漲股拉不動整個族群。每晚籌碼到齊後算一次。</li>'
       '<li>今日～21 日是等權漲幅（原始價日漲跌幅，成分股每天漲跌平均再連乘），盤中包含即時行情。</li>'
       '<li>外資變化、大戶週增只顯示，不計入熱度。</li>'
       '<li>點欄位排序，點族群名稱看成員。</li>'
       '<li>熱度與剛轉強的歷史回測採舊分類。</li>')


def _backtest_item() -> str:
    def finite(value):
        return type(value) in (int, float) and isfinite(value)

    try:
        result = json.loads(HEAT_GRADE_PATH.read_text(encoding="utf-8"))
        start, end, _ = [date.fromisoformat(result[key]) for key in ("start", "end", "generated")]
        days, grade = result["days"], result["grade"]
        top, overall, excess = [result[key] for key in ("top_mean", "all_mean", "excess_mean")]
        t, first, second = [result[key] for key in ("t", "first_half", "second_half")]
        if (start > end or type(days) is not int or days < 1 or not isinstance(grade, str) or not grade.strip()
                or not all(finite(v) for v in (top, overall, excess))
                or not all(v is None or finite(v) for v in (t, first, second))):
            return ""
    except (OSError, ValueError, TypeError, KeyError, OverflowError):
        return ""

    cluster_t = "—" if t is None else f"{t:+.2f}"
    return (f'<li>回測（{start}～{end}，{days:,} 個樣本日）：熱度前 20% 的族群之後 20 日平均 {_signed(top, nd=2)}，'
            f'全部族群 {_signed(overall, nd=2)}，超額 {_signed(excess, nd=2)}。'
            f'前半超額 {_signed(first, nd=2)}，後半 {_signed(second, nd=2)}，按月群集 t {cluster_t}，'
            f'分級「{_e(grade)}」。</li>')


def _brief(rows) -> str:
    lead = ('<p class="hx-lead">2026-12 起用新分類。名次依 21 日等權漲幅，與 5 個交易日前比較。<b>熱度 0～100</b>＝' + HEAT_FORMULA + '，越高代表近 21 日漲得越廣、法人買得越多。'
            '</p>')
    return f'<div class="hx-brief">{lead}{_movers(rows)}{HOW}{_backtest_item()}</ul></details></div>'


def render_section(heat: dict | None, returns: list | None = None, is_intraday: bool = False,
                   quote_date: str | None = None, sector_names: list | None = None) -> str:
    """兩期名次均依 21 日等權漲幅，缺值置後。"""
    heat = heat or {}
    sectors = heat.get("sectors") or heat.get("top") or []
    # 盤中可能仍讀到改版前一天的熱度。只顯示產頁時仍有成員的族群。
    current = set(sector_names or ())
    by_heat = {x["sector"]: x for x in sectors if not current or x["sector"] in current}
    by_ret = _rank_returns(returns or [])
    names = sorted(set(by_heat) | set(by_ret), key=lambda n: (by_ret.get(n, {}).get("rank", float("inf")), n))
    volume_date = next((r["volume_date"] for r in by_ret.values() if r.get("volume_date")), None)
    d = heat.get("date") or ""
    member_counts = heat.get("member_counts") or {}
    when = (f"熱度 {d[5:7]}/{d[8:10]} 收盤資料" if d else "熱度還沒算") + (" · 漲幅盤中，未收盤確認" if is_intraday else "")
    head = ('<div class="section-head compact"><div>'
            f'<h2 id="heat-title">族群熱度與漲幅</h2></div><span class="count">{len(names)} 個族群 · {when}</span></div>')
    if not names:
        body = '<div class="hx-empty">還沒有熱度資料（每晚籌碼到齊後產生）。</div>'
    else:
        ret_head = "".join(f'<th class="r">{label}</th>' for _, label in RETURN_COLUMNS[1:])
        vol_head = "".join(f'<th class="r" title="近 {n} 日成交值 ÷ 前 {n} 日 − 1">'
                           f'量 {n} 日</th>' for n in VOLUME_DAYS)
        body = (
            _brief(list(by_ret.values()))
            + f'<div class="table-dates">{table_dates(quote_date, volume_date)}</div>'
            + '<div class="hx-scroller"><div class="hx-wrap"><table class="hx-table"><thead><tr><th>#</th><th>族群</th>'
            '<th class="r">名次變化</th><th class="r">今日</th>'
            '<th class="r" title="今天收漲的成分股／全部成分股">上漲家數</th>'
            f'{ret_head}{vol_head}<th class="r">熱度</th>'
            '<th class="r" title="近 5 日外資＋投信買超金額 ÷ 族群總市值">法人買超占比</th>'
            '<th class="r" title="外資持股比例 5 日變化（市值加權）">外資變化</th>'
            '<th class="r" title="集保 400 張以上大戶週變化（市值加權）">大戶週增</th><th>狀態</th></tr></thead>'
            f'<tbody>{"".join(_row(n, by_heat.get(n), by_ret.get(n), d, member_counts) for n in names)}</tbody></table></div></div>'
        )
    snapshot = json.dumps({"day": quote_date, "mode": "intraday" if is_intraday else "close",
                           "rows": returns or [], "sector_names": sector_names}, ensure_ascii=False, separators=(",", ":")).replace("<", r"\u003c")
    return f'{START}<section class="hx" id="heat" aria-labelledby="heat-title">{head}{body}</section><script type="application/json" id="hx-input">{snapshot}</script>{END}'


def apply_tile_heat(html: str, heat: dict | None) -> str:
    """填 Top 10 方塊的狀態、熱度、排序值與日期。整頁產生與 patch_index 共用，表格和方塊才不會各停在不同天。"""
    heat = heat or {}
    sectors = {escape(s["sector"]): s for s in heat.get("sectors") or []}
    d = heat.get("date") or ""

    def fill(m: re.Match) -> str:
        row = sectors.get(m[2]) or {}
        score = row.get("score")
        chip = (f'<span class="signal-chip status" title="跟主表的狀態欄相同">{_e(row.get("status") or "—")}</span>')
        if score is not None:
            chip += (f'<span class="signal-chip heat" title="族群熱度 0～100：{HEAT_FORMULA}">'
                     f'熱度 <span class="hx-score">{score:.0f}</span></span>')
        return f'{m[1]}{"" if score is None else score}{m[3]}{chip}{m[4]}'

    label = f"熱度（{d[5:7]}/{d[8:10]}）" if d else "熱度"
    return _HEAT_OPTION_RE.sub(lambda m: f"{m[1]}{label}{m[2]}", _TILE_RE.sub(fill, html))


def patch_index(heat: dict | None, path: str = "docs/index.html") -> bool:
    """只重算表格與方塊的熱度。保留產頁當下的今日彙總、完整交易日窗口與盤別。"""
    p = Path(path)
    if not p.exists():
        return False
    html = p.read_text(encoding="utf-8")
    title = re.search(r"<title>族群總覽 (\d{4}-\d{2}-\d{2})</title>", html)
    mode = re.search(r"const DATA_MODE = '(close|intraday)';", html)
    i, j = html.find(START), html.find(END)
    saved = re.search(r'<script type="application/json" id="hx-input">(.*?)</script>', html[i:j], re.S)
    try:
        if not (0 <= i < j and title and mode and saved):
            raise ValueError("缺報價日、盤別或主表快照")
        day = date.fromisoformat(title[1]).isoformat()
        data = json.loads(saved[1])
        if data["day"] != day or data["mode"] != mode[1] or not isinstance(data["rows"], list):
            raise ValueError("主表快照與頁面不符")
        rows = data["rows"]
        for row in rows:
            row["volume"] = {int(n): v for n, v in row["volume"].items()}
        section = render_section(heat, rows, mode[1] == "intraday", day, data.get("sector_names"))
    except (ValueError, KeyError, TypeError, AttributeError) as exc:
        logging.getLogger(__name__).warning("保留原族群主表 %s：%s", p, exc)
        return False
    p.write_text(apply_tile_heat(html[:i] + section + html[j + len(END):], heat), encoding="utf-8")
    return True
