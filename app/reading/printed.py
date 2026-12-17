"""The lines a page prints, read from its transcription: what "As printed" shows.

A figure keeps the label the agent gave its printed line and the page, but
not where on the page the line sits nor the heading the report prints it
under (live run, 30 November 2026: the As printed view sorted one page's
lines by label and repeated the template's sections). This module reads the
page's tables in order, so a saved line can be placed back on its printed row:
its position, its own wording and the report's heading above it.

Labels are matched as coverage matches them, tolerant of small differences.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from difflib import SequenceMatcher
from typing import Iterable, Optional

from app.reading.amounts import amount_key
from app.reading.content import table_rows

_DASH = {"-", "–", "—", "nil"}
_YEAR = re.compile(r"^(19\d\d|20\d\d|2100)$")   # a column heading such as 2021, not an amount


@dataclass(frozen=True)
class PrintedRow:
    label: str                      # as printed; "" for a total printed with no label
    order: int                      # its position on the page, top first
    heading: str                    # the report's heading the row sits under, or ""
    amounts: tuple[float, ...]      # the amounts printed on the row; a dash is 0


def normalise(label: str) -> str:
    text = re.sub(r"\(?\bnote\s*\d+[a-z]?\)?", " ", label.lower())
    text = re.sub(r"^[\s(]*([ivx]+|[a-z]|\d+)[).]\s+", "", text)
    return " ".join(re.sub(r"[^a-z0-9]+", " ", text).split())


def same_line(a: str, b: str) -> bool:
    x, y = normalise(a), normalise(b)
    if not x or not y:
        return False
    if x == y or (min(len(x), len(y)) >= 6 and (x in y or y in x)):
        return True
    return SequenceMatcher(None, x, y).ratio() >= 0.8


def _amount_key(text: str) -> Optional[str]:
    """The amount's key as page search reads it (`app/reading/amounts.py`). A bracket may stand alone,
    since a table can split "(1,234" and ")" over two cells. Spaces between digits are never closed up:
    "12, 13" is two note references and "2021 2020" two column headings, not one amount."""
    return amount_key(re.sub(r"^\(\s*|\s*\)$", "", text.strip()))


def is_amount(text: str) -> bool:
    t = text.strip()
    return bool(t) and not _YEAR.match(t) and (t.lower() in _DASH or _amount_key(t) is not None)


def _value(text: str) -> float:
    """The amount's size; the sign is left to the field."""
    key = _amount_key(text) if text.strip().lower() not in _DASH else None
    return float(key) if key else 0.0


def printed_rows(content: dict) -> list[PrintedRow]:
    """Each table row of the page with at least one amount, top first, with the heading above it: the
    nearest label-only row of its table, else (off a statement page) the nearest heading block above the
    table, else the page's title."""
    out: list[PrintedRow] = []
    # A statement page's title names the statement, not a section of it: its sections are its own rows.
    statement = (content or {}).get("kind") == "statement"
    block_heading = "" if statement else (content or {}).get("title", "")
    for block in (content or {}).get("blocks", []):
        if block.get("type") == "heading":
            block_heading = "" if statement else block.get("text", "")
            continue
        rows = table_rows(block)
        notes = {i for row in rows for i, cell in enumerate(row) if cell.strip().lower().startswith("note")}
        heading = block_heading
        for row in rows:
            if not row:
                continue
            label = " ".join(row[0].split())
            amounts = [c for i, c in enumerate(row[1:], start=1) if i not in notes and is_amount(c)]
            if not amounts:
                if label:
                    heading = label
                continue
            out.append(PrintedRow(label, len(out), heading, tuple(_value(a) for a in amounts)))
    return out


def holds(row: PrintedRow, amount: Optional[float]) -> bool:
    """Whether the row prints this amount, either sign."""
    return amount is not None and any(abs(abs(p) - abs(amount)) < 0.005 for p in row.amounts)


def find_row(rows: Iterable[PrintedRow], label: str, amounts: Iterable[Optional[float]]) -> Optional[PrintedRow]:
    """The printed row a saved line stands for: its label matches and, when several do, the one printing
    most of its amounts (each year's). A row printed with exactly the saved words wins over one that only
    contains them, whatever the amounts, so a wrong amount never moves a line under another line's name
    ("Current assets" is not "Non-current assets"). A row whose words only resemble the saved ones must also
    print one of its amounts: "Changes in working capital" is not the row "Operating profit before changes in
    working capital" (live run, 1 December 2026). A row printed with no label is found by a non-zero amount
    alone. The sign is left out: the figure keeps the sign its field needs. None when nothing fits."""
    wanted = [abs(a) for a in amounts if a is not None]
    best, best_score = None, None
    for row in rows:
        held = [a for a in wanted if holds(row, a)]
        exact = bool(row.label) and normalise(row.label) == normalise(label)
        # A shared nil proves nothing: "Changes in working capital" is not "Operating profit before changes in
        # working capital" because both print a dash last year (Codex review, 1 December 2026).
        named = exact or (any(held) and same_line(row.label, label))
        if not named and not (not row.label and any(held)):
            continue
        score = (exact, named, len(held))
        if best_score is None or score > best_score:
            best, best_score = row, score
    return best
