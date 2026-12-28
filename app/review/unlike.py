"""Which printed lines filed under another name a person should look at.

A report hardly ever words a line as the template does, and 1,344 of 1,431 such figures in 22 saved filings held
the answer key's amount, so a difference in wording alone is no reason to ask. The real mistakes were of two kinds,
and both can be seen without knowing any label:

- a line put in a catch-all field ("Other ...") that the report does not itself call other: a better field may exist;
- a line of the statement itself put whole in one field of the detail sheet, whose note may split it.
"""
from __future__ import annotations

import json
import re
import sqlite3
from typing import Optional

from app.catalog import lookup
from app.figures import views

# "Other" inside these names a real thing, not a catch-all.
_NAMES = re.compile(r"\b(?:other comprehensive|trade and other|other than)\b")


def plain(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (text or "").lower()).strip()


def _other(label: str) -> bool:
    return re.search(r"\bothers?\b", _NAMES.sub(" ", plain(label))) is not None


class Lines:
    """The rule, with each statement's own pages and main sheet read once."""

    def __init__(self, conn: sqlite3.Connection, run_id: int, family):
        self.pages: dict[str, set[int]] = {}
        self.main: dict[str, Optional[str]] = {}
        if family is None:
            return
        own = {r["statement"]: set(json.loads(r["pages_json"])) for r in conn.execute(
            "SELECT statement, pages_json FROM run_statements WHERE run_id = ?", (run_id,))}
        for statement, template_id in family.template_ids.items():
            self.pages[template_id] = own.get(statement.value, set())
            self.main[template_id] = views.main_sheet(conn, template_id)

    def to_check(self, concept: lookup.Concept, printed_label: str, page: int) -> bool:
        if plain(printed_label) == plain(concept.plain_label):
            return False
        if _other(concept.plain_label) and not _other(printed_label):
            return True
        return page in self.pages.get(concept.template_id, ()) and concept.sheet != self.main.get(concept.template_id)
