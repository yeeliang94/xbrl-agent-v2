"""A scope answer can arrive after Notes finishes, or while its tools are writing."""
from types import SimpleNamespace

import pytest

from app import db
from app.catalog import lookup
from app.jobs import queue, worker
from app.models import factory
from app.notes import agent, coverage, figure_tools, job, look_tools, tools
from tests.notes_agent_helpers import FINAL, confirmed_notes_run, field_ids, others, script
from tests.test_extraction_job import SETUP, read_run, signed_in  # noqa: F401
from tests.test_scope_questions import _ask


@pytest.mark.parametrize("restart", [False, True])
async def test_unit_change_refills_completed_numeric_notes_once_and_disallows_old_writes(
        signed_in, monkeypatch, restart):  # noqa: F811
    run_id = read_run(signed_in)
    assert signed_in.post(f"/api/runs/{run_id}/setup", json={**SETUP, "notes_included": True}).status_code == 200
    old_extract = queue.claim(others(run_id, "notes"))
    old, _ = agent.build_deps(run_id, "numeric")
    with db.connect() as conn:
        line = next(f for f in old.outline.fields.values() if f.statement == "ISSUED_CAPITAL" and f.kind == "line"
                    and not lookup.concept(conn, f.concept_uuid).text)
    target = {"field": line.id, "category": "OrdinarySharesMember"}
    entry = {**target, "lines": [{"label": "Shares", "page": 3, "cy": 1000, "py": 2000}]}
    old_entry = figure_tools.NoteFigure(**entry)
    gaps = [{"note": n, "pages": [3], "reason": "Test."} for n in ("1", "2")]
    steps = {"placing": [("report_gap", {"gaps": gaps})], "numeric": [
        ("save_figures", {"figures": [entry]}), (FINAL, {"summary": "Saved shares."})]}
    seen = {}
    model = script(steps, seen)
    monkeypatch.setattr(factory, "build_model", lambda model_id: model)
    monkeypatch.setenv("OPENAI_API_KEY", "test-key-not-used")

    def values():
        with db.connect() as conn:
            return dict(conn.execute("SELECT period, value FROM figures WHERE run_id = ? AND concept_uuid = ?",
                                     (run_id, line.concept_uuid)))

    assert await worker.run_once(running=others(run_id, "extract"))
    assert values() == {"CY": 1000, "PY": 2000}
    _ask(run_id, field="unit", question="Which unit applies?", choices=[
        {"label": "RM", "value": "RM", "effect": "Keep RM."},
        {"label": "Thousands", "value": "RM'000", "effect": "Use thousands.", "suggested": True}])
    response = signed_in.post(f"/api/runs/{run_id}/question/answer", json={"choice": 1})
    assert response.json()["question"]["answer"]["cleared"] == 2
    if restart:
        queue.recover_after_restart()
        assert queue.get(old_extract.id).status == "done"
    else:
        queue.complete(old_extract.id)
    ctx = SimpleNamespace(deps=old)
    assert "setup changed" in figure_tools.save_figures(ctx, [old_entry])
    assert values() == {"CY": None, "PY": None}
    seen.clear()
    entry["lines"] = [{"label": "Shares", "page": 3, "cy": 1, "py": 2}]
    assert await worker.run_once(running=others(run_id, "extract"))
    assert set(seen) == {"numeric"}
    assert not await worker.run_once(running=others(run_id, "extract"))
    assert "setup changed" in figure_tools.clear_figures(ctx, [figure_tools.NoteFigureClear(**target)])
    assert values() == {"CY": 1, "PY": 2}
    with db.connect() as conn:
        assert job.stage_status(conn, run_id) == "done"


def test_nothing_a_notes_session_writes_lands_after_the_setup_changed():
    run_id = confirmed_notes_run()
    ids = field_ids(run_id)
    deps, _ = agent.build_deps(run_id, "placing")
    ctx = SimpleNamespace(deps=deps)
    placement = [tools.Placement(number=n, field=ids["catch-all"], blocks=[b], reason="Test.")
                 for n, b in (("4", "p23b0-p23b2"), ("6", "p24b1-p24b3"))]
    tools.place_note(ctx, placement[:1])

    def saved():
        with db.connect() as conn:
            return [[tuple(r) for r in conn.execute(f"SELECT * FROM {t} WHERE run_id = ?", (run_id,))]
                    for t in ("notes", "note_reports")]
    before = saved()
    assert len(before[0]) == 1
    note_id = before[0][0][0]
    deps.looked.add(note_id)
    with db.connect() as conn:
        conn.execute("UPDATE run_setup SET version = version + 1 WHERE run_id = ?", (run_id,))
    for said in (tools.place_note(ctx, placement[1:]),
                 look_tools.set_look(ctx, [look_tools.LookChange(note_id=note_id, block="p23b0", bold=True)]),
                 look_tools.flag_formatting(ctx, [look_tools.Flag(note_id=note_id, reason="It differs.")]),
                 coverage.report_gap(ctx, [coverage.Gap(note="4", pages=[23], reason="Missing.")])):
        assert "setup changed" in said
    assert saved() == before
