"""The "Needs you" list: everything that waits for a person, in one list
(decision record 3, item 4; document-agent-lessons 5.2).

Order: failed checks, Unsure figures, Unsure report fields, open agent comments, notes (too long,
to check, not placed, source gaps, missing required fields), then one group of alike lines answered at once. It ends with `passed`, the
figures holding a value that no item names. Each item carries what the
browser needs to open it.
"""
from __future__ import annotations

import re
import sqlite3
from typing import Optional, Sequence

from app.catalog import lookup
from app.catalog.reports import REPORTS, report_fields
from app.checks.runner import read_checks
from app.figures import store
from app.notes import field_text, note_figures, store_reports
from app.notes import store_rows as note_rows
from app.notes.state import PROSE_STATEMENT
from app.review import comments, note_parts, unlike

PERIOD_WORDS = {"CY": "this year", "PY": "last year"}


class _Fields:
    """Field labels and statements, each read once."""

    def __init__(self, conn: sqlite3.Connection, run_id: int):
        self.conn, self.family, self.cache = conn, lookup.run_family(conn, run_id), {}

    def concept(self, uuid: Optional[str]) -> Optional[lookup.Concept]:
        if not uuid:
            return None
        if uuid not in self.cache:
            self.cache[uuid] = lookup.concept(self.conn, uuid)
        return self.cache[uuid]

    def where(self, uuid: Optional[str], period: Optional[str], entity: Optional[str], figure_id: Optional[int]
              ) -> dict:
        concept = self.concept(uuid)
        statement = self.family.statement_of(concept.template_id) if concept and self.family else None
        out = {"statement": statement.value if statement else None, "concept_uuid": uuid, "period": period,
               "entity_scope": entity, "figure_id": figure_id}
        code = None if statement or concept is None else note_figures.numeric_code(self.family, concept.template_id)
        if code:   # a share capital or related-party figure: opened on the note that shows it
            out.update(statement=code, note_id=note_figures.holding_note(self.conn, self.family.run_id,
                                                                         concept.template_id))
        return out

    def title(self, uuid: Optional[str], period: Optional[str]) -> str:
        concept = self.concept(uuid)
        label = concept.plain_label if concept else "The statement"
        return f"{label}, {PERIOD_WORDS[period]}" if period in PERIOD_WORDS else label


def _figure_id(conn: sqlite3.Connection, run_id: int, uuid, period, entity) -> Optional[int]:
    if not uuid or not period:
        return None
    row = conn.execute("SELECT id FROM figures WHERE run_id = ? AND concept_uuid = ? AND period = ? "
                       "AND entity_scope = ? AND dimension_key = ''", (run_id, uuid, period, entity)).fetchone()
    return int(row[0]) if row else None


def _commented(conn: sqlite3.Connection, run_id: int) -> set[tuple]:
    """The figures an open agent's comment asks about already, by field, entity and year (None: every year)."""
    return {(r["concept_uuid"], r["entity_scope"], r["period"]) for r in conn.execute(
        "SELECT concept_uuid, entity_scope, period FROM comments WHERE run_id = ? AND author_kind = 'agent' "
        "AND status = 'open' AND concept_uuid IS NOT NULL", (run_id,))}


def alike_lines(conn: sqlite3.Connection, run_id: int, fields: _Fields) -> list[dict]:
    """Figures from a printed line filed under another name that a person should look at (`unlike.Lines`), that no
    person confirmed since their last change and nothing else in the list asks about. A zero misplaces no amount."""
    out = []
    lines, commented = unlike.Lines(conn, run_id, fields.family), _commented(conn, run_id)
    for r in conn.execute(
            # An Unsure figure or one with a sign question stays its own item: accepting a name never settles it.
            "SELECT f.id, f.concept_uuid, f.period, f.entity_scope, f.dimension_key, f.reason, f.revision, "
            "l.printed_label, l.page FROM figures f "
            "JOIN figure_lines l ON l.figure_id = f.id WHERE f.run_id = ? AND COALESCE(f.value, 0) != 0 "
            "AND f.status != 'not_disclosed' AND f.origin = 'agent' AND f.certainty = 'sure' "
            "AND f.sign_question = 0 ORDER BY f.id, l.id", (run_id,)):
        concept = fields.concept(r["concept_uuid"])
        if concept is None or {(r["concept_uuid"], r["entity_scope"], p) for p in (None, r["period"])} & commented \
                or not lines.to_check(concept, r["printed_label"], r["page"]):
            continue
        last = conn.execute("SELECT action, actor_kind FROM figure_history WHERE figure_id = ? "
                            "AND action != 'calculate' ORDER BY id DESC LIMIT 1", (r["id"],)).fetchone()
        if last is not None and last["action"] == "confirm" and last["actor_kind"] == "person":
            continue
        if out and out[-1]["figure_id"] == r["id"]:
            continue   # one entry per figure, from its first differing line
        out.append({"figure_id": r["id"], "printed_label": r["printed_label"], "field_label": concept.plain_label,
                    "reason": r["reason"], "revision": r["revision"], "dimension_key": r["dimension_key"],
                    **{k: v for k, v in fields.where(r["concept_uuid"], r["period"], r["entity_scope"],
                                                     r["id"]).items() if k != "figure_id"}})
    return out


def _by_line(alike: list[dict]) -> list[dict]:
    """One entry per printed line and field, however many years it holds: this year's, with every figure's id and
    revision, and each different reason."""
    out: dict[tuple, dict] = {}
    for a in sorted(alike, key=lambda a: a["period"] != "CY"):
        key = (a["concept_uuid"], a["entity_scope"], a["dimension_key"], unlike.plain(a["printed_label"]))
        line = out.setdefault(key, {**a, "figure_ids": [], "revisions": {}})
        line["figure_ids"].append(a["figure_id"])
        line["revisions"][a["figure_id"]] = a["revision"]
        if a["reason"] not in line["reason"]:
            line["reason"] = f"{line['reason']} {a['reason']}".strip()
    return sorted(out.values(), key=lambda a: min(a["figure_ids"]))


def _waiting(conn: sqlite3.Connection, run_id: int, comment: dict) -> list[sqlite3.Row]:
    """The filled figures a comment asks about, its one year or every year of the line, that no person has
    confirmed since it was written. A comment that names no category asks about each category of its field."""
    t = comment["target"]
    return conn.execute(
        "SELECT f.id, f.period, f.dimension_key, f.sign_question FROM figures f WHERE f.run_id = ? AND f.concept_uuid = ? AND f.entity_scope = ? "
        "AND ? IN ('', f.dimension_key) AND f.period = COALESCE(?, f.period) AND f.value IS NOT NULL "
        "AND f.status != 'not_disclosed' AND NOT EXISTS (SELECT 1 FROM figure_history h WHERE h.id = "
        "(SELECT MAX(id) FROM figure_history WHERE figure_id = f.id AND action != 'calculate') "
        "AND h.action = 'confirm' AND h.actor_kind = 'person' AND h.changed_at >= ?) ORDER BY f.period",
        (run_id, t["concept_uuid"], t["entity_scope"], t["dimension_key"], t["period"],
         comment["created_at"])).fetchall()


def _unsure_figures(conn: sqlite3.Connection, run_id: int, fields: _Fields, agent_comments: list[dict]
                    ) -> tuple[list[dict], set[int]]:
    """(one item per Unsure field, both years together, the comments those items take in). An agent often marks a
    figure Unsure and comments on it too: that is one question, so the comment's words go with the item."""
    rows: dict[tuple, list] = {}
    for r in conn.execute("SELECT * FROM figures WHERE run_id = ? AND certainty = 'unsure' ORDER BY id", (run_id,)):
        # A sign question is about its own year, so that figure is never answered along with the other.
        alone = r["period"] if r["sign_question"] else None
        rows.setdefault((r["concept_uuid"], r["entity_scope"], r["dimension_key"], alone), []).append(r)
    items, taken = [], set()
    for (uuid, entity, dimension, alone), found in rows.items():
        found.sort(key=lambda r: r["period"] != "CY")
        periods, ids = {r["period"] for r in found}, [r["id"] for r in found]
        said = list(dict.fromkeys(r["reason"] for r in found if r["reason"]))
        # Whole-line comments first: a year one of them brings in takes that year's own comments with it.
        for c in sorted(agent_comments, key=lambda c: c["target"]["period"] is not None):
            t = c["target"]
            if c["several"] or (t["concept_uuid"], t["entity_scope"]) != (uuid, entity) or t["dimension_key"] not in ("", dimension) \
                    or (t["period"] or found[0]["period"]) not in periods or c["id"] in taken:
                continue
            # A comment on the whole line asks about a sure year too, so that year joins the question. A sign question
            # on either side, or another category, is answered apart, and the comment stays its own item.
            more = [r for r in _waiting(conn, run_id, c) if r["id"] not in ids]
            if more and (alone or any(r["sign_question"] or r["dimension_key"] != dimension for r in more)):
                continue
            ids += [r["id"] for r in more]
            periods |= {r["period"] for r in more}
            taken.add(c["id"])
            if c["text"] not in said:
                said.append(c["text"])
        items.append({"kind": "unsure", "title": fields.title(uuid, found[0]["period"] if len(ids) == 1 else None),
                      "message": " ".join(said), "figure_ids": ids,
                      **fields.where(uuid, found[0]["period"], entity, found[0]["id"])})
    return items, taken


def _line_figures(conn: sqlite3.Connection, run_id: int, target: dict) -> list[int]:
    """The figures a comment on a whole line is about, this year's first."""
    if target["period"] or not target["concept_uuid"]:
        return [target["figure_id"]] if target["figure_id"] else []
    return [r[0] for r in conn.execute(
        "SELECT id FROM figures WHERE run_id = ? AND concept_uuid = ? AND entity_scope = ? AND dimension_key = ? "
        "AND value IS NOT NULL AND status != 'not_disclosed' AND sign_question = 0 ORDER BY period",
        (run_id, target["concept_uuid"], target["entity_scope"], target["dimension_key"]))]


_NO_FIGURE = {"statement": None, "concept_uuid": None, "period": None, "entity_scope": None, "figure_id": None}


def _note_item(kind: str, title: str, message: str, **where) -> dict:
    return {"kind": kind, "title": title, "message": message, **_NO_FIGURE, **where}


def _note_name(n) -> str:
    """A note's title, with its part when it is split across fields, so two parts are told apart."""
    title = note_parts.note_title(n)
    return f"{title}, part {n['part']}" if n["parts"] > 1 else title


def _first_sentence(text: str, limit: int = 90) -> str:
    """The start of an agent's comment, as the title of a comment that names no figure or note."""
    flat = " ".join((text or "").split())
    sentence = re.split(r"(?<=[.;])\s", flat, maxsplit=1)[0].rstrip(".;")
    return sentence if len(sentence) <= limit else sentence[:limit].rsplit(" ", 1)[0] + "…"


def report_items(conn: sqlite3.Connection, run_id: int) -> list[dict]:
    """Report fields the reports agent left Unsure, or a report's wording it saved with words that may be missing:
    each waits for a person, like an Unsure figure."""
    rows = {(r["report"], r["element_id"]): r for r in conn.execute(
        "SELECT report, element_id, reason FROM report_fields WHERE run_id = ? AND (status = 'unsure' OR "
        "(status = 'filled' AND actor_kind = 'agent' AND blocks_json IS NOT NULL AND reason != ''))", (run_id,))}
    if not rows:
        return []
    run = conn.execute("SELECT standard FROM runs WHERE id = ?", (run_id,)).fetchone()
    if run is None or not run["standard"]:
        return []
    out = []
    for report in REPORTS:
        for f in report_fields(report, run["standard"].lower()):
            row = rows.get((report, f.element_id))
            if row is not None:
                out.append({"kind": "unsure", "title": f.label, "message": row["reason"], **_NO_FIGURE,
                            "statement": report, "field_id": f.field_id})
    return out


def notes_items(conn: sqlite3.Connection, run_id: int) -> list[dict]:
    """What the notes need from a person, in order: fields too long for mTool, notes to check, notes in no
    field, open source gaps, and required fields no note fills that nobody left empty."""
    notes = conn.execute("SELECT * FROM notes WHERE run_id = ? ORDER BY node_uuid IS NULL, template_id, node_uuid, "
                         "position, id", (run_id,)).fetchall()
    if not notes and conn.execute("SELECT 1 FROM note_reports WHERE run_id = ? LIMIT 1", (run_id,)).fetchone() is None:
        return []
    long, check, loose = [], [], []
    seen: set[str] = set()
    house = field_text.house(conn)
    for n in notes:
        title = _note_name(n)
        uuid = n["node_uuid"]
        if uuid is None:
            loose.append(_note_item("unplaced_note", title, "This note is in no field, so mTool will not get it.",
                                    note_id=n["id"]))
            continue
        if uuid not in seen:
            seen.add(uuid)
            text = field_text.prepared(conn, run_id, uuid, house)
            if text is not None and text.too_long:
                long.append(_note_item(
                    "note_too_long", note_rows.field_label(conn, uuid) or title,
                    f"{text.chars:,} of {text.limit:,} characters with all styling dropped. Nothing was cut; "
                    "split the field's notes or move one.", note_id=n["id"], node_uuid=uuid))
        # A look the agent could not tell from the page shows on the note itself; only a flag is worth asking about.
        if n["format_state"] == "check_formatting" or n["certainty"] == "unsure":
            why = n["format_reason"] if n["format_state"] == "check_formatting" else ""
            why = " ".join(x for x in (why, n["certainty_reason"] if n["certainty"] == "unsure" else "") if x)
            check.append(_note_item("note_to_check", title, why or "The notes agent was not sure of this note.",
                                    note_id=n["id"]))
    gaps, missing = [], []
    for r in store_reports.public_reports(conn, run_id):
        if r["status"] != "open":
            continue
        if r["kind"] == "source_gap":
            note = next((n for n in notes if n["id"] == r["note_id"]), None)
            nowhere = r["reason"] == store_reports.NOWHERE
            if nowhere and note and note["node_uuid"] is None:   # already in the list, as a note in no field
                continue
            # A gap with no note (a note the report lacks) is titled by its own first sentence, so two such
            # gaps are told apart in the list.
            gaps.append(_note_item("unplaced_note" if nowhere else "note_gap", _note_name(note) if note else
                                   (store_reports.called(r["note_number"]) if r["note_number"]
                                    else _first_sentence(r["reason"]) or "The notes"),
                                   r["reason"], note_id=r["note_id"], report_id=r["id"]))
        elif r["kind"] == "missing_mandatory_field" and not any(n["node_uuid"] == r["node_uuid"] for n in notes):
            missing.append(_note_item("missing_field", r["field_label"] or "A required field", r["reason"],
                                      report_id=r["id"]))
    return long + check + loose + gaps + missing


def needs_you(conn: sqlite3.Connection, run_id: int) -> dict:
    fields = _Fields(conn, run_id)
    items: list[dict] = []
    for c in read_checks(conn, run_id):
        if c["status"] != "failed":
            continue
        uuid = c["target_concept_uuid"]
        items.append({"kind": "failed_check", "title": c["title"], "message": c["message"], "check": c["name"],
                      **fields.where(uuid, c["period"], c["entity_scope"],
                                     _figure_id(conn, run_id, uuid, c["period"], c["entity_scope"]))})
    agent_comments = [c for c in comments.list_comments(conn, run_id, ["open"]) if c["author_kind"] == "agent"]
    unsure, taken = _unsure_figures(conn, run_id, fields, agent_comments)
    items += unsure
    items += report_items(conn, run_id)
    for c in agent_comments:
        if c["id"] in taken:
            continue
        t = c["target"]
        if t["statement"] == PROSE_STATEMENT:   # the notes agent's comment on the notes as a whole
            items.append({"kind": "agent_comment", "title": _first_sentence(c["text"]) or "The notes",
                          "message": c["text"],
                          "comment_id": c["id"], **_NO_FIGURE, "statement": PROSE_STATEMENT, "target_kind": "notes"})
            continue
        items.append({"kind": "agent_comment", "title": fields.title(t["concept_uuid"], t["period"]),
                      "message": c["text"], "comment_id": c["id"], "figure_ids": _line_figures(conn, run_id, t),
                      **fields.where(t["concept_uuid"], t["period"], t["entity_scope"], t["figure_id"]),
                      **({"statement": t["statement"]} if t["statement"] else {})})
    items += notes_items(conn, run_id)
    alike = alike_lines(conn, run_id, fields)
    if alike:
        lines = _by_line(alike)
        count = len(lines)
        items.append({"kind": "alike", "title": f"Check the field of {count} line{'s' if count != 1 else ''}",
                      "message": f"For example “{lines[0]['printed_label']}” filed as {lines[0]['field_label']}.",
                      "count": count, "lines": lines})
    named = {f for i in items for f in (i.get("figure_id"), *i.get("figure_ids", ())) if f} | {line["figure_id"] for line in alike}
    filled = [r[0] for r in conn.execute("SELECT id FROM figures WHERE run_id = ? AND value IS NOT NULL "
                                         "AND status != 'not_disclosed'", (run_id,))]
    return {"items": items, "passed": sum(1 for f in filled if f not in named)}


CHANGED = "An amount here has changed since you opened it, so nothing was confirmed. Check it and choose Right again."


def settle_figures(conn: sqlite3.Connection, run_id: int, figure_id: int, email: str, also: Sequence[int] = (),
                   comment_ids: Sequence[int] = (), seen: Optional[dict[int, Optional[float]]] = None) -> dict:
    """A person says this figure is right, with the same line's other figures in `also`: confirm each, and mark
    done the agents' comments on that line the person was shown (`comment_ids`), so one answer is enough. A comment
    that also asks about a year no person has confirmed stays open, and so does one that asks about other fields too:
    only Done closes that. `seen` holds the amounts on the person's screen, by figure: when one has changed since,
    nothing is confirmed."""
    actor = store.Actor("person", email)
    for shown, value in (seen or {}).items():
        now = conn.execute("SELECT value FROM figures WHERE run_id = ? AND id = ?", (run_id, shown)).fetchone()
        if now is not None and now["value"] != value:
            raise store.Refused(CHANGED)
    figure = store.confirm_figure(conn, run_id, figure_id, actor)
    line = (figure["concept_uuid"], figure["entity_scope"], figure["dimension_key"])
    for other in dict.fromkeys(i for i in also if i != figure_id):
        found = conn.execute("SELECT concept_uuid, entity_scope, dimension_key FROM figures WHERE run_id = ? AND id = ?",
                             (run_id, other)).fetchone()
        if found is None or tuple(found) != line:
            raise store.Refused("Only figures of the same line can be confirmed together.")
        store.confirm_figure(conn, run_id, other, actor)
    for c in comments.list_comments(conn, run_id, ["open"]) if comment_ids else []:
        if c["id"] in comment_ids and c["author_kind"] == "agent" and not c["several"] \
                and (c["target"]["concept_uuid"], c["target"]["entity_scope"]) == line[:2] \
                and c["target"]["dimension_key"] in ("", line[2]) \
                and not _waiting(conn, run_id, c):
            comments.mark_done(conn, run_id, c["id"], email)
    return figure


def accept_alike(conn: sqlite3.Connection, run_id: int, email: str, seen: dict[int, int]) -> dict:
    """Confirm the alike lines the person has `seen`, each figure by id and revision: a "confirm" history row each, so
    they leave the list. A line with a figure that joined the list, left it or changed since is not accepted, not even
    in part. `accepted` holds each figure's history row, for Undo."""
    actor, accepted = store.Actor("person", email), {}
    lines = _by_line(alike_lines(conn, run_id, _Fields(conn, run_id)))
    now = {figure_id: revision for line in lines for figure_id, revision in line["revisions"].items()}
    # The field of a figure no longer listed as it was shown, such as last year's, cleared or marked unsure since.
    changed = {tuple(r) for i, revision in seen.items() if now.get(i) != revision for r in conn.execute(
        "SELECT concept_uuid, entity_scope, dimension_key FROM figures WHERE run_id = ? AND id = ?", (run_id, i))}
    for line in lines:
        if (line["concept_uuid"], line["entity_scope"], line["dimension_key"]) in changed:
            continue
        if all(seen.get(figure_id) == revision for figure_id, revision in line["revisions"].items()):
            for figure_id in line["figure_ids"]:
                store.confirm_figure(conn, run_id, figure_id, actor, settle=False)
                accepted[figure_id] = store.latest_change(conn, run_id, figure_id)
    return {**needs_you(conn, run_id), "accepted": accepted}


def undo_accept(conn: sqlite3.Connection, run_id: int, email: str, accepted: Sequence[int]) -> dict:
    """Take an Accept all back: each of its figures waits in the list again. Refused, changing nothing, when one
    has changed since."""
    actor = store.Actor("person", email)
    for history_id in accepted:
        row = conn.execute("SELECT figure_id, action, actor_kind FROM figure_history WHERE run_id = ? AND id = ?",
                           (run_id, history_id)).fetchone()
        if row is None or row["action"] != "confirm" or row["actor_kind"] != "person":
            raise store.Refused("There is no such acceptance in this run's history.")
        if store.latest_change(conn, run_id, row["figure_id"]) != history_id:   # a later confirmation is its own answer
            raise store.Refused("One of these lines has been changed or confirmed since, so nothing was undone.")
        store.undo_change(conn, run_id, row["figure_id"], history_id, actor)
    return needs_you(conn, run_id)
