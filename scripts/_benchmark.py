"""The parts of a benchmark that decide and measure, kept apart from driving the server.

A benchmark files test documents the way a careful person would: it confirms
the Reader's suggested setup, corrects only the facts the answer key states
(standard, level, unit, year end, and each statement's layout when the key is
a filled workbook), and answers an agent's scope question with
the choice the key supports. Every correction and answer is recorded, because
each one is a moment a real person would have had to step in.

`scripts/benchmark.py` drives the server and calls these. Nothing here calls
a model or writes to the database. It lives in scripts/, not app/, because
only the benchmark uses it and app/ ships to Azure.
"""
from __future__ import annotations

import sqlite3
from collections import Counter
from statistics import median
from typing import Any, Optional

import score_answer_key
from app.catalog.statements import NOT_PREPARED
from app.runs.performance import summary
from app.scope.fields import NOT_PRINTED
from app.scoring import answer_key

UNITS = ("RM", "RM'000", "RM'000,000")                     # the setup screen's units
DISPLAY_ORDER = ("SOFP", "SOPL", "SOCI", "SOCIE", "SOCF")   # the setup screen's order
CLEAN = ("complete", "review_needed")                       # finished with nothing left undone
P95_FROM = 100   # the spec: at least 100 filings before reading the slowest 5%


def key_unit(text: Optional[str]) -> Optional[str]:
    """The setup's unit for an answer key's unit wording, or None when the key is silent or unclear."""
    if not text:
        return None
    lowered = text.lower().replace("’", "'")
    if "million" in lowered or "'000,000" in lowered:
        return "RM'000,000"
    if "thousand" in lowered or "'000" in lowered:
        return "RM'000"
    return "RM" if lowered.strip() == "rm" else None


def key_facts(key: dict) -> dict[str, str]:
    """The setup facts an answer key states plainly. A field the key leaves vague is left out."""
    facts = {"standard": key.get("standard"), "level": key.get("level"),
             "unit": key_unit(key.get("unit")), "year_end": key.get("year_end")}
    allowed = {"standard": ("MFRS", "MPERS"), "level": ("Company", "Group")}
    return {k: v for k, v in facts.items() if v and (k not in allowed or v in allowed[k])}


def _statement(found: dict, standard: str) -> dict:
    # As the setup screen does: keep the Reader's layout when it is valid for the standard.
    values = [c["value"] for c in (found.get("layouts") or {}).get(standard) or []]
    layout = found.get("layout") if found.get("layout") in values else (values[0] if values else found.get("layout"))
    return {"statement": found["statement"], "layout": layout,
            "included": bool(found.get("found")) and layout != NOT_PREPARED, "pages": list(found.get("pages") or [])}


def _key_layout(statement: dict, layouts: dict[str, str]) -> tuple[dict, Optional[dict]]:
    """The statement as the key files it, and the correction made. A statement the Reader did not find has no
    pages to extract from, so it stays out and is scored as missed."""
    code, layout = statement["statement"], layouts.get(statement["statement"])
    if layout is None:
        if not statement["included"]:
            return statement, None
        return {**statement, "included": False}, {"field": code, "reader": statement["layout"], "key": NOT_PREPARED}
    if not statement["included"] and not statement["pages"]:
        return statement, {"field": code, "reader": "not found", "key": layout}
    if statement["included"] and statement["layout"] == layout:
        return statement, None
    return {**statement, "layout": layout, "included": True}, {"field": code, "reader": statement["layout"], "key": layout}


def confirmed_setup(suggested: dict, doc_map: dict, key: dict) -> tuple[dict, list[dict]]:
    """The setup to confirm, and the corrections made to the Reader's suggestion."""
    reader = {name: (suggested.get(name) or {}).get("value") for name in ("standard", "level", "unit", "year_end")}
    chosen = {"standard": reader["standard"] if reader["standard"] == "MPERS" else "MFRS",
              "level": "Group" if reader["level"] == "Group" else "Company",
              "unit": reader["unit"] if reader["unit"] in UNITS else "RM",
              "year_end": reader["year_end"] or ""}
    corrections = []
    for name, value in key_facts(key).items():
        if chosen[name] != value:
            corrections.append({"field": name, "reader": reader[name], "key": value})
            chosen[name] = value
    by_code = {s["statement"]: s for s in suggested.get("statements") or []}
    first = (suggested.get("first_statements") or {}).get("value") == "yes"
    if "first_statements" in key and key["first_statements"] != first:
        corrections.append({"field": "first_statements", "reader": first, "key": key["first_statements"]})
        first = key["first_statements"]
    statements = [_statement(by_code[c], chosen["standard"]) for c in DISPLAY_ORDER if c in by_code]
    if key.get("layouts"):
        settled = [_key_layout(s, key["layouts"]) for s in statements]
        statements = [s for s, _ in settled]
        corrections += [c for _, c in settled if c]
    company = ((suggested.get("company") or {}).get("value") or "").strip()
    if not company:   # a person would have had to type it
        corrections.append({"field": "company", "reader": None, "key": "not read"})
    body = {"company": company or "Company name not read",
            "year_end": chosen["year_end"], "standard": chosen["standard"], "level": chosen["level"],
            "unit": chosen["unit"],
            "statements": statements, "notes_included": True, "first_statements": first,
            "policies": key.get("policies", "whole"),
            "notes": [{k: n[k] for k in ("number", "title", "first_page", "last_page")}
                      for n in doc_map.get("notes") or []]}
    return body, corrections


def pick_answer(question: dict, key: dict) -> dict:
    """The choice to take for a scope question: the key's value when it names one, else the
    confirmed setup's. The second case keeps the run going without guessing."""
    choices = question.get("choices") or []
    truth = key_facts(key).get(question.get("field"))
    if question.get("field") == "layout" and key.get("layouts"):
        truth = key["layouts"].get(question.get("statement"), NOT_PRINTED)
    index = next((i for i, c in enumerate(choices) if truth is not None and c.get("value") == truth), None)
    basis = "key"
    if index is None:
        index = next((i for i, c in enumerate(choices) if c.get("value") == question.get("setup_value")), 0)
        basis = "kept_setup"
    return {"choice": index, "field": question.get("field"), "statement": question.get("statement"),
            "value": choices[index].get("value") if choices else None, "basis": basis,
            "agent_suggested": bool(choices and choices[index].get("suggested"))}


def key_scores(conn: sqlite3.Connection, run_id: int, key: dict) -> dict[str, Any]:
    """The run's figures against the answer key, for each statement the key has lines for.
    A statement the run cannot be scored on (left out, or another layout) says why."""
    scores: dict[str, Any] = {}
    for statement in DISPLAY_ORDER:
        if not ((key.get("statements") or {}).get(statement) or {}).get("lines"):
            continue
        try:
            result = score_answer_key.score_v2(conn, run_id, key, statement)
        except answer_key.KeyDoesNotFit as exc:
            scores[statement] = {"not_scored": str(exc)}
            continue
        score = next((s["score"] for s in result["statements"] if s["statement"] == statement), None)
        scores[statement] = {"not_scored": "The run has no figures field for this statement."} if score is None else {
            "completeness": score["completeness"], "accuracy": score["accuracy"],
            "complete_and_accurate": score["complete_and_accurate"], "counts": score["counts"]}
    return scores


def filing_row(conn: sqlite3.Connection, run_id: int, key: dict) -> dict:
    """One benchmark row: what the run cost, how long it took, how it ended and how it scored."""
    perf = summary(conn, run_id)
    jobs = perf["timing"]["jobs"]
    read_jobs = [j for j in jobs if j["kind"] == "read"]
    usage = perf["model_usage"]
    tokens = conn.execute("SELECT SUM(input_tokens), SUM(cached_tokens), SUM(output_tokens) "
                          "FROM model_calls WHERE run_id = ?", (run_id,)).fetchone()
    reused = conn.execute("SELECT COUNT(*) FROM events WHERE run_id = ? AND kind = 'page' "
                          "AND json_extract(data_json, '$.reused_from') IS NOT NULL", (run_id,)).fetchone()[0]
    return {"run_id": run_id, "outcome": perf["processing_outcome"], "workflow": perf["workflow"],
            "pages_reused": reused,
            "stages": perf["stages"],
            "read_seconds": read_jobs[-1]["work_seconds"] if read_jobs else None,
            "specialist_seconds": perf["timing"]["specialist_elapsed_seconds"],
            "answer_wait_seconds": perf["answered_wait_seconds"],
            "jobs": [{k: j[k] for k in ("kind", "status", "attempts", "queue_seconds", "work_seconds")} for j in jobs],
            "model_calls": usage.get("calls"), "failed_calls": usage.get("failed_calls"),
            "tokens": {"input": tokens[0], "cached_input": tokens[1], "output": tokens[2]},
            "cost_usd": usage.get("cost_usd"), "models": usage.get("models"),
            "coverage": perf["coverage"], "checks": perf["checks"], "scores": key_scores(conn, run_id, key)}


def consistency(value_maps: list[dict]) -> Optional[float]:
    """Of every figure cell any repeat saved, the share where all repeats hold the same value.
    None with fewer than two repeats: one run cannot disagree with itself."""
    if len(value_maps) < 2:
        return None
    cells = set().union(*value_maps)
    if not cells:
        return None
    same = sum(1 for cell in cells
               if len({round(v.value, 2) if (v := m.get(cell)) and v.value is not None else None
                       for m in value_maps}) == 1)
    return round(same / len(cells), 4)


def document_summary(rows: list[dict]) -> dict:
    """One document's repeats under one model setting. Time, cost and accuracy are over clean
    filings only, so a fast failure never flatters them; every outcome is counted beside them.
    A statement a clean filing could not be scored on counts as zero, not as missing."""
    clean = [r for r in rows if r.get("outcome") in CLEAN and not r.get("error")]
    times = sorted(r["specialist_seconds"] for r in clean if r.get("specialist_seconds") is not None)
    # Reading time means something only when every page was read: a reused page takes no time.
    reads = [r["read_seconds"] for r in clean if r.get("read_seconds") is not None and not r.get("pages_reused")]
    costs = [r["cost_usd"] for r in clean if r.get("cost_usd") is not None]
    accuracy: dict[str, list[float]] = {}
    unscored: Counter = Counter()
    for r in clean:
        for statement, s in (r.get("scores") or {}).items():
            if "not_scored" in s:
                unscored[statement] += 1
            accuracy.setdefault(statement, []).append(s.get("complete_and_accurate") or 0.0)
    result = {"filings": len(rows), "clean_filings": len(clean),
              "outcomes": dict(Counter(r.get("outcome") or "error" for r in rows)),
              "median_read_seconds": median(reads) if reads else None,
              "filings_reusing_readings": sum(1 for r in clean if r.get("pages_reused")),
              "median_specialist_seconds": median(times) if times else None,
              "max_specialist_seconds": times[-1] if times else None,
              "median_cost_usd": round(median(costs), 4) if costs else None,
              "median_complete_and_accurate": {s: round(median(v), 4) for s, v in accuracy.items()},
              "unscored_statements": dict(unscored),
              "questions": sum(len(r.get("questions") or []) for r in rows),
              "setup_corrections": sum(len(r.get("setup_corrections") or []) for r in rows)}
    if len(times) >= P95_FROM:
        result["p95_specialist_seconds"] = times[round(0.95 * (len(times) - 1))]
    return result
