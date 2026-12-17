"""Telegram 專用自選清單。保留加入順序與第一次加入的日期。"""
import csv
from pathlib import Path

from storage.atomic_csv import write_rows

PATH = Path("data/watchlist.csv")


def load(path):
    try:
        with Path(path).open(encoding="utf-8-sig", newline="") as f:
            return {r["stock_id"]: r["added_at"] for r in csv.DictReader(f)}
    except FileNotFoundError:
        return {}


def add(path, ids, today):
    items = load(path)
    added = list(dict.fromkeys(s for s in ids if s not in items))
    if added:
        items.update(dict.fromkeys(added, str(today)))
        write_rows(Path(path), ("stock_id", "added_at"), items.items())
    return added


def remove(path, ids):
    items = load(path)
    removed = [s for s in ids if items.pop(s, None) is not None]
    if removed:
        write_rows(Path(path), ("stock_id", "added_at"), items.items())
    return removed
