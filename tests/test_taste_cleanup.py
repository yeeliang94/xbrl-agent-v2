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
        settings_store.update({"limits": {"document_upload_mb": 9999}}, "admin@firm.my")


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
    outcome = asyncio.run(loop.run_agent(spec, "Go.", model=FunctionModel(always_call)))
    assert outcome.status == loop.STEP_LIMIT
    assert outcome.steps == 10
    assert calls == 10
