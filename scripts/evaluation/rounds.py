"""One round: file the cases through a private copy of the app, then score them.

A round is a folder with the app's own database and files, so it can be
scored again later, with newer settled answers, without calling a model. The
private app starts with the real app's settings and firm guidance, so what is
measured is what people use.
"""
from __future__ import annotations

import json
import os
import re
import sqlite3
import sys
from contextlib import closing, contextmanager
from pathlib import Path
from typing import Iterator

import benchmark
from app import db
from evaluation import cases, figures, notes, pdf_text, reference
from evaluation.cases import CLIENT, Case, Problem

WHOLE = ("complete", "review_needed")     # it did all of its work
ENDED = ("complete", "review_needed", "partial", "unknown")   # it left work to use, if not all of it
FLAGS = "for-review.json"      # each run's For review list, as it was when the run ended
_LABEL = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")


def folder_of(data: Path, label: str, *, new: bool = False) -> Path:
    if not _LABEL.fullmatch(label) or ".." in label:
        raise Problem("A round's label is a plain name: letters, digits, dots, dashes and underscores.")
    folder = cases.inside(data, data / "rounds" / label)
    if not new and not (folder / "results.jsonl").exists():
        raise Problem(f"There is no round called {label}.")
    return folder


@contextmanager
def output_folder(folder: Path) -> Iterator[None]:
    """The app's code reads and writes under this folder while inside."""
    before = os.environ.get("XBRL_OUTPUT_DIR")
    os.environ["XBRL_OUTPUT_DIR"] = str(folder)
    try:
        yield
    finally:
        if before is None:
            del os.environ["XBRL_OUTPUT_DIR"]
        else:
            os.environ["XBRL_OUTPUT_DIR"] = before


def read_only(path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=10)
    conn.row_factory = sqlite3.Row
    return conn


def _like_the_app(app_db: Path) -> dict[str, int]:
    """Copy the real app's settings and firm guidance into the round's new database. {table: rows copied}"""
    db.init_db()
    if not app_db.exists():
        return {}
    copied = {}
    with closing(read_only(app_db)) as real, db.connect(immediate=True) as conn:
        for table, where in (("settings", ""), ("guidance_versions", " WHERE company_id IS NULL")):
            if not real.execute("SELECT 1 FROM sqlite_master WHERE name = ?", (table,)).fetchone():
                continue
            names = [r["name"] for r in conn.execute(f"PRAGMA table_info({table})")]
            names = [n for n in names if n in {r["name"] for r in real.execute(f"PRAGMA table_info({table})")}]
            found = real.execute(f"SELECT {', '.join(names)} FROM {table}{where}").fetchall()
            if not found:
                continue
            conn.execute(f"DELETE FROM {table}{where}")   # a new database starts with the standard firm guidance
            conn.executemany(f"INSERT INTO {table}({', '.join(names)}) VALUES ({', '.join('?' * len(names))})",
                             [tuple(r) for r in found])
            copied[table] = len(found)
    return copied


def gateway_only(chosen: list[Case]):
    """A client's report goes only to the company gateway, checked before anything is uploaded."""
    def check(settings: dict) -> None:
        if settings["route"] != "gateway" and any(c.source == CLIENT for c in chosen):
            raise Problem("These are client filings and the app is not set to the company gateway, so nothing was "
                          "uploaded. Set the gateway in .env. For made-up or public reports, add them with --test.")
    return check


def run(data: Path, label: str, chosen: list[Case], *, models: dict, repeat: int = 1, parallel: int = 1,
        timeout_minutes: float = 45, app_db: Path) -> Path:
    """File the chosen cases. `app_db`: the real app's database. Run again with the same label, it files only what
    never started, so nothing is paid for twice and a filing that failed keeps its zero."""
    out = folder_of(data, label, new=True)
    if not chosen:
        raise Problem("There is no confirmed case to run.")
    already = frozenset((r["doc"], r["attempt"]) for r in results(out) if not r.get("not_started"))
    if already >= {(c.id, a) for c in chosen for a in range(1, repeat + 1)}:
        raise Problem(f"Round {label} already has all of these. Use a new label to file them again.")
    out.mkdir(parents=True, exist_ok=True)
    with output_folder(out):
        if benchmark._unfinished_jobs():
            raise Problem(f"Round {label} has unfinished work, which would start again and cost money. Use a new label.")
        if not db.db_path().exists():
            print("This round starts with the app's own settings and firm guidance." if _like_the_app(app_db) else
                  "The app on this machine has no saved settings or guidance, so this round uses the standard ones.")
        documents = {c.id: ({"pdf": str(cases.folder_of(data, c.id) / cases.PDF)}, c.key()) for c in chosen}
        try:
            benchmark.file_batch(out, documents, models=models, repeat=repeat, parallel=parallel,
                                 timeout_minutes=timeout_minutes, allowed=gateway_only(chosen), already=already)
        finally:   # also after an interruption, for what did finish
            _keep_flags(out)
    return out


def _keep_flags(out: Path) -> None:
    kept = cases.read_json(out / FLAGS, {})
    with closing(read_only(out / "xbrl.db")) as conn:
        for row in results(out):
            if row.get("run_id") and str(row["run_id"]) not in kept:
                kept[str(row["run_id"])] = figures.flags_of(conn, row["run_id"])
    cases.write_json(out / FLAGS, kept)


def results(out: Path) -> list[dict]:
    """One row for each filing, the newest: one that never started may have been filed since."""
    if not (out / "results.jsonl").exists():
        return []
    rows = [json.loads(line) for line in (out / "results.jsonl").read_text(encoding="utf-8").splitlines() if line]
    return list({(r["doc"], r["attempt"]): r for r in rows}.values())


def settled_of(data: Path, case: Case) -> dict:
    return cases.read_json(cases.folder_of(data, case.id) / "settled.json", {"figures": [], "notes": {}})


def score(data: Path, label: str) -> dict:
    """Every filing of the round against its case. Calls no model. A case that changed since the round, or is no
    longer confirmed, is listed and not scored."""
    out = folder_of(data, label)
    filings, not_scored = [], []
    read: dict[str, tuple] = {}
    with output_folder(out):
        db.init_db()   # brings an older round's database up to date, as the app does when it starts
    flags = cases.read_json(out / FLAGS, {})
    with closing(read_only(out / "xbrl.db")) as conn:
        for row in results(out):
            case = cases.load(data, row["doc"])
            if reason := "It never started." if row.get("not_started") else cases.usable(case, data):
                not_scored.append({"case": case.id, "reason": reason})
                continue
            if case.id not in read:
                folder = cases.folder_of(data, case.id)
                ref = reference.read(conn, folder / cases.WORKBOOK)
                read[case.id] = (ref, notes.prepare(ref, case.notes, pdf_text.pages(folder / cases.PDF)))
            ref, printed = read[case.id]
            settled = settled_of(data, case)
            finished = bool(row.get("run_id")) and not row.get("error") and row.get("outcome") in ENDED
            run_id, corrections = row["run_id"] if finished else 0, [c["field"] for c in row.get("setup_corrections") or []]
            questions = [q["field"] for q in row.get("questions") or []]
            before, after = (figures.score(conn, run_id, ref, given, flags.get(str(run_id))) for given in ((), settled["figures"]))
            said = notes.score(conn, run_id or None, ref, case.notes, printed, settled["notes"])
            for one in (after, *after["statements"].values()) if not finished else ():   # it submitted nothing
                one["correct"] = one["safe"] = 0.0
            if not finished:
                said["nothing_added"] = 0.0
            filings.append({
                "case": case.id, "attempt": row["attempt"], "group": case.group, "company": case.company,
                "tags": case.tags(), "run_id": row.get("run_id"), "finished": finished, "outcome": row.get("outcome"),
                "corrections": corrections, "questions": questions,
                # Not one figure, note or setup answer for a person to change, no question for them to answer, and
                # nothing left unread or undone.
                "no_editing": finished and row["outcome"] in WHOLE and not corrections
                and not questions and not after["rows"]
                and not after["not_read"] and said["ready"] == 1.0
                and not said["ready_not_checked"] and not said["not_in_the_list"],
                "cost_usd": row.get("cost_usd"),
                "seconds": row.get("specialist_seconds"), "models": row.get("settings_models"),
                "commit": (row.get("code") or {}).get("commit"), "changed_code": (row.get("code") or {}).get("uncommitted_changes"),
                "before_settling": before["recovered"], "figures": after, "notes": said})
            print(f"{case.id} #{row['attempt']} scored", file=sys.stderr)
    scored = {"label": label, "filings": filings, "not_scored": not_scored}
    with output_folder(data):
        cases.write_json(out / "scores.json", scored)
    return scored
