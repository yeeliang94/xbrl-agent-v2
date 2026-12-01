"""The notes agent is told how last year's workbook placed the notes, and the person's choice for the
accounting policies note (owner, 1 December 2026)."""
from __future__ import annotations

from app import db
from app.notes import agent, last_year
from tests.notes_agent_helpers import confirmed_notes_run
from tests.test_scoring_workbook_notes import _fields, _template_workbook


def _message(run_id: int) -> str:
    _deps, message = agent.build_deps(run_id, "placing")
    return message


def test_the_placing_session_is_told_where_last_year_put_each_note(tmp_path, monkeypatch):
    run_id = confirmed_notes_run()
    f = _fields(run_id)
    path = _template_workbook(tmp_path, {f["ppe"]: "4. Property, plant and equipment\nStated at cost."})
    monkeypatch.setattr(last_year.starting, "path_of", lambda conn, rid: path if rid == run_id else None)

    message = _message(run_id)

    assert "How last year's workbook placed its notes" in message
    assert f"- {f['ppe'].label} ({f['ppe'].template_name}, {f['ppe'].field_id}): 4. Property, plant and " \
           "equipment; Stated at cost." in message


def test_no_starting_workbook_means_no_last_year_section(monkeypatch):
    run_id = confirmed_notes_run()
    assert "How last year's workbook placed its notes" not in _message(run_id)


def test_the_accounting_policies_note_follows_the_setup_choice():
    run_id = confirmed_notes_run()
    assert last_year.POLICIES["whole"] in _message(run_id)
    with db.connect(immediate=True) as conn:
        conn.execute("UPDATE run_setup SET policies = 'by_topic' WHERE run_id = ?", (run_id,))
    message = _message(run_id)
    assert last_year.POLICIES["by_topic"] in message and last_year.POLICIES["whole"] not in message
