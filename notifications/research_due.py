"""晨報附上尚未完成的研究到期事項，不代替人工勾選。"""
import csv
import logging
from datetime import date
from pathlib import Path

DUE_PATH = Path(__file__).resolve().parents[1] / "research" / "due.csv"
logger = logging.getLogger(__name__)


def due_lines(today: date, rows) -> list[str]:
    lines = []
    for row in rows:
        if (row.get("done") or "").strip():
            continue
        try:
            due = date.fromisoformat((row.get("due") or "").strip())
        except ValueError:
            continue
        overdue = (today - due).days
        if overdue < -3:
            continue
        late = f"（已過期 {overdue} 天）" if overdue > 0 else ""
        lines.append(f"📌 研究到期：{row['topic']} · {due}{late} · {row['action']}")
    return lines


def reminders(today: date, path=None) -> list[str]:
    try:
        with Path(path or DUE_PATH).open(encoding="utf-8-sig", newline="") as f:
            reader = csv.DictReader(f, strict=True)
            if not {"topic", "due", "action", "report", "done"}.issubset(reader.fieldnames or []):
                raise ValueError("缺少欄位")
            return due_lines(today, reader)
    except (OSError, ValueError, csv.Error) as exc:
        logger.warning("研究到期檔 due.csv 讀取失敗，本輪不加提醒：%s", exc)
        return []
