"""Score a run's figures against everything the workbook says should be filled.

`app/scoring/compare.py` compares cell by cell. This adds what it leaves out
when judging the app: a statement the run missed counts as missing, a figure
filed in another layout counts as wrong, and an invented figure lowers the
score. Two measures, because one hides the other:

- recovered: of the cells the person filled, the share the app got right;
- correct as submitted: of the cells the app filled, the share that are right.

A wrong figure is *flagged* when the run's For review list names it, or names
a failed check on a total it feeds. A wrong figure that is not flagged is the
one a person may never look at.
"""
from __future__ import annotations

import json
import random
import re
import sqlite3
from typing import Any, Iterable, Optional

from app.catalog.fields import run_edges, run_fields
from app.catalog.lookup import run_family
from app.review.needs_you import needs_you
from app.scoring.attached import run_values
from app.scoring.compare import RunValue, compare, kind_of
from app.scoring.workbook_read import Key, PersonCell
from evaluation.reference import Reference

ZERO = 0.005
SPOTS = 5
WRONG = ("wrong_year", "sign_only", "scale", "different", "extra", "wrong_field", "wrong_layout")


def key_text(key: Iterable[str]) -> str:
    return "|".join(key)


def key_of(text: str) -> Key:
    uuid, period, entity, dimension = text.split("|", 3)
    return uuid, period, entity, dimension


def _filled(value: Optional[float]) -> bool:
    return value is not None and abs(value) >= ZERO


def _agrees(accepted: dict[str, Optional[float]], run: dict[Key, RunValue]) -> bool:
    for text, value in accepted.items():
        held = run.get(key_of(text))
        kind = kind_of(value, held.value if held else None)
        if kind not in (None, "agree", "zero_left_blank") and not (kind == "extra" and not _filled(held.value)):
            return False
    return True


def settled_cells(ref: Reference, settled: list[dict], run: dict[Key, RunValue]) -> tuple[dict, set[Key]]:
    """The reference cells with a person's settled answers in place, and the cells left out of the score.
    Cells settled together are taken together: an amount accepted in either of two fields must be in one."""
    cells, left_out = dict(ref.figures.cells), set()
    for item in settled:
        keys = [key_of(t) for t in item["cells"]]
        if not item["accepted"]:
            left_out.update(keys)
            continue
        chosen = next((a for a in item["accepted"] if _agrees(a, run)), item["accepted"][0])
        for text, value in chosen.items():
            key = key_of(text)
            old = cells.get(key)
            cells[key] = PersonCell(value, False, old.workbook_cell if old else "")
    return cells, left_out


def flags_of(conn: sqlite3.Connection, run_id: int) -> dict:
    """What the run's For review list points a person at. A round keeps this as it was when the run ended, so a
    later change to the list never rewrites an older round's score."""
    figures, cells, totals = set(), set(), set()
    for item in needs_you(conn, run_id)["items"]:
        named = {f for one in (item, *item.get("lines", ())) for f in (one.get("figure_id"), *(one.get("figure_ids") or ())) if f}
        figures |= named
        # An item that names its figures points at those only: one share class in question says nothing of another.
        if item.get("concept_uuid") and (item["kind"] == "failed_check" or not named):
            where = (item["concept_uuid"], item.get("period"), item.get("entity_scope"))
            (totals if item["kind"] == "failed_check" else cells).add(where)
    return {"figures": sorted(figures), "cells": sorted(map(list, cells), key=str), "totals": sorted(map(list, totals), key=str)}


class _Flags:
    def __init__(self, said: dict, edges: dict):
        self.figures = set(said["figures"])
        self.cells = {tuple(c) for c in said["cells"]}
        self.edges = edges
        self.under = {(line, period, entity) for uuid, period, entity in said["totals"]
                      for line in self._lines(uuid, set())}

    def _lines(self, uuid: str, seen: set) -> set[str]:
        if uuid in seen:
            return seen
        seen.add(uuid)
        for child, _ in self.edges.get(uuid, ()):
            self._lines(child, seen)
        return seen

    def holds(self, key: Key, figure_id: Optional[int]) -> bool:
        uuid, period, entity, _ = key
        return figure_id in self.figures or any(
            (uuid, p, entity) in where for p in (period, None) for where in (self.cells, self.under))


def _column(matrix_col: Optional[str], dimension: str) -> Optional[str]:
    """What tells apart two cells with one label: the column of the statement of changes in equity, or the category,
    such as "Ordinary shares"."""
    members = [re.sub(r"(?<=[a-z])(?=[A-Z])", " ", m.split("_", 1)[-1].removesuffix("Member")).capitalize()
               for m in (json.loads(dimension) if dimension else {}).values()]
    return ", ".join(filter(None, [matrix_col, *members])) or None


def where(row: dict) -> str:
    column = f", {row['column']}" if row.get("column") else ""
    return f"{row['statement']}: {row['field']}{column} ({row['entity']})"


def _row(d: dict, kind: str, flagged: bool, **more: Any) -> dict:
    key = (d["concept_uuid"], d["period"], d["entity_scope"], d["dimension_key"])
    return {"key": key_text(key), "kind": kind, "statement": d["statement"], "field": d["field_label"],
            "column": _column(d.get("matrix_col"), d["dimension_key"]), "year": d["period"], "entity": d["entity_scope"],
            "app": d["run_value"], "workbook": d["person_value"], "cell": d["workbook_cell"], "flagged": flagged,
            "figure_id": d["figure_id"], **more}


def _named(rows: list[dict], cells: dict[Key, PersonCell]) -> list[dict]:
    """The same differences with two causes named: an amount in the wrong year, or in the wrong field."""
    spare = [r for r in rows if r["kind"] == "extra"]
    for r in rows:
        uuid, period, entity, dimension = key_of(r["key"])
        other = cells.get((uuid, "PY" if period == "CY" else "CY", entity, dimension))
        if r["kind"] in ("different", "extra") and other and _filled(other.value) and kind_of(other.value, r["app"]) == "agree":
            r["kind"] = "wrong_year"
    for r in rows:
        if r["kind"] != "missing":
            continue
        moved = next((s for s in spare if s["kind"] == "extra" and s["statement"] == r["statement"]
                      and (s["year"], s["entity"]) == (r["year"], r["entity"])
                      and kind_of(r["workbook"], s["app"]) == "agree"), None)
        if moved:
            moved["kind"], moved["belongs_in"], moved["pair"] = "wrong_field", r["field"], r["key"]
            r["filed_in"], r["pair"] = moved["field"], moved["key"]
    return rows


def _measures(agree: int, rows: list[dict]) -> dict:
    wrong = [r for r in rows if r["kind"] in WRONG]
    # A wrong amount in a cell the person filled is both wrong and not recovered; an extra is only wrong.
    not_recovered = sum(r["workbook"] is not None for r in rows)
    should, filled = agree + not_recovered, agree + len(wrong)
    unflagged = sum(not r["flagged"] for r in wrong)
    return {"agree": agree, "should_be_filled": should, "app_filled": filled,
            "recovered": round(agree / should, 4) if should else None,
            "correct": round(agree / filled, 4) if filled else None,
            "safe": round(1 - unflagged / filled, 4) if filled else None,
            "wrong": len(wrong), "wrong_not_flagged": unflagged,
            "missing": sum(r["kind"] == "missing" for r in rows)}


def _outside(conn: sqlite3.Connection, run_id: int, ref: Reference, fields: dict, run: dict[Key, RunValue]) -> list[dict]:
    """Figures the run filed where the workbook has no such field: another layout, or a year it does not report."""
    family = run_family(conn, run_id)
    own = run_fields(conn, family) if family and family.standard else {}
    out = []
    for key, value in run.items():
        info = own.get(key[0])
        if info is None or info.is_total or not _filled(value.value) or (key[0] in fields and key[1] in ref.family.periods):
            continue
        out.append({"concept_uuid": key[0], "period": key[1], "entity_scope": key[2], "dimension_key": key[3],
                    "statement": info.statement, "field_label": info.plain_label, "matrix_col": info.matrix_col,
                    "run_value": value.value, "person_value": None, "workbook_cell": None, "figure_id": value.figure_id})
    return out


def _agreeing(fields: dict, cells: dict[Key, PersonCell], run: dict[Key, RunValue], scored: list[str]) -> list[dict]:
    """A few figures both sides have alike, for a person to check the scoring itself. The same few every time."""
    same = [k for k, c in cells.items() if _filled(c.value) and not c.is_formula and k in run and k[0] in fields
            and fields[k[0]].statement in scored and kind_of(c.value, run[k].value) == "agree"]
    same = random.Random(len(same)).sample(sorted(same), min(SPOTS, len(same)))
    return [{"key": key_text(k), "statement": fields[k[0]].statement, "field": fields[k[0]].plain_label, "entity": k[2],
             "column": _column(fields[k[0]].matrix_col, k[3]), "year": k[1], "value": cells[k].value} for k in same]


def score(conn: sqlite3.Connection, run_id: int, ref: Reference, settled: Iterable[dict] = (),
          flags: Optional[dict] = None) -> dict:
    """The run's figures against the workbook, with `settled` answers in place. `flags`: the run's saved
    `flags_of`, else read now."""
    fields, edges = run_fields(conn, ref.family), run_edges(conn, ref.family)
    run = run_values(conn, run_id)
    cells, left_out = settled_cells(ref, list(settled), run)
    judged = {k: v for k, v in run.items() if k not in left_out}
    result = compare(fields, {k: v for k, v in cells.items() if k not in left_out}, ref.figures.unread,
                     ref.figures.loose, judged, edges, periods=ref.family.periods)
    family = run_family(conn, run_id)
    said = _Flags(flags or flags_of(conn, run_id), {**edges, **(run_edges(conn, family) if family else {})})

    def flagged(d: dict) -> bool:
        return said.holds((d["concept_uuid"], d["period"], d["entity_scope"], d["dimension_key"]), d["figure_id"])

    scored = [s for s in (*ref.layouts, *{f.statement for f in fields.values()} - set(ref.layouts)) if s not in ref.unfilled]
    rows = [_row(d, d["kind"], flagged(d)) for d in result["differences"]
            if d["statement"] in scored and d["kind"] != "zero_left_blank"
            and not (d["kind"] == "extra" and not _filled(d["run_value"]))]
    rows = _named(rows, cells)
    rows += [_row(d, "wrong_layout", flagged(d)) for d in _outside(conn, run_id, ref, fields, run)
             if d["statement"] not in ref.unfilled]
    agree = {s["statement"]: s["score"]["agree"] for s in result["statements"]}
    # A total the template works out is nobody's entry: mTool prints some twice, and neither can then be told apart.
    unread = [n for n in result["not_assessed"] if (n["statement"] in scored or n["statement"] is None)
              and not (n["concept_uuid"] in fields and fields[n["concept_uuid"]].is_total)]
    pages = dict(conn.execute("SELECT l.figure_id, MIN(l.page) FROM figure_lines l JOIN figures f ON f.id = l.figure_id "
                              "WHERE f.run_id = ? GROUP BY l.figure_id", (run_id,)).fetchall())
    for r in rows:
        r["page"] = pages.get(r["figure_id"])
    names = [s for s in scored if agree.get(s) or any(r["statement"] == s for r in rows)]
    names += sorted({r["statement"] for r in rows} - set(names))
    return {**_measures(sum(agree.get(s, 0) for s in scored), rows),
            "statements": {s: _measures(agree.get(s, 0), [r for r in rows if r["statement"] == s]) for s in names},
            "not_read": len(unread), "rows": rows,
            "agreeing": _agreeing(fields, cells, judged, scored)}
