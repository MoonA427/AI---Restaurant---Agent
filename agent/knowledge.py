"""Loads the knowledge base document and reads the menu, tables, delivery areas and hours from it.

The markdown file is the single source of truth: the agent reads the whole text, and the code reads
the tables in it to calculate prices and pick tables. Edit the document and both stay in step.
"""
import difflib
import re
from dataclasses import dataclass
from datetime import time
from pathlib import Path

DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]


@dataclass(frozen=True)
class MenuItem:
    name: str
    category: str
    price: int
    description: str


@dataclass(frozen=True)
class Table:
    table_no: str
    seats: int


@dataclass(frozen=True)
class DeliveryArea:
    name: str
    fee: int
    eta: str


def _sections(text: str) -> dict[str, list[str]]:
    sections, current = {}, None
    for line in text.splitlines():
        if line.startswith("## "):
            current = line[3:].strip().lower()
            sections[current] = []
        elif current:
            sections[current].append(line)
    return sections


def _table_rows(lines: list[str]) -> list[list[str]]:
    rows = [[c.strip() for c in line.strip().strip("|").split("|")]
            for line in lines if line.strip().startswith("|")]
    # drop the header row and the |---| separator row
    return [r for r in rows[1:] if not set("".join(r)) <= set("-: ")]


def _parse_time(value: str) -> time:
    h, m = value.strip().split(":")
    return time(int(h), int(m))


class KnowledgeBase:
    def __init__(self, path: Path):
        self.text = Path(path).read_text(encoding="utf-8")
        flat = " ".join(self.text.split())
        match = re.search(r"Address:\s*(.*?)\s*\.?\s*Phone:\s*([+\d][\d\s-]*\d)", flat)
        self.address, self.phone = (match.group(1), match.group(2)) if match else ("", "")
        s = _sections(self.text)
        self.menu = {r[0].lower(): MenuItem(r[0], r[1], int(r[2]), r[3]) for r in _table_rows(s["menu"])}
        self.tables = sorted((Table(r[0], int(r[1])) for r in _table_rows(s["tables"])),
                             key=lambda t: (t.seats, t.table_no))
        self.areas = {r[0].lower(): DeliveryArea(r[0], int(r[1]), r[2]) for r in _table_rows(s["delivery areas"])}
        self.hours: dict[int, tuple[time, time] | None] = {}
        for day, hours in _table_rows(s["opening hours"]):
            idx = DAYS.index(day.capitalize())
            if hours.lower() == "closed":
                self.hours[idx] = None
            else:
                start, end = hours.split("-")
                self.hours[idx] = (_parse_time(start), _parse_time(end))

    @property
    def max_party_size(self) -> int:
        return max(t.seats for t in self.tables)

    def find_item(self, name: str) -> MenuItem | None:
        return self.menu.get(" ".join(name.lower().split()))

    def suggest_items(self, name: str) -> list[str]:
        keys = difflib.get_close_matches(name.lower(), list(self.menu), n=3, cutoff=0.5)
        keys += [k for k in self.menu if name.lower() in k and k not in keys]
        return [self.menu[k].name for k in keys[:3]]

    def find_area(self, name: str) -> DeliveryArea | None:
        return self.areas.get(" ".join(name.lower().split()))
