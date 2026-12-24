"""副族群僅供導覽，不參與任何主族群統計。"""
import csv
from pathlib import Path


def load_secondary(path, universe):
    if path is None or not Path(path).exists():
        return {}
    primary = dict(zip(universe.stock_id.astype(str), universe.meta_sector))
    groups = set(primary.values())
    secondary = {}
    with Path(path).open(encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        if reader.fieldnames != ["stock_id", "meta_sector", "reason"]:
            raise ValueError(f"{path} 副族群欄位錯誤")
        for row in reader:
            sid, group, reason = ((row[k] or "").strip() for k in reader.fieldnames)
            if None in row or sid not in primary or group not in groups or not group or not reason:
                raise ValueError(f"{path}:{reader.line_num} 股號、族群或理由不正確")
            assigned = secondary.setdefault(sid, [])
            if group == primary[sid] or group in assigned or len(assigned) >= 2:
                raise ValueError(f"{path}:{reader.line_num} {sid} 副族群重複或超過兩個")
            assigned.append(group)
    return secondary


def related_stocks(stock_detail, secondary):
    related = {}
    for primary, members in stock_detail.items():
        for stock in members:
            for group in secondary.get(stock["stock_id"], ()):
                related.setdefault(group, []).append({
                    "stock_id": stock["stock_id"], "stock_name": stock["stock_name"],
                    "primary": primary, "change_pct": stock["change_pct"],
                })
    return related
