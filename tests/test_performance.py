"""The benchmark counts work, not just the status that opens the review screen."""
import json

import pytest

from app import db
from app.extraction import progress
from app.runs.performance import summary
from app.scoring import attached
from tests.conftest import make_run


def test_parallel_work_wait_and_incomplete_group_are_reported_separately():
    run_id = make_run(level="Group")
    with db.connect(immediate=True) as conn:
        conn.execute("UPDATE runs SET status='in_review' WHERE id=?", (run_id,))
        for kind, start, end in (("extract", 0, 40), ("reports", 15, 55)):
            conn.execute("INSERT INTO stages(run_id,name,status) VALUES (?,?,'done')", (run_id, kind))
            job = conn.execute("INSERT INTO jobs(run_id,kind,status,attempts,created_at,run_after,started_at,"
                               "finished_at) VALUES (?,?,'done',1,?,?,?,?)",
                               (run_id, kind, *[f"2026-12-17T01:00:{n:02d}Z" for n in (0, 0, start, end)]))
        conn.execute("INSERT INTO events(run_id,job_id,source,kind,message,created_at,data_json) "
                     "VALUES (?,?,'reports','done','Done',?,?)",
                     (run_id, job.lastrowid, db.now(), json.dumps({"not_assessed": 0, "status": "completed"})))
        progress.mark(conn, run_id, None, ("SOFP",), "Group", "Done", {})
        report = summary(conn, run_id)
        assert report["workflow"] == "in_review" and report["processing_outcome"] == "partial"
        assert report["coverage"]["missing_statements"] == [{"statement": "SOFP", "entity": "Company"}]
        assert report["timing"]["specialist_elapsed_seconds"] == 55
        assert report["timing"]["jobs"][1]["queue_seconds"] == 15
        assert attached.current_score(conn, run_id) == {"status": "no_reference"}
        progress.mark(conn, run_id, None, ("SOFP",), "Company", "Done", {})
        assert summary(conn, run_id)["processing_outcome"] == "complete"


@pytest.mark.parametrize("stage,details,expected", [
    ("failed", {}, "failed"), ("stopped", {}, "stopped"), ("asking", {}, "awaiting_answer"),
    ("working", {}, "in_progress"), ("done", {}, "unknown"),
    ("done", {"status": "time_limit", "not_assessed": 0}, "partial"),
    ("done", {"status": "step_limit", "not_assessed": 0}, "partial"),
    ("done", {"status": "completed", "not_assessed": 1}, "partial"),
    ("done", {"status": "completed", "not_assessed": 0, "unresolved": 2}, "review_needed"),
])
def test_reports_outcome_is_independent_of_access_to_review(stage, details, expected):
    run_id = make_run()
    with db.connect() as conn:
        conn.execute("INSERT INTO stages(run_id,name,status) VALUES (?,'reports',?)", (run_id, stage))
        if details:
            conn.execute("INSERT INTO events(run_id,source,kind,message,created_at,data_json) "
                         "VALUES (?,'reports','done','Reports ended',?,?)", (run_id, db.now(), json.dumps(details)))
        assert summary(conn, run_id)["processing_outcome"] == expected


def test_server_response_time_is_measured_without_request_content(client):
    response = client.get("/api/health")
    assert response.status_code == 200
    assert float(response.headers["server-timing"].split("app;dur=")[1]) >= 0


def test_baseline_separates_the_last_fill_from_current_scoring(capsys, monkeypatch):
    from scripts import performance

    run_id = make_run()
    with db.connect() as conn:
        report = {"counts": {"unresolved": 1}, "unresolved": [{"code": "no_sheet"}],
                  "reports": {"skipped": [{"code": "in_mtool"}]}}
        conn.execute("INSERT INTO fills(run_id,created_by,created_at,job_status,status,template_filename,"
                     "template_path,template_sha256,report_json) VALUES (?,?,?,'ready','needs review',?,?,?,?)",
                     (run_id, "test", db.now(), "test.xlsx", "test.xlsx", "hash", json.dumps(report)))
    monkeypatch.setattr("sys.argv", ["performance", "--run", str(run_id)])
    performance.main()
    run, = json.loads(capsys.readouterr().out)["runs"]
    assert run["workbook_comparison"] == {"status": "no_reference"}
    assert run["latest_fill"]["unresolved_figure_reasons"] == {"no_sheet": 1}
    assert run["latest_fill"]["report_reasons"] == {"in_mtool": 1}
