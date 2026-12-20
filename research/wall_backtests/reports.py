"""兩套策略各自輸出。各股票的成交去重後，才按不同維度分組。"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from research.verdict import grade
from .rules_nifeng import CONTROLS

SMOKE = "筆電試跑，非結論"
DIMENSIONS = {"year": "訊號年", "regime": "加權指數", "limit_up": "訊號日漲停",
              "leader": "族群第一", "setup": "準備型態"}
LABELS = {"True": "是", "False": "否", "wedge": "楔形突破", "retest": "回抽站回", "base": "底部突破"}


@dataclass
class Sample:
    rows: list[dict] = field(default_factory=list)
    mismatches: list[dict] = field(default_factory=list)
    signals: int = 0
    locked: int = 0
    expired: int = 0
    example: str = ""


def _worked_example(df, row, trade):
    lines = [f"### 手算 {row['stock_id']}，訊號 {row['signal_date']}",
             f"進場日 {row['entry_date']}，初始停損 {trade.stop:.6f}。"
             f"出場日 {row['exit_date']}，理由 {trade.reason}。",
             f"未扣成本 = {trade.fill:.6f} ÷ {trade.price:.6f} − 1 = {trade.gross:.6%}。"
             f"扣成本後為 {trade.net:.6%}。"]
    if trade.r is not None:
        lines.append(f"R = ({trade.fill:.6f} − {trade.price:.6f}) ÷ "
                     f"({trade.price:.6f} − {trade.stop:.6f}) = {trade.r:.6f}。")
    lines += ["", "|日|開|高|低|收|跌停鎖住|", "|---|---:|---:|---:|---:|---|"]
    start = trade.signal if trade.setup[0].startswith("E") else max(0, trade.signal - 2)
    for r in df.iloc[start:trade.exit+1].itertuples():
        lines.append(f"|{r.date.date()}|{r.open:.6f}|{r.high:.6f}|{r.low:.6f}|"
                     f"{r.close:.6f}|{'是' if r.locked_down else '否'}|")
    return "\n".join(lines)


def collect(sample, df, result, example=False):
    sample.signals += len(result.signals)
    sample.locked += result.locked_buys
    sample.expired += result.expired
    for s, i in result.limit_mismatches:
        sample.mismatches.append(dict(
            kind="limit_mismatch", stock_id=df.stock_id.iat[i],
            signal_date=df.date.iat[s].date(), attempt_date=df.date.iat[i].date(),
            research_locked=bool(df.locked_up.iat[i]), site_locked=bool(df.site_locked_up.iat[i])))
    for t in result.trades:
        signal = df.iloc[t.signal]
        entry = df.iloc[t.entry]
        excess = entry.end20 / t.price - 1 - entry.pool20
        row = dict(kind="trade", stock_id=signal.stock_id, signal_date=signal.date.date(),
                   setup=t.setup[0], all_setups="+".join(t.setup), year=signal.date.year,
                   regime=signal.regime, limit_up=signal.limit_up, leader=signal.leader,
                   entry_date=entry.date.date(), entry_price=t.price, initial_stop=t.stop,
                   exit_date=None if t.exit is None else df.date.iat[t.exit].date(),
                   exit_price=t.fill, exit_reason=t.reason, holding_days=t.days,
                   gross=t.gross, net=t.net, r=t.r, hit3r=t.hit3r if t.exit is not None else None,
                   ambiguous=t.ambiguous, delay_days=t.delayed, pool20=entry.pool20, pool_n=entry.pool_n,
                   end20=entry.end20, excess20=excess)
        sample.rows.append(row)
        if example and t.exit is not None and not sample.example:
            sample.example = _worked_example(df, row, t)


def _summary(rows):
    closed = [r for r in rows if r["exit_date"] is not None]
    stats = dict(n=len(closed), entries=len(rows), still_open=len(rows)-len(closed),
                 delayed=sum(r["delay_days"] > 0 for r in rows),
                 ambiguous=sum(r["ambiguous"] for r in rows))
    for key, data, prefix in (("excess20", rows, "excess"), ("net", closed, "trade")):
        verdict = grade([r[key] for r in data], [r["signal_date"] for r in data])
        stats.update({prefix+"_"+k: v for k, v in verdict.items()})
    if closed:
        net = np.array([r["net"] for r in closed])
        reasons = np.array([r["exit_reason"] for r in closed])
        multiples = [r["r"] for r in closed if r["r"] is not None]
        stats.update(gross_mean=np.mean([r["gross"] for r in closed]),
                     net_median=np.median(net), win_rate=np.mean(net > 0),
                     mean_r=np.mean(multiples) if multiples else np.nan,
                     mean_days=np.mean([r["holding_days"] for r in closed]),
                     stop_rate=np.mean(reasons == "stop"),
                     rule_rate=np.mean(np.isin(reasons, ["ema", "three", "trail"])),
                     time_rate=np.mean(reasons == "time"),
                     hits3r=sum(r["hit3r"] is True for r in closed),
                     unknown3r=sum(r["hit3r"] is None for r in closed))
    return stats


def _subgroups(rows, kell):
    levels = {"year": [], "regime": ["季線上", "季線下", "未知"], "limit_up": ["True", "False"]}
    if kell:
        levels["setup"] = ["wedge", "retest", "base"]
    else:
        levels["leader"] = ["True", "False", "未知"]
    for key, initial in levels.items():
        parts = {label: [] for label in initial}
        for row in rows:
            label = "未知" if pd.isna(row[key]) else str(row[key])
            parts.setdefault(label, []).append(row)
        for label, members in sorted(parts.items()):
            yield dict(kind="subgroup", dimension=key, value=label, **_summary(members))


def _value(number, spec):
    return "—" if pd.isna(number) else format(number, spec)


def _limit_comparison(samples):
    attempts = {}
    counts = []
    for group, sample in samples.items():
        if sample is None:
            counts.append(f"{group} 無法重建")
            continue
        counts.append(f"{group} {len(sample.mismatches)} 筆")
        for row in sample.mismatches:
            key = (row["stock_id"], row["signal_date"], row["attempt_date"], row["research_locked"])
            attempts.setdefault(key, []).append(group)
    lines = ["", f"## 與網站四價簡判不一致，共 {len(attempts)} 筆", "",
             "只計可重建組實際試買的訊號。同股、同訊號日與同試買日跨組只計一次。"
             "網站以原始四價相同且高於前收判定，成交仍依研究規格 §1。", "",
             "、".join(counts) + "。"]
    if attempts:
        lines += ["", "|股號|訊號日|試買日|研究鎖漲停|網站鎖漲停|組別|", "|---|---|---|---|---|---|"]
        for (sid, signal, day, locked), groups in sorted(attempts.items()):
            flags = "是|否" if locked else "否|是"
            lines.append(f"|{sid}|{signal}|{day}|{flags}|{'、'.join(groups)}|")
    return lines


def write_report(out, strategy, samples, notes, formal):
    kell = strategy == "kell"
    main = "K0" if kell else "N0"
    title = "Kell" if kell else "逆風大"
    mode = "桌電正式回測" if formal else SMOKE
    records = []
    summaries = []
    for group, sample in samples.items():
        if sample is None:
            # 缺歷史無法重建，不能用 0 筆交易或「樣本太少」冒充已評分。
            records.append(dict(kind="summary", mode=mode, group=group,
                                excess_label="無法重建", trade_label="無法重建"))
            continue
        stats = dict(kind="summary", signals=sample.signals,
                     locked_buys=sample.locked, expired=sample.expired, **_summary(sample.rows))
        if not kell:
            stats["limit_mismatches"] = len(sample.mismatches)
        entries = [stats, *_subgroups(sample.rows, kell), *sample.rows]
        for entry in entries:
            entry.update(mode=mode, group=group)
            if entry["kind"] != "trade":
                summaries.append(entry)
        records.extend(entries)
        records.extend(dict(row, mode=mode, group=group) for row in sample.mismatches)
    prefix = out / ("wall_" + strategy)
    pd.DataFrame(records).to_csv(prefix.with_suffix(".csv"), index=False, encoding="utf-8-sig")
    controls = [key for key in samples if key in CONTROLS]
    composition = f"含 {main} 與 {len(samples)-1-len(controls)} 組事前登記敏感度"
    if controls:
        composition += f"、{len(controls)} 組對照"
    unavailable = [key for key, sample in samples.items() if sample is None]
    if unavailable:
        composition += (f"。其中 {'、'.join(unavailable)} 無法重建，未評分，"
                        f"實際可計算 {len(samples) - len(unavailable)} 組")
    lines = [f"# {title} · {mode}", "", notes.strip(), "",
             f"本次共試 {len(samples)} 組參數，{composition}。"
             "只對主設定下結論。報表依 2026-12-18 規格，訊號自 2020-07-01 起。",
             "", "## 各組與主設定子群", "",
             "|組別|已出場|未出場|毛均|淨均|淨中位|淨勝率|均 R|天數|停損|規則出場|20 日 n|超額均|月群集 t|20 日等級|交易等級|",
             "|---|" + "---|"*15]
    for r in summaries:
        if r["kind"] == "subgroup" and r["group"] != main:
            continue
        label = r["group"]
        if r["kind"] == "subgroup":
            label = DIMENSIONS[r["dimension"]] + " " + LABELS.get(r["value"], r["value"])
        cells = [label, str(r["n"]), str(r["still_open"])]
        cells.extend(_value(r.get(k), fmt) for k, fmt in [
            ("gross_mean",".2%"), ("trade_mean",".2%"), ("net_median",".2%"), ("win_rate",".2%"),
            ("mean_r",".2f"), ("mean_days",".1f"), ("stop_rate",".2%"), ("rule_rate",".2%"),
            ("excess_n","d"), ("excess_mean",".2%"), ("excess_t",".2f")])
        lines.append("|"+"|".join(cells+[r["excess_label"], r["trade_label"]])+"|")
    for group in unavailable:
        lines.append(f"|{group}|" + "—|" * 13 + "無法重建|無法重建|")
    lines += ["", "毛為未扣成本，淨為扣來回 0.585%。停損及規則出場比例分母為已平倉交易。"
              "20 日以實際進場價至含進場日的第 20 日收盤，減同日進場全池開盤至同期收盤均值。"
              "有第 20 日價格與比較池才評分，與是否已平倉分開。分級按訊號月群集，交易分級用淨報酬。",
              "", "|組別|訊號|漲停買不到|逾期|延後出場|同日先後不明|",
              "|---|---:|---:|---:|---:|---:|"]
    for r in summaries:
        if r["kind"] == "summary":
            lines.append(f"|{r['group']}|{r['signals']}|{r['locked_buys']}|{r['expired']}|"
                         f"{r['delayed']}|{r['ambiguous']}|")
    if not kell:
        lines += _limit_comparison(samples)
    lines += ["", "## 自查", "",
              "- 門檻正向判斷。缺價、暖機不足不以取反條件通過。未知季線與分類分列。",
              "- 各組每股只持一筆。先按時間去重再分組，同一維度互斥。"
              "另附 CSV 的 subgroup 列包含所有敏感度的分組。",
              "- 使用當天與之前的行情。未來 20 日欄限評分。現行名單有倖存者偏差，族群只用目前歸屬。",
              "- 漲停採官方價，缺值才以前收 ×1.10 取跳動單位近似。跌停用事件基準價或參考價，缺時用前收 ×0.90 取跳動單位近似。"
              "進場鎖漲停取消，出場鎖跌停延至可交易開盤。第 60 天收盤到期。",
              "- 訊號日漲停按當天收盤是否為漲停價分組，當日量比可能被低估。成交限制另看進出日是否全日鎖住。"]
    if kell:
        lines.append("- 同日多個 setup 按 wedge、retest、base 歸一類，所有原因留在 all_setups。"
                     "日線同日盤中進場又碰停損時按觸停計並另計歧義。3R 只觀察，與停損同日無法排序時留空。")
    else:
        lines.append("- leader 按同族群當日 20 日漲幅排名，並列首名都算。三原則同日成立才於隔日開盤退出。")
        if controls:
            lines += [
                "- NG-X3、NG-X12 沿用逆轟頁原始價掃描、大盤許可、全族群觀察分與決策表。"
                "依現存日終資料重建，無法還原當年名單、盤後各次發布的到檔時刻或事後修訂。"
                "依 §1 再套前 20 日成交值 1 億門檻，持倉逐組模擬，出場日不再收 NG 訊號。",
                "- 加權漲跌幅依當日百分點、漲跌點數或兩份日曆均連續的前後收盤計算。"
                "若有缺日，NG 僅列可重建日的試算，缺日可能影響後續持倉與去重，不作完整期間結論。",
                "- NG-X3 同 N0 用訊號低點停損及三原則。N0-X12 與 NG-X12 的初始風險為進場價的 6%。"
                "收盤先看停損 6%，再看自最高收盤回落 20%，最後看滿 60 根個股日線，按收盤成交。"
                "規則出場欄在 X12 代表回落。正式版的成交及評分用還原價，網頁即時追蹤用原始價。",
                "- 全組依 §1 檢查是否鎖在漲停價。即時追蹤以四價相同且高於前收判斷買不到，"
                "在庫內價與估算漲停價不一致時，兩者可能不同。"]
    lines += ["", samples[main].example or "手算待補，本次主設定無已出場樣本。", ""]
    if formal:
        result = summaries[0]
        lines += ["## 主設定結論", "",
                  f"{main} 的 20 日超額報酬等級為「{result['excess_label']}」，"
                  f"交易淨報酬輔助等級為「{result['trade_label']}」。"]
    else:
        lines.append(f"**{SMOKE}**。僅核對流程與欄位，待桌電正式執行。")
    prefix.with_suffix(".md").write_text("\n".join(lines)+"\n", encoding="utf-8")
