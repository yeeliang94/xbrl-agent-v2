"""Read a performance baseline without changing the app database or calling models."""
from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from collections import Counter
from pathlib import Path
from statistics import median

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import db
from app.runs.performance import summary
from app.scoring import attached


def latest_fill(conn, run_id):
    """The last saved fill may predate edits to the run. Keep it separate from current scoring."""
    row = conn.execute("SELECT id, created_at, job_status, status, report_json FROM fills "
                       "WHERE run_id = ? ORDER BY id DESC LIMIT 1", (run_id,)).fetchone()
    if row is None:
        return None
    report = json.loads(row["report_json"] or "{}")
    return {"id": row["id"], "created_at": row["created_at"], "job_status": row["job_status"],
            "status": row["status"], "counts": report.get("counts"),
            "unresolved_figure_reasons": Counter(item.get("code", "unknown")
                                                 for item in report.get("unresolved", [])),
            "report_reasons": Counter(item.get("code", "unknown")
                                      for key in ("skipped", "unresolved", "mismatched")
                                      for item in report.get("reports", {}).get(key, []))}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", type=int, action="append", help="Repeat to compare selected runs. Default: all.")
    args = parser.parse_args()
    conn = sqlite3.connect(db.db_path().as_uri() + "?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("BEGIN")
        ids = args.run or [r[0] for r in conn.execute("SELECT id FROM runs ORDER BY id")]
        runs = []
        for run_id in dict.fromkeys(ids):
            try:
                report = summary(conn, run_id)
            except LookupError:
                parser.error(f"Run {run_id} was not found.")
            report["workbook_comparison"] = attached.current_score(conn, run_id)
            report["latest_fill"] = latest_fill(conn, run_id)
            runs.append(report)
    finally:
        conn.close()
    times = [r["timing"]["specialist_elapsed_seconds"] for r in runs
             if r["timing"]["specialist_elapsed_seconds"] is not None]
    print(json.dumps({"outcomes": Counter(r["processing_outcome"] for r in runs),
                      "timed_runs": len(times), "median_specialist_seconds": median(times) if times else None,
                      "runs": runs}, indent=2))


if __name__ == "__main__":
    main()
