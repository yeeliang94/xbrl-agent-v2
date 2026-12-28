"""Continuity between setup, extraction and later review."""
from app import db
from app.guidance import framing, store
from app.notes import last_year
from app.review import agent
from tests.test_extraction_job import SETUP, read_run, signed_in  # noqa: F401
from tests.test_notes_review import _comment, _in_review, _send


def test_first_filing_period_reaches_each_stage(signed_in):
    run_id = read_run(signed_in)
    response = signed_in.post(f"/api/runs/{run_id}/setup", json={**SETUP, "first_statements": True})
    assert response.is_success
    for stage in ("extract", "notes", "reports", "round"):
        assert "no comparative column" in framing.prepare(run_id, stage)


def test_resuming_an_older_run_uses_its_recorded_guidance(signed_in):
    run_id = read_run(signed_in)
    assert signed_in.post(f"/api/runs/{run_id}/setup", json=SETUP).is_success
    first = framing.prepare(run_id, "extract")
    with db.connect(immediate=True) as conn:
        conn.execute("DELETE FROM filing_guidance WHERE run_id=?", (run_id,))
        store.save(conn, None, {"based_on": 1, "lines": ["Changed later"]}, "admin")
    assert framing.prepare(run_id, "reports") == first
    snapshot = signed_in.get(f"/api/runs/{run_id}/guidance").json()["snapshot"]
    assert snapshot["origin"] == "resumed" and snapshot["firm"]["version"] == 1


def test_reviewer_sees_the_policy_decision_and_prior_placement(client, monkeypatch):
    run_id, note, *_ = _in_review(client)
    _comment(client, run_id, {"kind": "note", "note_id": note["id"], "note_part": None}, "Check placement.")
    round_id = _send(client, run_id)["id"]
    with db.connect(immediate=True) as conn:
        conn.execute("UPDATE run_setup SET policies='as_last_year' WHERE run_id=?", (run_id,))
        row = conn.execute("SELECT * FROM rounds WHERE id=?", (round_id,)).fetchone()
    monkeypatch.setattr(last_year, "placements", lambda conn, run: "Prior placement by topic")
    _, message = agent.build_deps(row)
    assert last_year.POLICIES["as_last_year"] in message and "Prior placement by topic" in message


def test_company_with_no_remaining_runs_shows_its_old_lines_at_setup_and_keeps_them(signed_in):
    run_id = read_run(signed_in)
    base = f"/api/runs/{run_id}"
    with db.connect(immediate=True) as conn:
        company = conn.execute("INSERT INTO companies(name, created_at) VALUES (?, ?)",
                               (SETUP["company"], db.now())).lastrowid
        store.save(conn, company, {"based_on": 0, "lines": ["Retained choice"]}, "admin")
    preview = signed_in.post(base + "/guidance/preview", json={"company": SETUP["company"]}).json()
    assert preview["unlinked"] and preview["company"]["lines"] == ["Retained choice"]
    draft = {"company_id": company, "firm_version": 1, "company_version": None, "company_lines": [], "filing": []}
    assert signed_in.post(base + "/setup", json={**SETUP, "guidance": draft}).is_success
    assert signed_in.get(base + "/guidance").json()["snapshot"]["company"]["lines"] == ["Retained choice"]


def test_a_stale_company_version_is_refused_and_a_misshapen_draft_says_to_check_it(signed_in):
    run_id = read_run(signed_in)
    base = f"/api/runs/{run_id}"
    firm = signed_in.post(base + "/guidance/preview", json={"company": SETUP["company"]}).json()["firm"]["version"]
    draft = {"company_id": None, "firm_version": firm, "company_version": 0, "company_lines": [], "filing": []}
    stale = signed_in.post(base + "/setup", json={**SETUP, "guidance": {**draft, "company_version": 3}})
    assert stale.status_code == 409 and stale.json()["detail"] == store.STALE
    wrong = signed_in.post(base + "/setup", json={**SETUP, "guidance": {**draft, "firm_version": "1"}})
    assert wrong.status_code != 409 and wrong.json()["detail"] == "Check the guidance before starting."
    assert signed_in.get(base + "/guidance").json()["snapshot"] is None
    assert signed_in.post(base + "/setup", json={**SETUP, "guidance": draft}).is_success
