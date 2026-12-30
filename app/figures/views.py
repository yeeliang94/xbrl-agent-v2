"""One statement of a run, laid out for the review screen, in two orders.

- Report order: the lines as the report prints them (by page and order on
  the page), each with the template field it was saved in.
- Template order: every template line in template order, face sheet first,
  including lines with no figure.

Each row carries what the review grid draws (see the prototype's `grid()`):
the printed label, the field label, a cell per column, the page, the
certainty and reason, whether a person edited it, and the row's status.
Figures are read through the figure store.
"""
from __future__ import annotations

import json
import sqlite3
from types import SimpleNamespace
from typing import Optional, Sequence

from app.catalog import lookup
from app.catalog.statements import StatementType
from app.checks.framework import DEFAULT_TOLERANCE
from app.checks.runner import read_checks
from app.figures import printed_only, store
from app.documents.store import NoDocument
from app.figures.sums import add_up
from app.reading import printed, store as reading_store
from app.starting import comparatives

_PERIOD_WORDS = {"CY": "This year", "PY": "Last year"}


class ViewError(ValueError):
    """A statement that cannot be shown. `str()` is one plain sentence."""


class StatementNotInRun(ViewError):
    """The statement is not one of the run's statements."""


def _columns(family: lookup.RunFamily) -> list[dict]:
    return [{"key": f"{scope}:{period}", "entity_scope": scope, "period": period, "matrix_col": None,
             "label": (f"{scope}, {_PERIOD_WORDS[period].lower()}" if family.level == "group"
                       else _PERIOD_WORDS[period])}
            for scope in family.entity_scopes for period in family.periods]


def _cell(figure: Optional[dict], concept: lookup.Concept, printed: Optional[float] = None, *,
          existing_revision: Optional[int] = None) -> dict:
    writable = not (figure and figure["locked"]) and (
        (concept.writable and not concept.is_total)
        or bool(figure and figure["children_status"] == "aggregate_only"))
    return {
        "figure_id": figure["id"] if figure else None,
        "revision": figure.get("revision") if figure else existing_revision,
        "concept_uuid": concept.concept_uuid,
        "value": figure["value"] if figure else None,
        "printed": printed,
        "stated": figure["stated_value"] if figure else None,
        "certainty": figure["certainty"] if figure else "sure",
        "reason": figure["reason"] if figure else "",
        "edited": bool(figure and figure["person_edited"]),
        "origin": figure["origin"] if figure else None,
        "writable": writable,
        "agent_writable": writable and not (figure and (figure["origin"] == "typed_in_workbook" or figure["person_edited"])),
        "lines_sum": figure.get("lines_sum") if figure else None,
        "no_lines": bool(figure and figure.get("no_lines")),
        # A last-year figure kept from the starting workbook: the report's comparative as the agent read
        # it, and whether only its sign differs (step 10e). A person settles a sign question.
        "sign_question": bool(figure and figure["sign_question"]),
        "comparison": figure.get("comparison") if figure else None,
    }


def _differs(cell: dict) -> bool:
    """A total as the report gives it (printed, or with no breakdown) that its lines do not add up to."""
    if cell["stated"] is not None and (cell["value"] is None
                                       or abs(cell["stated"] - cell["value"]) > DEFAULT_TOLERANCE):
        return True
    return cell["lines_sum"] is not None and cell["value"] is not None and \
        abs(cell["lines_sum"] - cell["value"]) > DEFAULT_TOLERANCE


def _status(cells: list[dict], failing: set[str]) -> Optional[str]:
    if any(c["concept_uuid"] in failing for c in cells):
        return "does_not_tally"
    if any(_differs(c) for c in cells):
        return "differs_from_report"
    if any(c.get("no_lines") for c in cells):
        return "no_lines"
    if any(c["figure_id"] and c["certainty"] == "unsure" for c in cells):
        return "unsure"
    if any(c["edited"] for c in cells):
        return "edited"
    return None


def _row(kind: str, label: str, field_label: str, cells: dict[str, dict], failing: set[str], **extra) -> dict:
    present = [c for c in cells.values() if c["figure_id"]]
    unsure = next((c for c in present if c["certainty"] == "unsure"), None)
    return {
        "kind": kind, "label": label, "field_label": field_label, "cells": cells,
        "status": _status(list(cells.values()), failing),
        "certainty": "unsure" if unsure else "sure",
        "reason": (unsure or (present[0] if present else {"reason": ""}))["reason"],
        "edited": any(c["edited"] for c in present),
        **extra,
    }


def _sheet_rank(sheet: str) -> tuple[bool, str]:
    low = sheet.lower()
    return ("sub" in low or "analysis" in low, low)


def _figures_by_key(conn: sqlite3.Connection, run_id: int, template_id: str,
                    uuids: set[str]) -> dict[tuple, dict]:
    """The template's figures. A total with no breakdown also carries what
    the lines saved under it add up to, as `lines_sum`, and `no_lines` when
    none of them is filled: mTool works the total out from its lines, so it
    would show 0 there (and on the face line that repeats it)."""
    figures = {(f["concept_uuid"], f["entity_scope"], f["period"]): f
               for f in store.run_figures(conn, run_id)
               if f["concept_uuid"] in uuids and f["dimension_key"] == ""}
    edges = lookup.edges_for(conn, {template_id})
    compared = comparatives.by_figure(conn, run_id)
    for (uuid, scope, period), figure in figures.items():
        figure["comparison"] = compared.get(figure["id"])
        if figure["children_status"] == "aggregate_only":
            figure["lines_sum"] = add_up(edges.get(uuid, []), lambda child, s=scope, p=period: (
                figures.get((child, s, p)) or {}).get("value"))
            # A total typed over the formula in the starting workbook keeps that typed number when the run is
            # filled into the same file (and a person's edit of it is written into that cell), so it is not 0.
            figure["no_lines"] = (bool(edges.get(uuid)) and figure["value"] is not None
                                  and figure["lines_sum"] is None and not figure["from_workbook"])
    return figures


def statement_view(conn: sqlite3.Connection, run_id: int, statement: str, order: str) -> dict:
    family = lookup.run_family(conn, run_id)
    if family is None:
        raise ViewError("There is no such run.")
    try:
        stmt = StatementType(statement)
    except ValueError as exc:
        raise ViewError("The statement is SOFP, SOPL, SOCI, SOCF or SOCIE.") from exc
    if order not in ("report", "template"):
        raise ViewError("The order is report or template.")
    template_id = family.template_ids.get(stmt)
    if template_id is None:
        raise StatementNotInRun(f"{stmt.value} is not part of this run.")
    concepts = {c.concept_uuid: c for c in lookup.template_concepts(conn, template_id)}
    figures = _figures_by_key(conn, run_id, template_id, set(concepts))
    failing = {c["target_concept_uuid"] for c in read_checks(conn, run_id)
               if c["status"] == "failed" and c["target_concept_uuid"]}
    matrix = any(c.matrix_col for c in concepts.values())
    pages, shared = _own_pages(conn, run_id, stmt)
    rows_of = _printed_rows(conn, run_id, figures, pages) if order == "report" else {}
    if matrix:
        columns, rows = _matrix(family, concepts, figures, failing, order, rows_of, pages)
    elif order == "template":
        columns, rows = _columns(family), _template_rows(conn, family, template_id, concepts, figures, failing)
    else:
        columns, rows = _columns(family), _report_rows(family, concepts, figures, failing, rows_of, pages, shared)
    return {"run_id": run_id, "statement": stmt.value, "variant": family.variants.get(stmt),
            "template_id": template_id, "order": order, "columns": columns, "rows": rows, "pages": pages,
            "sheets": _sheets(conn, template_id, concepts)}


def _own_pages(conn: sqlite3.Connection, run_id: int, stmt: StatementType
               ) -> tuple[list[int], dict[int, tuple[bool, bool]]]:
    """The pages setup recorded for the statement and, for those another statement is printed on too, whether one
    comes before and after this one there, in the order a report prints its statements."""
    pages = {r["statement"]: json.loads(r["pages_json"] or "[]") for r in conn.execute(
        "SELECT statement, pages_json FROM run_statements WHERE run_id = ?", (run_id,))}
    order = [s.value for s in StatementType]
    shared = {}
    for page in pages.get(stmt.value, []):
        others = [order.index(s) for s, own in pages.items() if s != stmt.value and page in own]
        if others:
            here = order.index(stmt.value)
            shared[page] = (min(others) < here, max(others) > here)
    return pages.get(stmt.value, []), shared


def main_sheet(conn, template_id: str) -> Optional[str]:
    """The sheet that holds the statement itself; any other holds its detail."""
    names = [r[0] for r in conn.execute("SELECT DISTINCT sheet FROM template_slots WHERE template_id = ?",
                                        (template_id,))]
    return min(names, key=_sheet_rank, default=None)


def _sheets(conn, template_id, concepts) -> list[dict]:
    """The template's sheets, face sheet first: each one's name, its own title (the label of its first row)
    and the fields on it. A face line that shows a sub-sheet total is on both sheets."""
    slots = conn.execute(
        "SELECT sheet, row, label, canonical_target_id FROM template_slots WHERE template_id = ?",
        (template_id,)).fetchall()
    sheets: dict[str, dict] = {}
    for slot in sorted(slots, key=lambda s: (_sheet_rank(s["sheet"]), s["row"])):
        sheet = sheets.setdefault(slot["sheet"], {"name": slot["sheet"], "title": slot["label"].lstrip("*").strip(),
                                                  "concepts": []})
        uuid = slot["canonical_target_id"]
        if uuid in concepts and uuid not in sheet["concepts"]:
            sheet["concepts"].append(uuid)
    return list(sheets.values())


def _template_rows(conn, family, template_id, concepts, figures, failing) -> list[dict]:
    """Every physical template row, including face rows that show a sub-sheet total."""
    rows = []
    slots = conn.execute(
        "SELECT sheet, row, label, canonical_target_id FROM template_slots WHERE template_id = ?",
        (template_id,)).fetchall()
    for slot in sorted(slots, key=lambda s: (_sheet_rank(s["sheet"]), s["row"])):
        concept = concepts.get(slot["canonical_target_id"])
        if concept is None:
            continue
        label = slot["label"].lstrip("*").strip()
        position = {"concept_uuid": concept.concept_uuid, "sheet": slot["sheet"], "row": slot["row"]}
        if concept.kind == "ABSTRACT":
            rows.append(_row("heading", label, label, {}, failing, **position, page=None, printed_label=None))
            continue
        cells, page, printed_label = {}, None, None
        for col in _columns(family):
            figure = figures.get((concept.concept_uuid, col["entity_scope"], col["period"]))
            cells[col["key"]] = _cell(figure, concept)
            if figure and figure["lines"] and page is None:
                page, printed_label = figure["lines"][0]["page"], figure["lines"][0]["printed_label"]
        rows.append(_row("total" if concept.is_total else "line", label, label, cells, failing,
                         **position, page=page, printed_label=printed_label))
    return rows


def _printed_rows(conn: sqlite3.Connection, run_id: int, figures: dict, own: list[int]
                  ) -> dict[int, list[printed.PrintedRow]]:
    """The printed rows of the statement's own pages and every page the figures cite, from the page
    transcriptions. A run with no transcription (an Excel or Word source, or one not read yet) has none, and the saved order is used."""
    pages = {line["page"] for figure in figures.values() for line in figure["lines"]} | set(own)
    try:
        contents = reading_store.page_contents(conn, run_id, pages)
    except NoDocument:
        return {}
    return {page: printed.printed_rows(content) for page, content in contents.items()}


def _report_rows(family, concepts, figures, failing, rows_of: dict[int, list] | None = None, own: Sequence[int] = (),
                 shared: Optional[dict[int, tuple[bool, bool]]] = None) -> list[dict]:
    """One row per printed line, in the order the report prints them, under the report's own headings: the
    statement's `own` pages first, then the note pages its figures cite. A line of its own pages that no figure
    stands for is shown too, marked `printed_only` (`app/figures/printed_only.py`).

    Each saved line is placed back on its row of the page's transcription, matched by its label and its
    amounts: the row's position orders it, the row's own wording labels it, and the heading printed above
    it is its section. A line the transcription does not show keeps the label, order and section saved with
    it, after the page's matched lines.

    A printed line is shown once, however many fields it fills (live run, 1 December 2026: the face line and
    its note breakdown showed as two identical rows). The row is the face sheet's field, else the one whose
    amounts the line prints, else the one named like the line, else the most specific (not a total); the rest
    join it in `other_fields` where that hides no amount (`_one_row_per_line`). Where a field adds up several
    printed lines, each of its rows carries the amount printed on that line as `part`, shown in place of the sum."""
    rows_of = rows_of or {}
    grouped: dict[tuple, dict] = {}
    for (uuid, scope, period), figure in figures.items():
        concept = concepts[uuid]
        # A field adding up several printed lines shows each line's own amount, while the lines still add up
        # to it; once a person corrects the figure, its value is shown instead.
        total = sum((ln["amount"] or 0) * ln.get("coefficient", 1) for ln in figure["lines"])
        several = len(figure["lines"]) > 1 and figure["value"] is not None and abs(total - figure["value"]) < 0.005
        for line in figure["lines"]:
            key = (line["page"], line["print_order"], line["printed_label"], uuid)
            entry = grouped.setdefault(key, {"concept": concept, "section": line["section"], "cells": {},
                                             "amounts": [], "seen": len(grouped)})
            cell = _cell(figure, concept, line["amount"])
            # What this printed line adds to a field that adds up several, with the field's sign; else None.
            amount = line["amount"]
            cell["part"] = amount * line.get("coefficient", 1) if several and amount is not None else None
            entry["cells"][f"{scope}:{period}"] = cell
            entry["amounts"].append(line["amount"])
    lines: dict[tuple, dict] = {}
    matches: list[printed_only.Match] = []
    statement_rows = {p: rows_of.get(p, []) for p in own}
    for (page, print_order, printed_label, uuid), entry in grouped.items():
        if page in own:
            at = printed.locate(statement_rows, page, printed_label, entry["amounts"])
            page, found = at or (page, None)
        else:
            found = printed.find_row(rows_of.get(page, []), printed_label, entry["amounts"])
        if found is not None:
            matches += [(page, found, key, cell["printed"]) for key, cell in entry["cells"].items()]
            # A total printed with no label is shown by the field it fills; its source label stays the saved
            # one, never words the report lacks.
            place = (page, 0, found.order)
            entry["held"] = sum(1 for a in entry["amounts"] if printed.holds(found, a))
            shown = {"label": found.label or entry["concept"].plain_label, "source": found.label or printed_label,
                     "heading": found.heading}
        else:
            place = (page, 1, print_order, printed.normalise(printed_label))
            shown = {"label": printed_label, "source": printed_label, "heading": entry["section"]}
        slot = lines.setdefault(place, {**shown, "page": page, "print_order": print_order, "entries": []})
        slot["entries"].append(entry)
    columns = _columns(family)
    layout = printed_only.table_columns(statement_rows, matches, [c["key"] for c in columns])
    for page, row in printed_only.left_over(rows_of, own, shared or {}, matches):
        shown = printed_only.amounts(row, layout.get((page, row.table), {}))
        if any(v is not None for v in shown.values()):   # the years of a table's columns can stay unknown
            lines[(page, 0, row.order)] = {"label": row.label, "source": row.label, "heading": row.heading,
                                           "page": page, "entries": [], "row": row, "shown": shown}
    rows, section = [], None
    for place, slot in sorted(lines.items(), key=lambda kv: (
            bool(own) and kv[0][0] not in own, *kv[0][:3], min((e["seen"] for e in kv[1]["entries"]), default=0))):
        entries = sorted(slot["entries"], key=lambda e: (
            _sheet_rank(e["concept"].sheet)[0], -e.get("held", 0),
            printed.normalise(e["concept"].plain_label) != printed.normalise(slot["source"]),
            e["concept"].is_total, e["seen"]))
        heading, page = slot["heading"], slot["page"]
        if heading and heading != section:
            section = heading
            rows.append(_row("heading", heading, heading, {}, failing, concept_uuid=None, sheet=None, row=None,
                             page=page, print_order=None, printed_label=heading))
        if not entries:
            rows.append(_printed_row(slot, columns, failing))
            continue

        def row_of(entry: dict) -> dict:
            c = entry["concept"]

            def other_year(col: dict) -> dict:
                # A column this printed line holds no amount for: the figure itself when it was saved with no
                # printed line, else blank. A figure printed on other lines is not this line's (PR review:
                # a year saved on one of two lines showed its whole figure on the other).
                figure = figures.get((c.concept_uuid, col["entity_scope"], col["period"]))
                return _cell(figure if figure and not figure["lines"] else None, c,
                             existing_revision=figure.get("revision") if figure else None)

            cells = {col["key"]: entry["cells"].get(col["key"]) or other_year(col) for col in columns}
            return _row("total" if c.is_total else "line", slot["label"], c.plain_label, cells, failing,
                        concept_uuid=c.concept_uuid, sheet=c.sheet, row=c.row, page=page,
                        print_order=slot["print_order"], printed_label=slot["source"])

        rows.extend(_one_row_per_line([row_of(e) for e in entries], failing))
    return rows


def _printed_row(slot: dict, columns: list[dict], failing: set[str]) -> dict:
    """A printed line with no figure of its own: its amounts as the page prints them, and nothing to edit."""
    no_field = SimpleNamespace(concept_uuid=None, writable=False, is_total=False)
    cells = {c["key"]: {**_cell(None, no_field), "value": slot["shown"].get(c["key"]),
                        "printed": slot["shown"].get(c["key"])} for c in columns}
    return _row("line", slot["label"], slot["label"], cells, failing,
                concept_uuid=None, sheet=None, row=None, page=slot["page"], print_order=slot["row"].order,
                printed_label=slot["label"], other_fields=[], printed_only=True)


def _grid_row_label(saved: list[tuple[str, str]], template_label: str) -> Optional[str]:
    """The label of an equity grid row as printed, from its saved (label, column name) pairs. An agent
    sometimes adds the column's name to a label ("At 1 April 2024, share capital"). A trailing ", <its
    column's name>" is dropped; then the row is named by the words its labels share: the label when they
    agree, else the text before the last comma that every label starts with, else the template's own row
    name. None when nothing is saved."""
    labels = []
    for text, column in saved:
        text = " ".join((text or "").split())
        if not text:
            continue
        head, _, tail = text.rpartition(",")
        labels.append(head.strip() if head and printed.same_line(tail, column) else text)
    if not labels:
        return None
    if len(set(labels)) == 1:
        return labels[0]
    heads = {label.rsplit(",", 1)[0].strip() for label in labels}
    if len(heads) == 1 and all("," in label for label in labels):
        return heads.pop()
    return template_label


def _shown(cell: dict) -> Optional[float]:
    """The amount a cell shows: its printed line's own part of the field, else the figure."""
    return cell["part"] if cell.get("part") is not None else cell["value"]


def _one_row_per_line(rows: list[dict], failing: set[str]) -> list[dict]:
    """Rows saved from one printed line, best first, shown as one row wherever that hides no amount (live
    runs, 1 December 2026: a face line and its note breakdown, or "Profit and total comprehensive income"
    filed into four equity rows, showed as identical repeated rows). A row joins the first shown row whose
    amounts it agrees with: each of its amounts is blank, nil, or the same, and it fills a cell the shown
    row leaves blank. It is then named in that row's `other_fields`, and the row's status covers it. A row
    with a different non-nil amount stays a row of its own, so no amount is hidden; a nil field filed from
    the line (other comprehensive income under "Profit and total comprehensive income") is named, not drawn."""
    shown: list[dict] = []
    every: dict[int, list[dict]] = {}
    for row in rows:
        target = next((s for s in shown if all(
            not _shown(c) or s["cells"].get(k) is None or _shown(s["cells"][k]) is None
            or abs(_shown(s["cells"][k]) - _shown(c)) < 0.005 for k, c in row["cells"].items())), None)
        if target is None:
            row["other_fields"] = []
            every[id(row)] = list(row["cells"].values())
            shown.append(row)
            continue
        for key, cell in row["cells"].items():
            if _shown(cell) is not None and (target["cells"].get(key) is None or _shown(target["cells"][key]) is None):
                # The cell belongs to the other field: it says so, so the panel names the field it changes.
                target["cells"][key] = {**cell, "field_label": row["field_label"]}
        # Each column's own field: an equity row has one per column, so a comment on any of them is found.
        target["other_fields"].append({
            "concept_uuid": row["concept_uuid"], "field_label": row["field_label"],
            "places": {key: cell["concept_uuid"] for key, cell in row["cells"].items() if cell.get("figure_id")}})
        every[id(target)].extend(row["cells"].values())
        target["status"] = _status(every[id(target)], failing)
    return shown


def _matrix(family, concepts, figures, failing, order, rows_of: dict[int, list] | None = None,
            own: Sequence[int] = ()) -> tuple[list[dict], list[dict]]:
    """The equity statement: one block of rows per entity and period, a column per component."""
    cols = sorted({(c.matrix_col, c.matrix_col_label) for c in concepts.values() if c.matrix_col},
                  key=lambda c: (len(c[0]), c[0]))
    used = {concepts[uuid].matrix_col for (uuid, _s, _p) in figures if concepts[uuid].matrix_col}
    if order == "report":
        cols = [c for c in cols if c[0] in used]
    columns = [{"key": col, "entity_scope": None, "period": None, "matrix_col": col, "label": label}
               for col, label in cols]
    by_row: dict[int, list[lookup.Concept]] = {}
    for c in concepts.values():
        by_row.setdefault(c.row, []).append(c)
    rows = []
    for scope in family.entity_scopes:
        for period in family.periods:
            title = f"{scope}, {_PERIOD_WORDS[period].lower()}" if family.level == "group" else _PERIOD_WORDS[period]
            located = (0, -1)   # the furthest printed row this block has reached
            block, added_up = [], []   # added_up: rows found by their amounts, with no line saved
            for row_number in sorted(by_row):
                members = {c.matrix_col: c for c in by_row[row_number]}
                first = by_row[row_number][0]
                if first.kind == "ABSTRACT":
                    if order == "template":
                        block.append(_row("heading", first.plain_label, first.plain_label, {}, failing,
                                          concept_uuid=first.concept_uuid, sheet=first.sheet, row=row_number,
                                          page=None, entity_scope=scope, period=period, printed_label=None))
                    continue
                cells, saved, page, print_order = {}, [], None, None
                for col in columns:
                    concept = members.get(col["matrix_col"])
                    if concept is None:
                        continue
                    figure = figures.get((concept.concept_uuid, scope, period))
                    line = figure["lines"][0] if figure and figure["lines"] else None
                    cells[col["key"]] = _cell(figure, concept, line["amount"] if line else None)
                    if line:
                        saved.append((line["printed_label"], col["label"]))
                        if page is None:
                            page, print_order = line["page"], line["print_order"]
                # A grid row is a total when its first component is added up (the Total
                # column is a formula on every row).
                leading = members[min(members, key=lambda col: (len(col), col))]
                as_printed = _grid_row_label(saved, first.plain_label)
                found = None
                if order == "report" and (saved or leading.is_total):
                    found = printed_only.grid_row(rows_of or {}, own, (c["value"] for c in cells.values()), as_printed,
                                                  located if row_number == max(by_row) else (0, -1))
                if found is not None:
                    located = max(located, (found[0], found[1].order))
                    as_printed = found[1].label
                    if page is None:
                        page, print_order = found[0], found[1].order
                if rows_of and as_printed is None and row_number == max(by_row) and any(
                        c["value"] for c in cells.values()):
                    as_printed = first.plain_label   # a person's edit moved the closing balance off the printed one
                if order == "report" and as_printed is None:
                    continue
                (added_up if found is not None and not saved else block).append(_row(
                    "total" if leading.is_total else "line",
                    as_printed if order == "report" else first.plain_label, first.plain_label, cells,
                    failing, concept_uuid=None, sheet=first.sheet, row=row_number, page=page,
                    print_order=print_order, entity_scope=scope, period=period, printed_label=as_printed))
            # Several of the template's subtotals can hold one printed line's amounts: the line shows once.
            names = {printed.normalise(r["printed_label"] or "") for r in block}
            for r in added_up:
                if printed.normalise(r["printed_label"]) not in names:
                    names.add(printed.normalise(r["printed_label"]))
                    block.append(r)
            if order == "report":
                if not block:
                    continue
                # The template's movement rows run in the order every equity statement prints them; a
                # line read from another page (other comprehensive income, say) keeps its place among them.
                lines: dict[tuple, list[dict]] = {}
                for r in sorted(block, key=lambda r: r["row"]):
                    lines.setdefault((r["page"], printed.normalise(r["printed_label"] or ""), r["row"]
                                      if not r["printed_label"] else None), []).append(r)
                block = [r for group in lines.values() for r in _one_row_per_line(group, failing)]
            rows.append(_row("heading", title, title, {}, failing, concept_uuid=None, sheet=None, row=None,
                             page=None, entity_scope=scope, period=period, printed_label=None))
            rows.extend(block)
    return columns, rows
