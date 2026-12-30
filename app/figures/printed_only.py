"""The lines a statement prints that no saved figure stands for.

"As printed" was built from the saved figures alone, so a line filed through its note's breakdown, or a
subtotal the template has no field for, was missing and the lines on screen did not add up to their totals
(live run, 29 December 2026: trade and other receivables). The page's transcription holds every line,
so the ones left over are shown in their place, as printed, with no figure to edit.
"""
from __future__ import annotations

from collections import Counter
from typing import Iterable, Optional

from app.reading.printed import PrintedRow, holds, normalise

# One saved amount and the printed row it was found on: (page, row, column key, amount).
Match = tuple[int, PrintedRow, str, Optional[float]]


def left_over(rows_of: dict[int, list[PrintedRow]], own: Iterable[int], shared: dict[int, tuple[bool, bool]],
              matches: list[Match]) -> list[tuple[int, PrintedRow]]:
    """The rows of the statement's `own` pages that no saved line was found on. A page `shared` with another
    statement says whether one comes before and after this one there: rows above this one's first found row, or
    below its last, then belong to that statement."""
    taken: dict[int, set[int]] = {}
    for page, row, _key, _amount in matches:
        taken.setdefault(page, set()).add(row.order)
    out = []
    for page in sorted(set(own)):
        found = taken.get(page, set())
        for row in rows_of.get(page, []):
            before, after = shared.get(page, (False, False))
            if row.order in found or page in shared and not found \
                    or before and row.order < min(found) or after and row.order > max(found):
                continue
            out.append((page, row))
    return out


def table_columns(rows_of: dict[int, list[PrintedRow]], matches: list[Match], keys: list[str]
                  ) -> dict[tuple[int, int], dict[str, int]]:
    """For each table (page, table), the table column each figure column (`keys`) is printed in.

    Read from the saved amounts found in the table itself, since two tables of a page can be laid out differently.
    A table with one amount column for each figure column takes what those amounts leave open from the only column
    left, or from the order the statement's other tables print them in, unless its own headings give the years, or
    the Group and the Company, in another order. What stays unknown is left out: an amount is never shown under a
    guessed year or entity."""
    both = len({key.rpartition(":")[0] for key in keys}) > 1   # the Group and the Company side by side
    votes: dict[tuple[int, int], dict[str, Counter]] = {}
    for page, row, key, amount in matches:
        at = [i for i, printed in row.cells if amount and abs(abs(printed) - abs(amount)) < 0.005]
        if len(at) == 1:   # the same amount in both years does not say which column is which
            votes.setdefault((page, row.table), {}).setdefault(key, Counter())[at[0]] += 1
    printed_in: dict[tuple[int, int], set[int]] = {}
    years: dict[tuple[int, int], tuple[str, ...]] = {}
    entities: dict[tuple[int, int], tuple[str, ...]] = {}
    for page, rows in rows_of.items():
        for row in rows:
            printed_in.setdefault((page, row.table), set()).update(i for i, _amount in row.cells)
            years[page, row.table], entities[page, row.table] = row.years, row.entities
    out, order, order_years, order_entities = {}, {}, (), ()
    for table, found in printed_in.items():
        out[table] = {key: count.most_common(1)[0][0] for key, count in votes.get(table, {}).items()}
        shared = Counter(out[table].values())   # two years in one column: the amounts do not tell them apart
        out[table] = {key: at for key, at in out[table].items() if shared[at] == 1}
        if len(found) != len(keys):
            continue
        _only_one_left(out[table], keys, found)
        if not order and len(out[table]) == len(keys):
            order = {key: sorted(found).index(at) for key, at in out[table].items()}
            order_years, order_entities = years[table], entities[table]
    for table, found in printed_in.items():
        if both and not (entities[table] and entities[table] == order_entities):
            continue   # years alone never say whose they are, nor does a table with no headings
        if len(found) == len(keys) and (years[table] == order_years or not years[table] or not order_years):
            for key, place in order.items():
                if key not in out[table] and sorted(found)[place] not in out[table].values():
                    out[table][key] = sorted(found)[place]
    return out


def _only_one_left(columns: dict[str, int], keys: list[str], found: set[int]) -> None:
    open_keys, open_columns = [k for k in keys if k not in columns], found - set(columns.values())
    if len(open_keys) == 1 and len(open_columns) == 1:
        columns[open_keys[0]] = open_columns.pop()


def amounts(row: PrintedRow, columns: dict[str, int]) -> dict[str, Optional[float]]:
    """The row's amount in each figure column, with the sign printed; None where it prints none."""
    printed = dict(row.cells)
    return {key: printed.get(at) for key, at in columns.items()}


def grid_row(rows_of: dict[int, list[PrintedRow]], own: Iterable[int], values: Iterable[Optional[float]],
             saved_name: Optional[str], after: tuple[int, int] = (0, -1)) -> Optional[tuple[int, PrintedRow]]:
    """The page and printed row an equity grid row stands for, found by its amounts: a balance the template adds
    up itself has no saved line, and an agent sometimes names one year's row after another's. The row of the
    saved name when it prints every amount; else the only one that does, or the first when no name was saved.
    `after` (page, row) leaves out the rows above: a closing balance the year did not move is not the opening one."""
    wanted = [v for v in values if v]
    found = [(page, row) for page in sorted(set(own)) for row in rows_of.get(page, [])
             if wanted and row.label and (page, row.order) > after and all(holds(row, v) for v in wanted)]
    if saved_name is None:
        return found[0] if found else None
    named = [f for f in found if normalise(f[1].label) == normalise(saved_name)]
    return named[0] if named else found[0] if len(found) == 1 else None
