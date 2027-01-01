"""A second, independent reading of the figures, beside the first.

The checks cannot see an amount put in the wrong field: every total stays the same. A second agent, given the
same report and template and nothing of the first one's work, often puts such an amount somewhere else. So it
runs beside the first on a copy of the database, which is then thrown away: nothing it does can touch the
filing. The code compares the two and leaves a comment for a person only where they differ.

Its steps and saves are not in the activity, where they would read as the filing's own: people see its start and
result, and any doubt it has about the setup, as a comment. Its figures and the comparison are kept in the run's folder
(`second-reading-<statements>.json`), beside its transcript and model calls.

It never holds the filing up for long and never fails it: when it does not finish soon after the first agent, or
at all, the run carries on and a comment asks a person to check the fields instead.
"""
from __future__ import annotations

import asyncio
import json
import logging
import shutil
import sqlite3
import tempfile
from contextlib import suppress
from dataclasses import replace
from pathlib import Path
from typing import Any, Callable, Optional, Sequence

from app import db
from app.agents import loop, workbench
from app.catalog.statements import StatementType
from app.extraction import agent, compare, progress
from app.figures import redo, store
from app.guidance import framing
from app.review import comments
from app.runs.events import add_event, insert
from app.scope.fields import names_of, setup_version
from app.utils.atomic_io import write_json_atomic
from app.utils.paths import output_dir, safe_path
from app.utils.words import counted

logger = logging.getLogger(__name__)

WAIT_SECONDS = 120.0   # how long the filing waits for it once the first agent is done
ACTOR = "second reading"
NAME = "Second reading"
STOPPED = "The second reading stopped before it was done."


def _folder() -> Path:
    return safe_path(db.db_path().parent / "second-reading")


def clean_up() -> None:
    """Remove the copies a stopped server left behind. Called at start-up, before any job runs."""
    shutil.rmtree(_folder(), ignore_errors=True)


def say_interrupted(run_id: int, job_id: Optional[int]) -> None:
    """Say so where the server stopped after the first agent finished and before the two were compared: those
    statements are not filled again, so nothing else would tell a person the comparison is missing."""
    with db.connect(immediate=True) as conn:
        begun: dict[str, dict] = {}   # by reading: its start, while nothing says how it came out
        for r in conn.execute("SELECT kind, data_json FROM events WHERE run_id = ? AND source = ? AND kind IN "
                              "('statement', 'notice') ORDER BY id", (run_id, progress.SOURCE)):
            data = json.loads(r["data_json"] or "{}")
            name = data.get("agent") or ""
            if name.startswith(NAME):
                begun.pop(name, None)
                if r["kind"] == "statement":
                    begun[name] = data
        done = progress.finished(conn, run_id)
        for name, data in begun.items():
            missed = [s for s in data.get("statements") or [] if (s, data["entity"]) in done]
            if missed:
                insert(conn, progress.SOURCE, "notice", "The figures were not compared with a second reading: the "
                       "server stopped before it was done.", run_id=run_id, job_id=job_id,
                       data={"entity": data["entity"], "agent": name, "statements": missed, "differences": None})
                not_compared(conn, run_id, data["entity"], missed, "the server stopped before it was done")


def not_compared(conn, run_id: int, entity: str, statements: Sequence[str], why: str) -> None:
    """Put statements no second reading was compared with in For review: until then only the activity said so, and a
    person took the figures for checked twice. One comment each, so comparing one later leaves the others open."""
    comments.close_own(conn, run_id, ACTOR, entity, statements)
    family = agent.run_family(conn, run_id)
    entities, layouts = (family.entity_scopes, family.variants) if family is not None else ((), None)
    for statement in statements:
        comments.add_agent_comment(conn, run_id, ACTOR, {
            "kind": "statement", "statement": statement, "concept_uuid": None, "period": None,
            "entity_scope": entity, "dimension_key": ""},
            f"No second reading checked the {progress.what([statement], entity, entities, layouts)}: {why}. The checks "
            "cannot see an amount in the wrong field, so check which field each amount is in.")


def _make_copy(run_id: int, statements: Sequence[str], version: Optional[int]) -> Path:
    """A copy of the database with these statements as a fresh agent would find them: what a person or a starting
    workbook put there stays, and what an earlier attempt of the figures agent saved is cleared."""
    _folder().mkdir(parents=True, exist_ok=True)
    folder = Path(tempfile.mkdtemp(prefix=f"run-{int(run_id)}-", dir=_folder()))
    try:
        path = folder / "copy.db"
        db.copy_to(path)
        with db.on_copy(path), db.connect(immediate=True) as conn:
            if version is not None and setup_version(conn, run_id) != version:
                raise agent.StaleSetup("The run's setup changed before the second reading started.")
            family = agent.run_family(conn, run_id)
            for s in statements:
                template_id = family.template_ids[StatementType(s)]
                keep = frozenset(k["figure_id"] for k in redo.kept_by_person(conn, run_id, template_id))
                redo.clear_statement(conn, run_id, template_id, ACTOR, "For an independent second reading.", keep=keep)
        return path
    except BaseException:
        shutil.rmtree(folder, ignore_errors=True)
        raise


class SecondReading:
    """One second reading: started beside the first agent, then compared with it, or dropped."""

    def __init__(self, run_id: int, job_id: Optional[int], statements: Sequence[str], entity: str,
                 kept: Sequence[int], version: Optional[int], label: str, name: str,
                 stop_requested: Callable[[], Any]) -> None:
        self.run_id, self.job_id, self.statements, self.entity = run_id, job_id, tuple(statements), entity
        self.kept, self.version, self.label, self.name = kept, version, label, name
        self.stop_requested = stop_requested
        self.path: Optional[Path] = None
        self.task: Optional[asyncio.Task] = None
        self.deps: Any = None
        self.missed: Optional[str] = None   # why it never began

    async def start(self, model_id: str, model: Any, filled: Sequence[str]) -> None:
        """Take the copy, before the first agent saves anything, and start reading. Never raises: a second
        reading that cannot start is one that is not there to compare."""
        # "statement" opens this reading's own entry in the activity, and "completed" or "stopped" ends it. It comes
        # before the copy, so `say_interrupted` also knows of a reading that could not start.
        await self._say("statement", f"Reading the {names_of(self.statements)} a second time, independently.",
                        statements=list(self.statements))
        try:
            self.path = await asyncio.to_thread(_make_copy, self.run_id, self.statements, self.version)
        except agent.StaleSetup:   # the first agent meets the same change and says so
            await self._say("stopped", STOPPED)
            return
        except Exception:  # noqa: BLE001
            logger.warning("Run %s: the second reading could not start.", self.run_id, exc_info=True)
            self.missed = "it could not start"
            await self._say("stopped", "The second reading could not start.")
            return
        self.task = asyncio.create_task(self._read_to_end(model_id, model, filled))

    async def _say(self, kind: str, message: str, **data: Any) -> None:
        try:
            await asyncio.to_thread(add_event, progress.SOURCE, kind, message, run_id=self.run_id, job_id=self.job_id,
                                    data={"entity": self.entity, "agent": self.name, **data})
        except Exception:  # noqa: BLE001 - the figures come first
            logger.warning("Run %s: could not write the second reading's activity.", self.run_id, exc_info=True)

    async def _read_to_end(self, model_id: str, model: Any, filled: Sequence[str]) -> loop.AgentOutcome:
        ended = "stopped"
        try:
            outcome = await self._read(model_id, model, filled)
            ended = "completed" if outcome.status == loop.COMPLETED else ended
            return outcome
        finally:   # when it is dropped too, so its entry never looks as if it were still at work
            await self._say(ended, "The second reading is done." if ended == "completed" else STOPPED)

    async def _read(self, model_id: str, model: Any, filled: Sequence[str]) -> loop.AgentOutcome:
        with db.on_copy(self.path):
            deps, message = agent.build_deps(self.run_id, self.statements, entity=self.entity, filled=filled,
                                             job_id=self.job_id, kept=self.kept)
            deps.agent, deps.resume = self.name, None   # its copy is gone after an interruption, so it starts anew
            deps.event = lambda *a, **k: None
            self.deps = deps
            guidance = framing.prepare(self.run_id, "extract")
            bench = workbench.decide(model_id)

            def should_stop() -> Any:
                with db.connect(live=True) as conn:
                    if self.version is not None and setup_version(conn, self.run_id) != self.version:
                        return agent.SETUP_CHANGED_STOP
                if deps.asked is not None:
                    return agent.ASKED_STOP
                return self.stop_requested()

            spec = agent.spec(model_id, bench, deps, deps.max_steps, guidance, self.label, self.name)
            return await loop.run_agent(
                replace(spec, quiet=True), message, deps=deps,
                run_id=self.run_id, job_id=self.job_id, model=model, readable=deps.outline.readable,
                should_stop=should_stop)

    async def compare_with(self, deps, finished: Sequence[str]) -> None:
        """Compare what this reading saved with what `deps`' agent did, for the statements both finished, and
        leave a comment wherever they differ. Never raises: the figures are finished either way."""
        if self.task is None and self.missed is None:
            return
        found, both, doubt = None, (), None
        try:
            done = (await asyncio.wait({self.task}, timeout=WAIT_SECONDS))[0] if self.task else ()
            outcome = self.task.result() if done else None
            if self.missed is not None:
                said = self.missed
            elif outcome is None:
                said = "it did not finish in time"
            elif self.deps.asked is not None:
                said = "it stopped at a doubt about the setup; see its comment"
                doubt = await asyncio.to_thread(self._doubt)
            elif outcome.status != loop.COMPLETED:
                said = "it could not finish"
            else:
                read = progress.covered(self.deps, True)
                both = tuple(s for s in finished if s in read)
                said = "it did not cover the statements"
                if both:
                    found = await asyncio.to_thread(self._compare, deps, both)
        except Exception:  # noqa: BLE001
            logger.exception("Run %s: the second reading could not be compared.", self.run_id)
            said, found, both = "the comparison failed", None, ()
        message = (f"The figures were not compared with a second reading: {said}." if found is None
                   else _result(found, both, finished))
        logger.info("Run %s: second reading, %s columns: %s", self.run_id, self.entity, message)
        try:
            await asyncio.to_thread(self._record, message, finished, both, found, said, doubt)
        except Exception:  # noqa: BLE001 - the figures are finished either way
            logger.exception("Run %s: could not record how the second reading came out.", self.run_id)

    def _record(self, message: str, finished: Sequence[str], both: Sequence[str],
                found: Optional[list[compare.Difference]], why: str, doubt: Optional[sqlite3.Row]) -> None:
        """How it came out, in the activity and in For review together: `say_interrupted` takes the activity's word
        that a person was told."""
        with db.connect(immediate=True) as conn:
            insert(conn, progress.SOURCE, "notice", message, run_id=self.run_id, job_id=self.job_id,
                   data={"entity": self.entity, "agent": self.name, "statements": list(both),
                         "differences": None if found is None else len(found)})
            if self.version is not None and setup_version(conn, self.run_id) != self.version:
                return
            if found is not None:
                compare.leave(conn, self.run_id, self.entity, ACTOR, both, found)
            if left := [s for s in finished if s not in both]:
                not_compared(conn, self.run_id, self.entity, left, why)
            if doubt is not None:   # the question it would have asked: the first agent met the same report and carried on
                comments.add_agent_comment(conn, self.run_id, ACTOR, {
                    "kind": "statement", "statement": doubt["statement"] or finished[0], "concept_uuid": None,
                    "period": None, "entity_scope": self.entity, "dimension_key": ""},
                    f"A second, independent reading of the report doubts the setup: {doubt['question']}"[:comments.MAX_TEXT])

    def _compare(self, deps, statements: Sequence[str]) -> list[compare.Difference]:
        with db.connect() as conn:
            first = store.current_figures(conn, self.run_id, self.entity)
        with db.on_copy(self.path), db.connect() as conn:
            second = store.current_figures(conn, self.run_id, self.entity)
        found = compare.differences(deps.outline, statements, first, second, deps.kept_by_person)
        self._keep(deps, statements, second, found)
        return found

    def _keep(self, deps, statements: Sequence[str], second: dict, found: Sequence[compare.Difference]) -> None:
        """This reading's figures and the comparison, in the run's folder: its copy of the database goes."""
        saved = [{"field": f.id, "name": f.name, "statement": f.statement, "period": period, "value": row["value"]}
                 for (uuid, period), row in second.items() if (f := deps.outline.for_uuid(uuid)) is not None
                 and f.statement in self.statements and row["value"] is not None and row["origin"] == "agent"]
        name = "+".join(self.statements) + ("-Group" if self.entity != "Company" else "")
        try:
            write_json_atomic(output_dir() / "runs" / f"run-{int(self.run_id)}" / f"second-reading-{name}.json", {
                "compared": list(statements), "figures": saved, "finish": self.deps.finish,
                "differences": [{"field": d.field.id, "name": d.field.name, "text": d.text} for d in found]})
        except Exception:  # noqa: BLE001 - the comments come first
            logger.warning("Run %s: could not write the second reading's record.", self.run_id, exc_info=True)

    def _doubt(self) -> sqlite3.Row:
        with db.on_copy(self.path), db.connect() as conn:
            return conn.execute("SELECT question, statement FROM scope_questions WHERE id = ?",
                                (self.deps.asked,)).fetchone()

    async def close(self) -> None:
        """Stop the reading if it is still at work, and remove its copy."""
        if self.task is not None and not self.task.done():
            self.task.cancel()
        if self.task is not None:
            with suppress(asyncio.CancelledError, Exception):
                await self.task
        if self.path is not None:
            await asyncio.to_thread(shutil.rmtree, self.path.parent, True)


def _result(found: Sequence[compare.Difference], both: Sequence[str], finished: Sequence[str]) -> str:
    left = "" if len(both) == len(finished) else f" It covered only the {names_of(both)}."
    if not found:
        return f"A second, independent reading of the figures agrees with the first.{left}"
    return f"A second, independent reading differs in {counted(len(found), 'place')}; see its comments.{left}"
