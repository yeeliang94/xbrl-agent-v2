"""A changed report setup invalidates agent work, including calls in flight."""
from types import SimpleNamespace

from app import db
from app.jobs import queue
from app.reports import agent, job, store, tools
from app.scope import answer
from tests.test_scope_questions import _ask, _confirmed
from tests.test_extraction_job import signed_in  # noqa: F401
from tests.report_helpers import SECTIONS
from app.reading import store as reading


def test_report_change_restarts_once_and_preserves_people(signed_in):  # noqa: F811
    run_id = _confirmed(signed_in)
    with db.connect(immediate=True) as conn:
        reading.save_map(conn, run_id, {"statements": [], "notes": [], "other_sections": SECTIONS[:1]}, [])
        job.start(conn, run_id)
        conn.execute("UPDATE stages SET status='working' WHERE run_id=? AND name='reports'", (run_id,))
        store.save_field(conn, run_id, "DIRECTORS_REPORT", "DIR-7",
                         store.FieldWrite("filled", "Person", pages=[3]), store.Actor("person", "Reviewer"))
    others = [SimpleNamespace(kind=k, run_id=run_id) for k in ("notes", "extract")]   # as if at work now
    first = queue.claim(others)
    deps, _ = agent.build_deps(run_id, job_id=first.id)
    deps.opened.add(3)
    field = tools.FieldValue(field="DIR-6", status="filled", value="2", pages=[3])
    assert "saved" in tools.save_fields(SimpleNamespace(deps=deps), [field])
    _ask(run_id)
    with db.connect(immediate=True) as conn:
        run = conn.execute("SELECT * FROM runs WHERE id = ?", (run_id,)).fetchone()
        assert answer.answer(conn, run, {"choice": 0}, "Reviewer")["answer"]["setup_changed"]
    assert "setup changed" in tools.save_fields(SimpleNamespace(deps=deps), [field])
    queue.recover_after_restart()
    with db.connect() as conn:
        assert job.stage_status(conn, run_id) == "waiting"
        assert store.get_field(conn, run_id, "DIRECTORS_REPORT", "DIR-7")["value"] == "Person"
        assert store.get_field(conn, run_id, "DIRECTORS_REPORT", "DIR-6")["status"] == "not_assessed"
        assert "DIR-6" in {f.field_id for f in store.not_assessed(conn, run_id)}
        assert len(store.field_history(conn, run_id, "DIRECTORS_REPORT", "DIR-6")) == 2
    assert queue.claim(others).id != first.id
    assert queue.claim(others) is None


def test_unit_change_keeps_reports_but_a_replacement_blocks_old_writes(signed_in):  # noqa: F811
    run_id = _confirmed(signed_in)
    with db.connect(immediate=True) as conn:
        reading.save_map(conn, run_id, {"statements": [], "notes": [], "other_sections": SECTIONS[:1]}, [])
        first = job.start(conn, run_id)
        conn.execute("UPDATE stages SET status='working' WHERE run_id=? AND name='reports'", (run_id,))
    deps, _ = agent.build_deps(run_id, job_id=first)
    deps.opened.add(3)
    field = tools.FieldValue(field="DIR-6", status="filled", value="2", pages=[3])
    _ask(run_id, field="unit", question="Which unit applies?", choices=[
        {"label": "Thousands", "value": "RM'000", "effect": "Changes the unit", "suggested": True},
        {"label": "RM", "value": "RM", "effect": "Carries on"}])
    with db.connect(immediate=True) as conn:
        run = conn.execute("SELECT * FROM runs WHERE id = ?", (run_id,)).fetchone()
        assert answer.answer(conn, run, {"choice": 0}, "Reviewer")["answer"]["setup_changed"]
        assert job.stage_status(conn, run_id) == "working"
    assert "saved" in tools.save_fields(SimpleNamespace(deps=deps), [field])
    with db.connect(immediate=True) as conn:
        assert job.start(conn, run_id) != first
    assert "setup changed" in tools.save_fields(SimpleNamespace(deps=deps), [field])
