"""The job queue, stored in the `jobs` table.

A job moves queued -> working -> done. A failure moves it to `retry` (run
again later) while attempts remain, and to `failed` when they are used up.
Each claim counts one attempt. An attempt cut short by a server stop does not
count: start-up recovery hands it back for retry. It does count as a restart
(`restarts`): a job cut short that way more than `MAX_RESTARTS` times may be what
stops the server, so the worker gives it up instead of running it again.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Optional, Sequence

from app import db

DEFAULT_MAX_ATTEMPTS = 3
RETRY_DELAY_SECONDS = 5.0
MAX_RESTARTS = 3
# What may work at once. A filing's agents (its specialists) work side by side, six at once on the whole server,
# shared fairly between the filings waiting (`claim`). That leaves room for reading, correction rounds and
# fills. The model calls themselves share one limit (`app/agents/resilience.MAX_CALLS`).
MAX_AT_ONCE = 9
SPECIALISTS = frozenset({"extract", "notes", "reports"})
MAX_SPECIALISTS = 6
KIND_LIMITS = {"read": 2, "fill": 1}
RESTART_ERROR = "The server stopped while this job was working."


@dataclass
class Job:
    id: int
    kind: str
    payload: dict
    status: str
    attempts: int
    max_attempts: int
    last_error: Optional[str]
    run_id: Optional[int]
    stage_id: Optional[int]
    restarts: int = 0

    @property
    def restarted_too_often(self) -> bool:
        return self.restarts > MAX_RESTARTS


def _job(row) -> Job:
    return Job(
        id=row["id"], kind=row["kind"], payload=json.loads(row["payload_json"] or "{}"),
        status=row["status"], attempts=row["attempts"], max_attempts=row["max_attempts"],
        last_error=row["last_error"], run_id=row["run_id"], stage_id=row["stage_id"],
        restarts=row["restarts"],
    )


def _later(seconds: float) -> str:
    when = datetime.now(timezone.utc) + timedelta(seconds=seconds)
    return when.strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def enqueue(
    kind: str,
    payload: Optional[dict[str, Any]] = None,
    *,
    max_attempts: int = DEFAULT_MAX_ATTEMPTS,
    run_id: Optional[int] = None,
    stage_id: Optional[int] = None,
) -> int:
    with db.connect() as conn:
        return enqueue_in(conn, kind, payload, max_attempts=max_attempts, run_id=run_id, stage_id=stage_id)


def enqueue_in(
    conn,
    kind: str,
    payload: Optional[dict[str, Any]] = None,
    *,
    max_attempts: int = DEFAULT_MAX_ATTEMPTS,
    run_id: Optional[int] = None,
    stage_id: Optional[int] = None,
) -> int:
    """`enqueue` inside the caller's transaction, so the job and the rows it
    belongs to are saved together or not at all."""
    if max_attempts < 1:
        raise ValueError("A job needs at least one attempt.")
    stamp = db.now()
    cur = conn.execute(
        "INSERT INTO jobs(kind, payload_json, max_attempts, run_after, run_id, stage_id, "
        "created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
        (kind, json.dumps(payload or {}), max_attempts, stamp, run_id, stage_id, stamp),
    )
    return int(cur.lastrowid)


def get(job_id: int) -> Optional[Job]:
    with db.connect() as conn:
        row = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
    return _job(row) if row else None


def _may_start(row, running: Sequence[Job]) -> bool:
    """Whether a due job may work beside the ones running: never two of one kind on the same filing (or, for a
    job of no filing, at all), and within the limits above."""
    kinds = [j.kind for j in running]
    if any(j.kind == row["kind"] and j.run_id == row["run_id"] for j in running):
        return False
    if row["kind"] in SPECIALISTS and sum(k in SPECIALISTS for k in kinds) >= MAX_SPECIALISTS:
        return False
    return kinds.count(row["kind"]) < KIND_LIMITS.get(row["kind"], MAX_AT_ONCE)


def claim(running: Sequence[Job] = ()) -> Optional[Job]:
    """Take a job that is due and mark it working. `running` are the jobs at work now. The filing with the
    fewest of them goes first, then the job that has waited longest, so one filing never holds up another."""
    stamp = db.now()
    busy = [j.run_id for j in running]
    with db.connect(immediate=True) as conn:
        due = conn.execute("SELECT * FROM jobs WHERE status IN ('queued', 'retry') AND run_after <= ? "
                           "ORDER BY run_after, id", (stamp,)).fetchall()
        due = [r for r in due if _may_start(r, running)]
        if not due:
            return None
        row = min(due, key=lambda r: busy.count(r["run_id"]) if r["run_id"] is not None else 0)
        conn.execute(
            "UPDATE jobs SET status = 'working', attempts = attempts + 1, started_at = ? "
            "WHERE id = ?",
            (stamp, row["id"]),
        )
        row = conn.execute("SELECT * FROM jobs WHERE id = ?", (row["id"],)).fetchone()
    return _job(row)


def complete(job_id: int) -> None:
    with db.connect() as conn:
        conn.execute(
            "UPDATE jobs SET status = 'done', last_error = NULL, finished_at = ? WHERE id = ?",
            (db.now(), job_id),
        )


def _fail(conn, row, error: str, retry_delay: float, for_good: bool) -> str:
    status = "retry" if row["attempts"] < row["max_attempts"] and not for_good else "failed"
    conn.execute(
        "UPDATE jobs SET status = ?, last_error = ?, run_after = ?, finished_at = ? WHERE id = ?",
        (status, error, _later(retry_delay) if status == "retry" else row["run_after"],
         db.now() if status == "failed" else None, row["id"]),
    )
    return status


def fail(job_id: int, error: str, *, retry_delay: float = RETRY_DELAY_SECONDS, for_good: bool = False) -> str:
    """Record a failed attempt, `for_good` when no other may follow. Returns the new status: `retry` or `failed`."""
    with db.connect(immediate=True) as conn:
        row = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
        if row is None:
            raise LookupError(f"No job {job_id}.")
        return _fail(conn, row, error, retry_delay, for_good)


def recover_after_restart() -> int:
    """Put every job left `working` by a previous process back for retry. The
    interrupted attempt is not a failed one, so it is not counted against the
    job's attempts, only as a restart. Returns how many were handed back for retry."""
    with db.connect(immediate=True) as conn:
        # An answer can queue a replacement while the old attempt is still winding down.
        # A newer attempt owns this stage, even if it has since been stopped by the user.
        conn.execute(
            "UPDATE jobs AS old SET status = 'done', finished_at = ?, last_error = ? "
            f"WHERE old.status = 'working' AND old.kind IN ({', '.join('?' * len(SPECIALISTS))}) AND EXISTS ("
            "SELECT 1 FROM jobs AS newer WHERE newer.run_id = old.run_id AND newer.kind = old.kind "
            "AND newer.stage_id = old.stage_id AND newer.id > old.id)",
            (db.now(), "A newer job replaced this attempt before the restart.", *sorted(SPECIALISTS)))
        cur = conn.execute(
            "UPDATE jobs SET status = 'retry', attempts = MAX(attempts - 1, 0), restarts = restarts + 1, "
            "last_error = ?, "
            "run_after = ?, finished_at = NULL WHERE status = 'working'",
            (RESTART_ERROR, db.now()),
        )
    return cur.rowcount
