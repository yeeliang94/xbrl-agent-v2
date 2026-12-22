"""Coverage: every printed line of the statement is written or skipped with
a reason (v1 lesson: silent omissions passed every arithmetic check).

The code reads the printed lines from the statement pages' transcribed
tables: each row with a label and at least one amount. A saved figure names
the printed lines behind it, so those are accounted for by the code
(`from_figures`); the agent explains only what is left. In 45 benchmark
filings that was 1 line in 5, and writing every line out again took 43
seconds a filing. What the agent explains is matched by page and wording,
tolerant of small differences (v1's
receipt had to echo the exact label and warned on a filled statement, run of
5 August 2026). A repeated label needs one entry per time it is printed.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, Literal, Optional

from pydantic import BaseModel, Field

from app.reading.printed import PrintedRow, find_row, holds, normalise, printed_rows, same_line


class CoverageLine(BaseModel):
    label: str = Field(description="The line as printed.")
    page: int = Field(description="The PDF page it is printed on.")
    action: Literal["written", "skipped"]
    fields: list[str] = Field(default_factory=list, description="For a written line: the field ids it went into.")
    reason: str = Field(default="", description="For a skipped line: why, for example it is a heading with no "
                                                "amount, or it belongs to another statement on the same page.")


@dataclass(frozen=True)
class Printed:
    label: str
    page: int
    order: int
    row: PrintedRow = PrintedRow("", 0, "", ())   # its amounts


def printed_lines(contents: dict[int, dict], pages: list[int]) -> list[Printed]:
    """Each table row on the pages with a label and at least one amount."""
    out: list[Printed] = []
    for page in pages:
        for row in printed_rows(contents.get(page) or {}):
            if row.label:
                out.append(Printed(row.label, page, len(out), row))
    return out


@dataclass(frozen=True)
class SavedLine:
    """One printed line behind a saved figure, for one year."""
    field: str
    label: str
    page: int
    amount: Optional[float]


def _row_of(line: SavedLine, printed: dict[int, list[Printed]]) -> Optional[Printed]:
    """The printed line a saved line stands for: by its wording on its page, else by an amount only one line of
    the page prints (an equity balance is often named after its column), else on another statement page by both."""
    here = printed.get(line.page, [])
    row = find_row([p.row for p in here], line.label, [line.amount])
    if row is None and line.amount:
        held = [p.row for p in here if holds(p.row, line.amount)]
        row = held[0] if len(held) == 1 else None
    if row is not None:
        return next(p for p in here if p.row is row)
    for page, others in printed.items():
        row = find_row([p.row for p in others], line.label, [line.amount]) if page != line.page else None
        if row is not None and line.amount and holds(row, line.amount):
            return next(p for p in others if p.row is row)
    return None


def from_figures(printed: list[Printed], saved: Iterable[SavedLine]) -> tuple[list[CoverageLine], list[Printed]]:
    """(what the saved figures account for, the printed lines no saved figure stands for). A saved line that
    fits no printed line is kept under its own label and page: it still says what was filled."""
    by_page: dict[int, list[Printed]] = {}
    for p in printed:
        by_page.setdefault(p.page, []).append(p)
    fields: dict[tuple, list[str]] = {}
    found: set[int] = set()
    for line in saved:
        at = _row_of(line, by_page)
        if at is not None:
            found.add(at.order)
        key = (at.order, at.label, at.page) if at is not None else (len(printed), line.label, line.page)
        names = fields.setdefault(key, [])
        if line.field not in names:
            names.append(line.field)
    lines = [CoverageLine(label=label, page=page, action="written", fields=names)
             for (_order, label, page), names in sorted(fields.items(), key=lambda x: x[0][0])]
    return lines, [p for p in printed if p.order not in found]


def unaccounted(printed: list[Printed], report: list[CoverageLine]) -> list[Printed]:
    """The printed lines no entry of the report accounts for. Each entry
    covers one printed line, the first match on the same page if there is one."""
    unused = list(range(len(report)))
    missing = []
    for line in printed:
        match = next((i for i in unused if report[i].page == line.page and same_line(report[i].label, line.label)),
                     None)
        if match is None:
            match = next((i for i in unused if same_line(report[i].label, line.label)), None)
        if match is None:
            missing.append(line)
        else:
            unused.remove(match)
    return missing


def describe(line: Printed, printed: list[Printed]) -> str:
    repeats = [p for p in printed if normalise(p.label) == normalise(line.label) and p.page == line.page]
    nth = "" if len(repeats) < 2 else f", the {_ordinal(repeats.index(line) + 1)} time it is printed there"
    return f"{line.label!r} (page {line.page}{nth})"


def _ordinal(n: int) -> str:
    return {1: "first", 2: "second", 3: "third"}.get(n, f"{n}th")
