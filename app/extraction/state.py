"""What the figures agent's tools share during one run.

Its tools carry the note on the room left (`app/agents/budget.py`): tool
results say how many steps and how much time are left once 70% and 90% of
them are used, and the result before the last step says the next reply is
the last, so the agent reports what it finished instead of being cut off
(v1 lesson, owner's note "project_harness_learnings").
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field, replace
from typing import Any, Optional

from app.agents.budget import WARN_AT, budget_note, budgeted  # noqa: F401 - the agents import them from here
from app.agents.pages import PageSource
from app.catalog.lookup import RunFamily
from app.extraction.outline import Outline
from app.notes.source import note_spans
from app.reading.printed import PrintedRow, printed_rows
from app.runs.events import add_event

logger = logging.getLogger(__name__)

NAME = "figures"
COMPANY = "Company"


@dataclass
class FiguresDeps(PageSource):
    family: RunFamily
    outline: Outline
    statements: tuple[str, ...] = ("SOFP",)   # the statements it fills, in order; never empty
    statement_pages: list[int] = field(default_factory=list)   # every page they are printed on
    pages_of: dict[str, list[int]] = field(default_factory=dict)   # statement -> its printed pages
    entity: str = COMPANY                 # the columns it fills: Group or Company
    year: Optional[int] = None            # the year its CY figures end in
    filled: tuple[str, ...] = ()          # statements finished before this run, for the checks across them
    max_steps: int = 60
    job_id: Optional[int] = None
    setup_version: Optional[int] = None   # run_setup.version when this agent started; writes check it
    stale: bool = False                   # True once a setup change invalidates this agent's snapshot
    writes: int = 0                       # save or clear calls that changed something
    checked_at: int = -1                  # `writes` when the checks last ran
    checks_open: list[str] = field(default_factory=list)   # action required at the last run_checks
    explained: list = field(default_factory=list)   # the printed lines the agent explained (CoverageLine)
    coverage: Optional[list[dict]] = None   # the account of the printed lines, saved and explained
    coverage_advice: set = field(default_factory=set)   # its advice already given
    coverage_open: Optional[list[str]] = None   # what it left unaccounted for; None until worked out
    covered: set = field(default_factory=set)   # the statements the account has lines for
    refused_finish: bool = False
    asked_whole: set = field(default_factory=set)   # fields asked about once at the finish (`splits.ask_again`)
    finish: Optional[dict] = None
    asked: Optional[int] = None           # the scope question asked; the run stops after the tool
    # (field, period) of the figures a person chose to keep through a redo: the tools leave them as they are
    kept_by_person: set = field(default_factory=set)
    warned: set = field(default_factory=set)
    advised: dict = field(default_factory=dict)   # advice point -> the field's value when it was given
    defined: set = field(default_factory=set)   # the fields whose official definition the agent has been given
    notes: list[dict] = field(default_factory=list)   # the report's notes: number, title, first_page, last_page
    rows_of_notes: Optional[dict] = None  # note number -> `note_rows`, once read
    resume: Any = None                    # how this run is taken up after an interruption (app/agents/resume.py)
    actor_name: str = NAME                # who the figure store records for this agent's writes
    source: str = NAME                    # the events' source
    agent: Optional[str] = None           # the agent's name on its Activity rows, such as "Figures, Group"

    # What the notes on steps and time left ask for; the Reviewer says its own.
    SOON_NOTE = "Save what is left, run the checks, explain the printed lines left and finish before they run out."
    LAST_NOTE = "Stop calling tools and finish now: say what you saved and list what is left in unresolved."

    @property
    def periods(self) -> tuple[str, ...]:
        return self.family.periods

    def note_rows(self, cited: str) -> list[tuple[int, PrintedRow]]:
        """Every row with amounts that the notes `cited`, such as "3" or "4, 5(a)", print in their own tables, with
        its page: two notes often share a page. No two tables have one number, so that rows of one note are never
        added to another's. The notes are read once."""
        if self.rows_of_notes is None:
            self.rows_of_notes, before = {}, 0
            for note, span in zip(self.notes, note_spans(self.contents, self.notes, self.page_count)):
                number = re.search(r"\d+", note["number"] or "")
                for page in dict.fromkeys(b.page for b in span) if number else ():
                    own = {**self.contents[page], "blocks": [b.data for b in span if b.page == page]}
                    self.rows_of_notes.setdefault(number[0], []).extend(
                        (page, replace(row, table=before + row.table)) for row in printed_rows(own, restore_commas=True))
                    before += len(own["blocks"])
        wanted = [m[0] for part in re.split(r"[\s,&/]+", cited) if (m := re.match(r"\d+", part))]
        return [found for number in dict.fromkeys(wanted) for found in self.rows_of_notes.get(number, [])]

    def owns(self, f: Any) -> bool:
        """Whether a field belongs to a statement this run fills."""
        return f is not None and f.statement in self.statements

    def comment_entity(self, given: Optional[str]) -> tuple[Optional[str], Optional[str]]:
        """(the entity an agent's comment goes on, None) or (None, the refusal): the columns this run fills."""
        if given is not None and given != self.entity:
            return None, f"This run fills the {self.entity} figures, so a comment goes on those."
        return self.entity, None

    def shown_entities(self) -> tuple[str, ...]:
        """Whose saved values show_section shows: this run's own columns."""
        return (self.entity,)

    def event(self, kind: str, message: str, data: Optional[dict] = None, pages: Any = None) -> None:
        """A progress row for the run's activity, with the pages it concerns. Never ends the work.
        Same rule as the shared loop's `Recorder.event`: a person reads the message, so field ids become
        names (`Outline.readable`), and the agent's own wording is kept in `data["raw"]` when it changed."""
        try:
            shown = self.outline.readable(message)
            if shown != message:
                data = {**(data or {}), "raw": message}
            if self.agent:
                data = {**(data or {}), "agent": self.agent}
            add_event(self.source, kind, shown, run_id=self.run_id, job_id=self.job_id, data=data, pages=pages)
        except Exception:  # noqa: BLE001
            logger.warning("Could not record an agent event", exc_info=True)
