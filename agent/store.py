"""Tiny CSV "database" for orders, reservations and complaints."""
import csv
import threading
from pathlib import Path

SCHEMAS = {
    "orders": ["order_id", "name", "email", "address", "delivery_area", "items", "quantity",
               "total", "status", "created_at"],
    "reservations": ["reservation_id", "name", "email", "date", "start_time", "party_size",
                     "table_no", "status", "created_at"],
    "complaints": ["complaint_id", "order_id", "email", "description", "status", "created_at"],
}
ID_FIELD = {"orders": "order_id", "reservations": "reservation_id", "complaints": "complaint_id"}
PREFIX = {"orders": "ORD", "reservations": "RES", "complaints": "CMP"}
FIRST_NUMBER = 1001

_lock = threading.Lock()


def clean(value) -> str:
    """One line of text, and no leading characters that a spreadsheet would run as a formula."""
    text = " ".join(str(value).split())
    return "'" + text if text[:1] in ("=", "+", "-", "@") else text


class CsvStore:
    def __init__(self, data_dir: Path):
        self.dir = Path(data_dir)
        self.dir.mkdir(parents=True, exist_ok=True)
        for name, columns in SCHEMAS.items():
            path = self.path(name)
            if not path.exists() or path.stat().st_size == 0:
                with path.open("w", newline="", encoding="utf-8") as f:
                    csv.writer(f).writerow(columns)

    def path(self, name: str) -> Path:
        return self.dir / f"{name}.csv"

    def read(self, name: str) -> list[dict]:
        with self.path(name).open(newline="", encoding="utf-8") as f:
            return list(csv.DictReader(f))

    def get(self, name: str, record_id: str) -> dict | None:
        record_id = record_id.strip().upper()
        return next((r for r in self.read(name) if r[ID_FIELD[name]].upper() == record_id), None)

    def _next_id(self, name: str, rows: list[dict]) -> str:
        numbers = [int(r[ID_FIELD[name]].split("-")[-1]) for r in rows
                   if r[ID_FIELD[name]].split("-")[-1].isdigit()]
        return f"{PREFIX[name]}-{max(numbers, default=FIRST_NUMBER - 1) + 1}"

    def append(self, name: str, row: dict, check=None) -> dict:
        """Give the row a new ID and save it. `check(rows)` runs under the lock and may raise."""
        with _lock:
            rows = self.read(name)
            if check:
                check(rows)
            row = {ID_FIELD[name]: self._next_id(name, rows), **row}
            with self.path(name).open("a", newline="", encoding="utf-8") as f:
                csv.DictWriter(f, fieldnames=SCHEMAS[name]).writerow({k: row.get(k, "") for k in SCHEMAS[name]})
            return row

    def update(self, name: str, record_id: str, changes: dict) -> dict | None:
        with _lock:
            rows, found = self.read(name), None
            for r in rows:
                if r[ID_FIELD[name]].upper() == record_id.strip().upper():
                    r.update(changes)
                    found = r
            if found:
                with self.path(name).open("w", newline="", encoding="utf-8") as f:
                    w = csv.DictWriter(f, fieldnames=SCHEMAS[name])
                    w.writeheader()
                    w.writerows(rows)
            return found
