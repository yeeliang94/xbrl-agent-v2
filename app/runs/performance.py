"""Performance of one filing, using the same read transaction as its trace export.

Workflow status tells a person when they can review. Processing outcome separately
describes what the automated stages managed to finish. Neither validates a filing.
"""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime

from app.catalog.lookup import run_family
from app.extraction import progress
from app.runs.cost import run_cost

SPECIALISTS = ("extract", "notes", "reports")


def _seconds(start, end):
    if not start or not end:
        return None
    return round((datetime.fromisoformat(end) - datetime.fromisoformat(start)).total_seconds(), 3)


def _timing(conn, run_id):
    jobs = []
    for row in conn.execute("SELECT id, kind, status, attempts, created_at, started_at, finished_at "
                            "FROM jobs WHERE run_id = ? ORDER BY id", (run_id,)):
        # A reclaimed job has only its latest start time. Earlier work is not queue time.
        jobs.append({"id": row["id"], "kind": row["kind"], "status": row["status"],
                     "attempts": row["attempts"], "created": row["created_at"], "end": row["finished_at"],
                     "queue_seconds": _seconds(row["created_at"], row["started_at"])
                     if row["attempts"] == 1 else None,
                     "work_seconds": _seconds(row["started_at"], row["finished_at"])})
    work = [j for j in jobs if j["kind"] in SPECIALISTS]
    elapsed = None
    if work and all(j["end"] for j in work):
        elapsed = _seconds(min(j["created"] for j in work), max(j["end"] for j in work))
    return {"specialist_elapsed_seconds": elapsed, "jobs": jobs}


def _coverage(conn, run_id, stages):
    gaps = []
    if "extract" in stages:
        family = run_family(conn, run_id)
        done = progress.finished(conn, run_id)
        if family:
            gaps = [{"statement": s.value, "entity": entity} for s in family.template_ids
                    for entity in family.entity_scopes if (s.value, entity) not in done]
    # Use the most recent job for each stage. An earlier time limit followed by
    # a successful retry is visible in jobs, but is not a current failure.
    last = {r["kind"]: r["id"] for r in conn.execute(
        "SELECT kind, MAX(id) AS id FROM jobs WHERE run_id = ? GROUP BY kind", (run_id,))}
    limits, unresolved, endings = set(), 0, {}
    for row in conn.execute(
            "SELECT source, kind, job_id, data_json FROM events WHERE run_id = ? "
            "AND source IN ('extraction','notes','reports') AND kind IN ('finished','notice','done') "
            "ORDER BY id", (run_id,)):
        stage = "extract" if row["source"] == "extraction" else row["source"]
        if row["job_id"] != last.get(stage):
            continue
        data = json.loads(row["data_json"] or "{}")
        if row["kind"] == "done":
            endings[stage] = data
        if data.get("status") in ("step_limit", "time_limit"):
            limits.add(stage)
        unresolved += data.get("unresolved", 0)
    return {"missing_statements": gaps, "limits_reached": sorted(limits),
            "open_note_points": endings.get("notes", {}).get("open"),
            "unassessed_report_fields": endings.get("reports", {}).get("not_assessed"),
            "unresolved_points_reported": unresolved}


def _outcome(stages, coverage):
    states = set(stages.values())
    if "asking" in states:
        return "awaiting_answer"
    if states & {"working", "waiting"}:
        return "in_progress"
    if "failed" in states:
        return "failed"
    if "stopped" in states:
        return "stopped"
    if not any(stage in stages for stage in SPECIALISTS):
        return "not_started"
    if any(coverage[k] for k in ("missing_statements", "limits_reached", "open_note_points",
                                 "unassessed_report_fields")):
        return "partial"
    if (("notes" in stages and coverage["open_note_points"] is None)
            or ("reports" in stages and coverage["unassessed_report_fields"] is None)):
        return "unknown"
    return "review_needed" if coverage["unresolved_points_reported"] else "complete"


def summary(conn: sqlite3.Connection, run_id: int) -> dict:
    run = conn.execute("SELECT status, standard, level FROM runs WHERE id = ?", (run_id,)).fetchone()
    if run is None:
        raise LookupError("Run not found.")
    stages = dict(conn.execute("SELECT name, status FROM stages WHERE run_id = ? AND name IN "
                               "('read','extract','notes','reports')", (run_id,)))
    coverage = _coverage(conn, run_id, stages)
    calls = run_cost(conn, run_id)["total"]
    calls["failed_calls"] = conn.execute("SELECT COUNT(error) FROM model_calls WHERE run_id = ?",
                                         (run_id,)).fetchone()[0]
    calls["models"] = [r[0] for r in conn.execute(
        "SELECT DISTINCT model FROM model_calls WHERE run_id = ? ORDER BY model", (run_id,))]
    questions = conn.execute("SELECT asked_at, answered_at FROM scope_questions WHERE run_id = ?",
                             (run_id,)).fetchall()
    human = {}
    for table in ("figure_history", "note_history", "report_field_history"):
        human[table] = dict(conn.execute(
            f"SELECT action, COUNT(*) FROM {table} WHERE run_id = ? AND actor_kind = 'person' GROUP BY action",
            (run_id,)))
    return {"human_history_rows": human, "run_id": run_id, "workflow": run["status"], "standard": run["standard"], "level": run["level"],
            "processing_outcome": _outcome(stages, coverage), "stages": stages, "coverage": coverage,
            "timing": _timing(conn, run_id), "model_usage": calls,
            "questions": len(questions), "answered_wait_seconds": round(sum(
                _seconds(q["asked_at"], q["answered_at"]) for q in questions if q["answered_at"]), 3),
            "checks": dict(conn.execute("SELECT status, COUNT(*) FROM check_results WHERE run_id = ? "
                                        "GROUP BY status", (run_id,)))}
