"""單一寫入者的 CSV 快照。先關檔再替換，讓 Windows 也能讀到完整版本。"""
import csv
from pathlib import Path
from tempfile import NamedTemporaryFile


def write_rows(path: Path, header, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    f = NamedTemporaryFile(mode="w", dir=path.parent, encoding="utf-8", newline="", delete=False)
    tmp = Path(f.name)
    try:
        with f:
            writer = csv.writer(f)
            writer.writerow(header)
            writer.writerows(rows)
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)
