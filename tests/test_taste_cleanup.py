"""Tests for the 28 Dec 2026 Taste cleanup: hard stop 10 (person-edited figures + dimension scope),
figure edit revision conflicts (including blank cells), stale mTool fill detection (ignoring
confirmations), technical limits on Settings (live DB under on_copy + agent caps), and server-log
exception safety with preserved stack frames."""
from __future__ import annotations

import asyncio
import logging
from types import SimpleNamespace

import pytest
from pydantic_ai import ModelRetry

from app import db
from app.agents import loop, tooling
from app.extraction import agent as extraction_agent
from app.figures import store as figures
from app.figures._hard_stops import Line
from app.filing import receipts
from app.settings import store as settings_store


def _first_writable_concept(conn, run_id: int) -> str:
    from app.catalog import lookup

    family = lookup.run_family(conn, run_id)
    assert family is not None
    for tid in family.template_ids.values():
        for concept in lookup.template_concepts(conn, tid):
            if concept.writable and not concept.is_total and not concept.text:
                return concept.concept_uuid
    raise AssertionError("No writable line concept found")


def _make_run(conn) -> int:
    stamp = db.now()
    conn.execute(
        "INSERT OR IGNORE INTO users(email, name, password_hash, is_admin, created_at) "
        "VALUES ('admin@firm.my', 'Admin', 'h', 1, ?)",
        (stamp,),
    )
    cur = conn.execute(
        "INSERT INTO runs(standard, level, status, owner_email, created_at, updated_at) "
        "VALUES ('MFRS', 'Company', 'in_review', 'admin@firm.my', ?, ?)",
        (stamp, stamp),
    )
    run_id = int(cur.lastrowid)
    conn.execute(
        "INSERT INTO run_setup(run_id, year_end, unit, first_statements) VALUES (?, '2025-12-31', 'RM', 0)",
        (run_id,),
    )
    conn.execute(
        "INSERT INTO run_statements(run_id, statement, variant, included, pages_json) "
        "VALUES (?, 'SOFP', 'CuNonCu', 1, '[1]')",
        (run_id,),
    )
    return run_id


def test_hard_stop_10_blocks_agent_from_overwriting_person_edited_figure_unless_targeted(catalogue_db):
    with db.connect(immediate=True) as conn:
        run_id = _make_run(conn)
        concept = _first_writable_concept(conn, run_id)
        person = figures.Actor("person", "ana@firm.my")
        agent = figures.Actor("agent", "reviewer")
        figures.edit_by_person(
            conn, run_id, person, concept_uuid=concept, period="CY", entity_scope="Company",
            value=450_000.0, page=5, printed_label="Cash at bank",
        )
        # Untargeted agent overwrite is refused by hard stop 10.
        with pytest.raises(figures.Refused, match="A person edited this figure"):
            figures.save_figure(
                conn, run_id,
                figures.FigureWrite(concept, "CY", "Company", 448_500.0, [Line("Cash at bank", 5, 448_500.0)]),
                agent,
            )
        # Another period on a figure-targeted comment is still refused.
        with figures.tagged(1, [10], allow_edited=[(concept, "PY", "Company", None)]):
            with pytest.raises(figures.Refused, match="A person edited this figure"):
                figures.save_figure(
                    conn, run_id,
                    figures.FigureWrite(concept, "CY", "Company", 448_500.0, [Line("Cash at bank", 5, 448_500.0)]),
                    agent,
                )
        # Another dimension_key is still refused.
        with figures.tagged(1, [10], allow_edited=[(concept, "CY", "Company", '{"cls":"Other"}')]):
            with pytest.raises(figures.Refused, match="A person edited this figure"):
                figures.save_figure(
                    conn, run_id,
                    figures.FigureWrite(concept, "CY", "Company", 448_500.0, [Line("Cash at bank", 5, 448_500.0)]),
                    agent,
                )
        # When a comment specifically targets this figure (or its whole line), Reviewer is allowed.
        with figures.tagged(1, [10], allow_edited=[(concept, "CY", "Company", None)]):
            updated = figures.save_figure(
                conn, run_id,
                figures.FigureWrite(concept, "CY", "Company", 448_500.0, [Line("Cash at bank", 5, 448_500.0)]),
                agent,
            )
            assert updated["value"] == 448_500.0


def test_edit_by_person_refuses_stale_revision_including_concurrent_blank_cell_creation(catalogue_db):
    with db.connect(immediate=True) as conn:
        run_id = _make_run(conn)
        concept = _first_writable_concept(conn, run_id)
        person = figures.Actor("person", "ana@firm.my")
        # First person fills a blank cell sending revision=0.
        first = figures.edit_by_person(
            conn, run_id, person, concept_uuid=concept, period="CY", entity_scope="Company",
            value=100.0, page=5, printed_label="Cash", revision=0,
        )
        # Second person who also saw the blank cell (revision=0) gets 409 Conflict instead of overwriting.
        with pytest.raises(figures.Conflict, match="Someone else changed this figure first"):
            figures.edit_by_person(
                conn, run_id, person, concept_uuid=concept, period="CY", entity_scope="Company",
                value=150.0, page=5, printed_label="Cash", revision=0,
            )
        second = figures.edit_by_person(
            conn, run_id, person, concept_uuid=concept, period="CY", entity_scope="Company",
            value=200.0, revision=first["revision"],
        )
        assert second["revision"] == first["revision"] + 1
        with pytest.raises(figures.Conflict, match="Someone else changed this figure first"):
            figures.edit_by_person(
                conn, run_id, person, concept_uuid=concept, period="CY", entity_scope="Company",
                value=300.0, revision=first["revision"],
            )


def test_fill_stale_ignores_confirmations_and_flags_real_edits(catalogue_db):
    with db.connect(immediate=True) as conn:
        run_id = _make_run(conn)
        concept = _first_writable_concept(conn, run_id)
        person = figures.Actor("person", "ana@firm.my")
        saved = figures.save_figure(
            conn, run_id,
            figures.FigureWrite(concept, "CY", "Company", 100.0, [Line("Cash", 2, 100.0)]),
            figures.Actor("agent", "figures"),
        )
        started = db.now()
        conn.execute(
            "INSERT INTO fills(run_id, job_status, template_filename, template_path, template_sha256, "
            "created_by, created_at, started_at, finished_at) "
            "VALUES (?, 'ready', 'tpl.xlsx', 'tpl.xlsx', 'abc', 'ana@firm.my', ?, ?, ?)",
            (run_id, started, started, started),
        )
        row = conn.execute("SELECT * FROM fills WHERE run_id = ?", (run_id,)).fetchone()
        assert receipts.is_stale(conn, run_id, row) is False
        # Pressing "Right" (confirm) changes no value written to mTool and must not mark the workbook stale.
        figures.confirm_figure(conn, run_id, saved["id"], person)
        assert receipts.is_stale(conn, run_id, row) is False
        # Editing a figure after the fill started marks the workbook stale.
        figures.edit_by_person(
            conn, run_id, person, concept_uuid=concept, period="CY", entity_scope="Company",
            value=123.0, page=2, printed_label="Cash",
        )
        assert receipts.is_stale(conn, run_id, row) is True


def test_technical_limits_defaults_caps_and_live_db_under_on_copy(isolated, tmp_path):
    initial = settings_store.read()
    assert initial["limits"] == {
        "document_upload_mb": 100,
        "workbook_upload_mb": 25,
        "max_concurrent_calls": 16,
        "agent_max_steps": 120,
        "agent_max_minutes": 120,
    }
    updated = settings_store.update(
        {"limits": {"document_upload_mb": 200, "agent_max_steps": 45, "agent_max_minutes": 25}},
        "admin@firm.my",
    )
    assert updated["limits"]["document_upload_mb"] == 200
    assert extraction_agent.limits(5) == (45, 25 * 60)

    # A copy taken before an admin lowers max_concurrent_calls must still see the live DB limit.
    copy_path = tmp_path / "copy.db"
    db.copy_to(copy_path)
    settings_store.update({"limits": {"max_concurrent_calls": 4}}, "admin@firm.my")
    with db.on_copy(copy_path):
        assert settings_store.technical_limits()["max_concurrent_calls"] == 4

    with pytest.raises(settings_store.SettingsError, match="Maximum document upload"):
        settings_store.update({"limits": {"document_upload_mb": 201}}, "admin@firm.my")
    with pytest.raises(settings_store.SettingsError, match="Maximum workbook upload"):
        settings_store.update({"limits": {"workbook_upload_mb": 101}}, "admin@firm.my")


def test_tool_error_hook_logs_stack_frames_without_leaking_document_text(caplog):
    errors: list[str] = []
    hook = tooling.hooks("figures", errors)
    secret_doc_text = "CONFIDENTIAL CLIENT REVENUE RM 98,765,432"

    def _boom():
        raise RuntimeError(secret_doc_text)

    try:
        _boom()
    except RuntimeError as exc:
        raised = exc

    with caplog.at_level(logging.WARNING, logger="app.agents.tooling"):
        with pytest.raises(ModelRetry):
            asyncio.run(hook.on_tool_execute_error(
                None,
                call=SimpleNamespace(tool_name="save_figures"),
                tool_def=None,
                args={},
                error=raised,
            ))
    assert any(secret_doc_text in e for e in errors)
    assert caplog.records
    combined = "\n".join(rec.getMessage() for rec in caplog.records)
    assert "_boom" in combined
    assert "RuntimeError" in combined
    assert secret_doc_text not in combined


def test_loop_enforces_configured_agent_step_cap(isolated):
    from pydantic_ai.models.function import FunctionModel
    from pydantic_ai.messages import ModelResponse, ToolCallPart

    settings_store.update({"limits": {"agent_max_steps": 10}}, "admin@firm.my")
    calls = 0

    def always_call(_messages, _info):
        nonlocal calls
        calls += 1
        return ModelResponse(parts=[ToolCallPart("ping", {})])

    def ping() -> str:
        return "ok"

    spec = loop.AgentSpec(name="cap-test", model_id="gpt-6-luna", instructions="Test.", tools=[ping], max_steps=40)
    deps = SimpleNamespace(max_steps=40)
    outcome = asyncio.run(loop.run_agent(spec, "Go.", deps=deps, model=FunctionModel(always_call)))
    assert outcome.status == loop.STEP_LIMIT
    assert outcome.steps == 10
    assert calls == 10
    assert deps.max_steps == 10


def test_uncategorized_comment_does_not_allow_editing_categorized_figure():
    from app.figures import _rows

    with _rows.tagged(1, [7], allow_edited=[("concept-1", "CY", "Company", "")]):
        assert _rows.edited_allowed(("concept-1", "CY", "Company", "")) is True
        assert _rows.edited_allowed(("concept-1", "CY", "Company", '{"cls":"Ordinary"}')) is False


def test_note_confirm_marks_fill_stale_only_when_blocks_change(catalogue_db):
    import json

    with db.connect(immediate=True) as conn:
        run_id = _make_run(conn)
        stamp = "2026-01-01T00:00:00Z"
        cur = conn.execute(
            "INSERT INTO notes(run_id, blocks_json, updated_by, updated_at, created_at) VALUES (?, '[]', 'a', ?, ?)",
            (run_id, stamp, stamp),
        )
        note_id = int(cur.lastrowid)
        conn.execute(
            "INSERT INTO fills(run_id, job_status, template_filename, template_path, template_sha256, "
            "created_by, created_at, started_at, finished_at) "
            "VALUES (?, 'ready', 'tpl.xlsx', 'tpl.xlsx', 'abc', 'ana@firm.my', ?, ?, ?)",
            (run_id, stamp, stamp, stamp),
        )
        fill_row = conn.execute("SELECT * FROM fills WHERE run_id = ?", (run_id,)).fetchone()
        same = json.dumps({"blocks": [{"id": "b1", "unsure": []}]})
        conn.execute(
            "INSERT INTO note_history(note_id, run_id, action, actor_kind, actor_name, before_json, after_json, changed_at) "
            "VALUES (?, ?, 'confirm', 'person', 'ana@firm.my', ?, ?, '2026-01-02T00:00:00Z')",
            (note_id, run_id, same, same),
        )
        assert receipts.is_stale(conn, run_id, fill_row) is False
        before = json.dumps({"blocks": [{"id": "b1", "unsure": ["bold"]}]})
        after = json.dumps({"blocks": [{"id": "b1", "unsure": []}]})
        conn.execute(
            "INSERT INTO note_history(note_id, run_id, action, actor_kind, actor_name, before_json, after_json, changed_at) "
            "VALUES (?, ?, 'confirm', 'person', 'ana@firm.my', ?, ?, '2026-01-03T00:00:00Z')",
            (note_id, run_id, before, after),
        )
        assert receipts.is_stale(conn, run_id, fill_row) is True


def test_split_printed_line_blank_cell_keeps_existing_row_revision():
    from app.figures import views
    from app.reading import printed

    page = {"kind": "statement", "blocks": [{"type": "table", "html": (
        "<table><tr><td>Depreciation of plant and equipment</td><td>2,300</td><td>2,000</td></tr>"
        "<tr><td>Depreciation of right-of-use assets</td><td>1,526</td><td>-</td></tr></table>")}]}
    family = SimpleNamespace(level="company", entity_scopes=["Company"], periods=["CY", "PY"])
    concept = SimpleNamespace(concept_uuid="dep", plain_label="Depreciation", is_total=False,
                              sheet="SOFP", row=1, writable=True, kind="LEAF")
    base = {"certainty": "sure", "reason": "", "person_edited": 0, "origin": "agent", "locked": 0,
            "children_status": None, "stated_value": None, "sign_question": 0}
    cy = {**base, "id": 1, "revision": 3, "value": 3826.0, "lines": [
        {"printed_label": "Depreciation of plant and equipment", "page": 11, "amount": 2300.0, "print_order": 0, "coefficient": 1.0, "section": ""},
        {"printed_label": "Depreciation of right-of-use assets", "page": 11, "amount": 1526.0, "print_order": 1, "coefficient": 1.0, "section": ""},
    ]}
    py = {**base, "id": 2, "revision": 4, "value": 2000.0, "lines": [
        {"printed_label": "Depreciation of plant and equipment", "page": 11, "amount": 2000.0, "print_order": 0, "coefficient": 1.0, "section": ""},
    ]}
    rows = views._report_rows(family, {"dep": concept}, {("dep", "Company", "CY"): cy, ("dep", "Company", "PY"): py},
                              set(), {11: printed.printed_rows(page)})
    rou_row = next(r for r in rows if "right-of-use" in r["label"])
    assert rou_row["cells"]["Company:PY"]["value"] is None
    assert rou_row["cells"]["Company:PY"]["figure_id"] is None
    assert rou_row["cells"]["Company:PY"]["revision"] == 4
