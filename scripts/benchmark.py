"""File test documents through a private copy of the app, then measure and score every filing.

    venv/bin/python scripts/benchmark.py --label haiku-pilot --docs "Doc 2" --model claude-haiku-5-5
    venv/bin/python scripts/benchmark.py --label luna-base --docs "Doc 1,Doc 2,Doc 3" --repeat 3
    venv/bin/python scripts/benchmark.py --label luna-base --report        print the saved results again

The app runs as its own server with its own database under output/benchmarks/<label>/,
so benchmark runs never mix with real ones. It goes through the same web routes a person
uses: upload, confirm setup, answer questions. Setup and answers follow docs/answer-keys.md
(see scripts/_benchmark.py). This spends real money on model calls.

Documents come from test-data/benchmark.json (not committed: it points at client files).
Each filing appends one line to results.jsonl the moment it ends, so a stopped batch keeps
what it paid for. summary.json groups filings by document and by model setting.
Pages read in an earlier filing of the same benchmark are reused, as the app does for any
re-upload: later repeats skip reading, and their reading time is left out of the summary.
Repeats run one after another unless --parallel says otherwise, because filings running
side by side slow each other down and blur the timings. A filing that runs past the time
limit is stopped, and the batch ends there, since its leftover work would slow the next.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import socket
import sqlite3
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))
BENCHMARKS = ROOT / "output" / "benchmarks"
FINISHED = {"complete", "review_needed", "partial", "failed", "stopped", "unknown"}
POLL_SECONDS = 5
_write_lock = threading.Lock()
_abandon = threading.Event()


def _args(argv=None):
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--label", required=True, help="names the benchmark folder; reuse it to add filings")
    p.add_argument("--docs", default="Doc 1,Doc 2,Doc 3", help="comma-separated names from the manifest")
    p.add_argument("--repeat", type=int, default=1, help="filings per document")
    p.add_argument("--parallel", type=int, default=1, help="filings in flight at once")
    p.add_argument("--model", help="one model for reading, extraction and review")
    for role in ("reading", "extraction", "review"):
        p.add_argument(f"--{role}", help=f"the {role} model, overriding --model")
    p.add_argument("--manifest", default="test-data/benchmark.json")
    p.add_argument("--timeout-minutes", type=float, default=45, help="stop one filing after this")
    p.add_argument("--report", action="store_true", help="print the saved results; file nothing")
    args = p.parse_args(argv)
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}", args.label) or ".." in args.label:
        p.error("--label is a plain folder name: letters, digits, dots, dashes and underscores.")
    return args


def _log(text: str) -> None:
    print(f"{datetime.now():%H:%M:%S} {text}", flush=True)


def _code_version() -> dict:
    def git(*cmd):
        return subprocess.run(["git", *cmd], cwd=ROOT, capture_output=True, text=True).stdout.strip()
    return {"commit": git("rev-parse", "--short", "HEAD"), "branch": git("rev-parse", "--abbrev-ref", "HEAD"),
            "uncommitted_changes": bool(git("status", "--porcelain", "--untracked-files=no"))}


def _read_only():
    from app import db
    conn = sqlite3.connect(db.db_path().as_uri() + "?mode=ro", uri=True, timeout=10)
    conn.row_factory = sqlite3.Row
    return conn


def _unfinished_jobs() -> int:
    from app import db
    if not db.db_path().exists():
        return 0
    conn = _read_only()
    try:
        return conn.execute("SELECT COUNT(*) FROM jobs WHERE status IN ('queued','working','retry')").fetchone()[0]
    finally:
        conn.close()


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _start_server(out: Path):
    import httpx
    port = _free_port()
    env = {**os.environ, "AUTH_MODE": "dev", "XBRL_OUTPUT_DIR": str(out), "PORT": str(port), "HOST": "127.0.0.1"}
    console = open(out / "server-console.log", "ab")
    proc = subprocess.Popen([sys.executable, "-m", "app.main"], cwd=ROOT, env=env,
                            stdout=console, stderr=subprocess.STDOUT)
    console.close()   # the server has its own copy; a file held open cannot be moved on Windows
    base = f"http://127.0.0.1:{port}"
    for _ in range(120):
        if proc.poll() is not None:
            raise SystemExit(f"The server stopped while starting. See {out / 'server-console.log'}.")
        try:
            if httpx.get(f"{base}/api/health", timeout=2, trust_env=False).status_code == 200:
                return proc, base
        except httpx.HTTPError:
            pass
        time.sleep(1)
    proc.kill()
    raise SystemExit("The server did not answer within two minutes.")


def _stop_server(proc) -> None:
    proc.terminate()
    try:
        proc.wait(timeout=60)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait()


def _save(out: Path, record: dict, key: dict) -> None:
    """Score one finished filing and append it to results.jsonl at once."""
    import _benchmark
    record["finished_at"] = datetime.now(timezone.utc).isoformat()
    if record.get("run_id"):
        conn = _read_only()
        try:
            record.update(_benchmark.filing_row(conn, record["run_id"], key))
        finally:
            conn.close()
    with _write_lock, (out / "results.jsonl").open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(record) + "\n")


def _file_one(client, out: Path, base_record: dict, entry: dict, key: dict, deadline_s: float) -> dict:
    record = {**base_record, "started_at": datetime.now(timezone.utc).isoformat(),
              "setup_corrections": [], "questions": []}
    if _abandon.is_set():
        record["error"], record["not_started"] = "Not started: an earlier filing ran past the time limit.", True
        _save(out, record, key)
        return record
    try:
        _drive(client, record, entry, key, deadline_s)
    except Exception as exc:  # noqa: BLE001 - one broken filing must not lose the others' results
        record["error"] = f"{type(exc).__name__}: {exc}"
        _log(f"{record['doc']} #{record['attempt']}: stopped with an error: {type(exc).__name__}")   # its text may quote the document
    _save(out, record, key)
    return record


def _stop_run(client, run_id: int) -> None:
    for route in (f"/api/runs/{run_id}/read/stop", f"/api/runs/{run_id}/extract/stop"):
        client.post(route)   # 409 when that stage has nothing running: fine
    # Notes and reports have no stop route; they end when the server stops after the batch.


def _drive(client, record: dict, entry: dict, key: dict, deadline_s: float) -> None:
    import _benchmark
    from app.runs.performance import summary
    doc, attempt = record["doc"], record["attempt"]
    pdf = Path(entry["pdf"]) if Path(entry["pdf"]).is_absolute() else ROOT / entry["pdf"]
    with pdf.open("rb") as fh:
        r = client.post("/api/runs", files={"file": (pdf.name, fh, "application/pdf")})
    r.raise_for_status()
    run_id = record["run_id"] = r.json()["run"]["id"]
    _log(f"{doc} #{attempt}: run {run_id} uploaded")
    start, confirmed = time.monotonic(), False
    while time.monotonic() - start < deadline_s:
        time.sleep(POLL_SECONDS)
        conn = _read_only()
        try:
            status = conn.execute("SELECT status FROM runs WHERE id = ?", (run_id,)).fetchone()["status"]
            read = conn.execute("SELECT status FROM stages WHERE run_id = ? AND name = 'read'", (run_id,)).fetchone()
            outcome = summary(conn, run_id)["processing_outcome"] if confirmed else None
        finally:
            conn.close()
        if read and read["status"] == "failed":
            record["error"] = "Reading failed."
            return
        if not confirmed and status == "setup":
            suggested = client.get(f"/api/runs/{run_id}/setup").json()["setup"]
            doc_map = client.get(f"/api/runs/{run_id}/map").json()["map"]
            body, record["setup_corrections"] = _benchmark.confirmed_setup(suggested, doc_map, key)
            client.post(f"/api/runs/{run_id}/setup", json=body).raise_for_status()
            confirmed = True
            _log(f"{doc} #{attempt}: setup confirmed ({len(record['setup_corrections'])} correction(s))")
        elif outcome == "awaiting_answer":
            question = client.get(f"/api/runs/{run_id}/question").json()["question"]
            if question:
                answer = _benchmark.pick_answer(question, key)
                client.post(f"/api/runs/{run_id}/question/answer",
                            json={"choice": answer["choice"], "question_id": question["id"]}).raise_for_status()
                record["questions"].append(answer)
                _log(f"{doc} #{attempt}: answered a {answer['field']} question with {answer['value']}")
        elif outcome in FINISHED:
            _log(f"{doc} #{attempt}: finished, {outcome}")
            return
    _stop_run(client, run_id)
    _abandon.set()
    record["error"] = f"Stopped after {deadline_s / 60:.0f} minutes; the rest of the batch was not started."
    _log(f"{doc} #{attempt}: timed out and stopped")


def report(out: Path) -> dict:
    """Per document and model setting. Consistency compares only that group's clean filings."""
    import _benchmark
    from app.scoring import attached
    path = out / "results.jsonl"
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line] \
        if path.exists() else []
    groups: dict[tuple, list] = {}
    for r in rows:
        models = r.get("settings_models") or {}
        groups.setdefault((r["doc"], json.dumps(models, sort_keys=True)), []).append(r)
    result = {"label": out.name, "groups": []}
    if not rows:
        return result
    conn = _read_only()
    try:
        for (doc, models), mine in groups.items():
            clean = [r for r in mine if r.get("outcome") in _benchmark.CLEAN and not r.get("error")]
            maps = [attached.run_values(conn, r["run_id"]) for r in clean]
            result["groups"].append({"doc": doc, "settings_models": json.loads(models),
                                     "commits": sorted({(r.get("code") or {}).get("commit") or "?" for r in mine}),
                                     **_benchmark.document_summary(mine),
                                     "consistency": _benchmark.consistency(maps)})
    finally:
        conn.close()
    (out / "summary.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    return result


def file_batch(out: Path, documents: dict[str, tuple[dict, dict]], *, models: dict, repeat: int = 1, parallel: int = 1,
               timeout_minutes: float = 45, allowed=None, already: frozenset[tuple[str, int]] = frozenset()) -> None:
    """File every document ({name: (its manifest entry, its key)}) through a private server on `out`, which
    XBRL_OUTPUT_DIR already names. `allowed(settings)` may raise before anything is uploaded. `already`: the
    (document, attempt) pairs not to file again."""
    import httpx
    _abandon.clear()
    proc, base = _start_server(out)
    try:
        # The server is on this machine. Without this, a company's proxy setting would carry each report over the network.
        with httpx.Client(base_url=base, timeout=120, trust_env=False) as client:
            if any(models.values()):
                current = client.get("/api/settings").json()["models"]
                client.put("/api/settings", json={"models": {r: m or current[r] for r, m in models.items()}}
                           ).raise_for_status()
            settings = client.get("/api/settings").json()
            if allowed:
                allowed(settings)
            _log(f"Models: {settings['models']}. Route: {settings['route']}. Folder: {out}")
            shared = {"settings_models": settings["models"], "route": settings["route"],
                      "parallel": parallel, "code": _code_version()}
            jobs = [{**shared, "doc": d, "attempt": a} for a in range(1, repeat + 1) for d in documents
                    if (d, a) not in already]
            with ThreadPoolExecutor(max_workers=max(1, parallel)) as pool:
                list(pool.map(lambda job: _file_one(client, out, job, *documents[job["doc"]], timeout_minutes * 60),
                              jobs))
    finally:
        _stop_server(proc)


def main(argv=None) -> int:
    args = _args(argv)
    out = BENCHMARKS / args.label
    os.environ["XBRL_OUTPUT_DIR"] = str(out)   # before the app reads where its database is
    if args.report:
        print(json.dumps(report(out), indent=2) if out.exists() else f"There is no benchmark called {args.label}.")
        return 0
    manifest = json.loads((ROOT / args.manifest).read_text(encoding="utf-8"))
    names = [d.strip() for d in args.docs.split(",") if d.strip()]
    unknown = [d for d in names if d not in manifest]
    if unknown:
        raise SystemExit(f"Not in {args.manifest}: {', '.join(unknown)}.")
    out.mkdir(parents=True, exist_ok=True)
    if _unfinished_jobs():
        raise SystemExit(f"Benchmark {args.label} has unfinished work from an earlier batch, which the server would "
                         "pick up again and pay for. Start a new --label.")
    documents = {d: (manifest[d], json.loads((ROOT / manifest[d]["key"]).read_text(encoding="utf-8"))) for d in names}
    models = {role: getattr(args, role) or args.model for role in ("reading", "extraction", "review")}
    file_batch(out, documents, models=models, repeat=args.repeat, parallel=args.parallel,
               timeout_minutes=args.timeout_minutes)
    print(json.dumps(report(out), indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
