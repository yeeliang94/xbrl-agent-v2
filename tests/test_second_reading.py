"""The second, independent reading: it runs beside the first on a copy, never touches the filing, and leaves a
comment only where the two differ."""
from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace

import pytest
from pydantic_ai.models.function import FunctionModel

from app import db
from app.extraction import compare, job, second
from app.figures import store
from app.review.needs_you import needs_you
from app.runs.events import list_events
from app.utils.paths import output_dir
from tests.test_scope_questions import ASK
from tests.test_extraction_job import FINAL, SETUP, read_run, script, signed_in  # noqa: F401

_START = second.SecondReading.start
DONE = (FINAL, {"summary": "Saved both lines.", "unresolved": ["The test page prints no equity."]})


@pytest.fixture
def run_id(signed_in, monkeypatch):  # noqa: F811
    monkeypatch.setattr(second.SecondReading, "start", _START)
    run_id = read_run(signed_in)
    assert signed_in.post(f"/api/runs/{run_id}/setup", json=SETUP).status_code == 200
    return run_id


def _saves(payables: str, amount: float = 300) -> list:
    return [("save_figures", {"figures": [
        {"field": "FP-s28", "lines": [{"label": "Plant and equipment", "page": 2, "cy": 1200}]},
        {"field": payables, "lines": [{"label": "Trade payables", "page": 2, "cy": amount}]}]}),
        ("run_checks", {}), DONE]


async def _run(run_id: int, first: list, other: list, monkeypatch) -> None:
    """The first agent follows `first`, the second reading `other`."""
    async def start(self, model_id, model, filled):
        await _START(self, model_id, other if isinstance(other, FunctionModel) else script(other, []), filled)
    monkeypatch.setattr(second.SecondReading, "start", start)
    await job.run_extraction(run_id, model=script(first, []))


def _comments(run_id: int) -> list:
    with db.connect() as conn:
        return conn.execute("SELECT * FROM comments WHERE run_id = ? AND author_name = ? AND status = 'open'",
                            (run_id, second.ACTOR)).fetchall()


def _notice(run_id: int) -> str:
    return next(e["message"] for e in list_events(run_id=run_id) if "second" in e["message"].lower()
                and e["kind"] == "notice")


def _unchecked(run_id: int) -> str:
    """The one item in For review that says the figures were read only once."""
    with db.connect() as conn:
        [item] = [i for i in needs_you(conn, run_id)["items"] if i["kind"] == "agent_comment"]
    assert item["statement"] == "SOFP" and "statement of financial position" in item["message"]
    return item["message"]


async def test_an_amount_put_in_another_field_becomes_one_comment_and_changes_no_figure(run_id, monkeypatch):
    await _run(run_id, _saves("FP-s404"), _saves("FP-s427"), monkeypatch)
    [comment] = _comments(run_id)
    assert "put this amount in" in comment["text"] and "300 this year" in comment["text"]
    assert comment["target_kind"] == "line" and comment["statement"] == "SOFP"
    with db.connect() as conn:
        held = {r["value"] for r in store.run_figures(conn, run_id) if r["origin"] == "agent" and r["value"]}
        cost_lines = {r[0] for r in conn.execute("SELECT DISTINCT agent FROM model_calls WHERE run_id = ?", (run_id,))}
        assert conn.execute("SELECT status FROM stages WHERE run_id = ? AND name = 'extract'",
                            (run_id,)).fetchone()[0] == "done"
    assert held == {1200, 300} and len(cost_lines) == 2   # both readings' calls are recorded, apart
    assert "differs in 1 place" in _notice(run_id)
    assert not list(second._folder().iterdir())   # its copy is gone


async def test_two_readings_that_agree_leave_no_comment(run_id, monkeypatch):
    await _run(run_id, _saves("FP-s404"), _saves("FP-s404"), monkeypatch)
    assert _comments(run_id) == [] and "agrees with the first" in _notice(run_id)


async def test_a_different_amount_is_shown_both_ways(run_id, monkeypatch):
    await _run(run_id, _saves("FP-s404"), _saves("FP-s404", 330), monkeypatch)
    [comment] = _comments(run_id)
    assert "330 this year here, where this has 300 this year" in comment["text"]


async def test_a_second_reading_that_fails_costs_the_filing_nothing(run_id, monkeypatch):
    def broken(_messages, _info):
        raise RuntimeError("down")
    await _run(run_id, _saves("FP-s404"), FunctionModel(broken), monkeypatch)
    with db.connect() as conn:
        assert conn.execute("SELECT status FROM stages WHERE run_id = ? AND name = 'extract'",
                            (run_id,)).fetchone()[0] == "done"
    assert "could not finish" in _unchecked(run_id) and "not compared" in _notice(run_id)


async def test_a_slow_second_reading_is_not_waited_for(run_id, monkeypatch):
    async def slow(_messages, _info):
        await asyncio.sleep(60)
    monkeypatch.setattr(second, "WAIT_SECONDS", 0.05)
    await asyncio.wait_for(_run(run_id, _saves("FP-s404"), FunctionModel(slow), monkeypatch), 20)
    assert "not compared" in _notice(run_id) and not list(second._folder().iterdir())
    assert "did not finish in time" in _unchecked(run_id)


async def test_a_second_reading_that_cannot_start_asks_a_person_to_check(run_id, monkeypatch):
    def full(*_):
        raise OSError("no space left")
    monkeypatch.setattr(second, "_make_copy", full)
    await _run(run_id, _saves("FP-s404"), [], monkeypatch)
    assert "could not start" in _unchecked(run_id) and "not compared" in _notice(run_id)


async def test_a_restart_still_tells_of_a_reading_that_could_not_start(run_id, monkeypatch):
    async def killed(self, *_):
        raise asyncio.CancelledError()
    def full(*_):
        raise OSError("no space left")
    monkeypatch.setattr(second, "_make_copy", full)
    monkeypatch.setattr(second.SecondReading, "compare_with", killed)
    with pytest.raises(asyncio.CancelledError):
        await _run(run_id, _saves("FP-s404"), [], monkeypatch)
    await job.run_extraction(run_id, model=script([], []))
    assert "the server stopped" in _unchecked(run_id)


def test_a_group_filing_says_whose_figures_were_read_only_once(run_id, monkeypatch):
    family = second.agent.run_family
    monkeypatch.setattr(second.agent, "run_family", lambda conn, run: SimpleNamespace(
        entity_scopes=("Group", "Company"), variants=family(conn, run).variants))
    with db.connect(immediate=True) as conn:
        for entity in ("Group", "Company"):
            second.not_compared(conn, run_id, entity, ["SOFP"], "it did not finish in time")
    said = [c["text"] for c in _comments(run_id)]
    assert "(Group figures)" in said[0] and "(Company figures)" in said[1]


async def test_a_later_comparison_takes_the_place_of_the_question(run_id, monkeypatch):
    with db.connect(immediate=True) as conn:
        for _ in range(2):   # and a second miss does not ask twice
            second.not_compared(conn, run_id, "Company", ["SOFP"], "it did not finish in time")
    assert len(_comments(run_id)) == 1
    await _run(run_id, _saves("FP-s404"), _saves("FP-s404"), monkeypatch)
    assert _comments(run_id) == []


def test_each_statement_missed_is_asked_about_on_its_own(run_id):
    with db.connect(immediate=True) as conn:
        second.not_compared(conn, run_id, "Company", ["SOFP", "SOPL"], "it did not finish in time")
        compare.leave(conn, run_id, "Company", second.ACTOR, ["SOFP"], [])   # only the first is redone and compared
        left = conn.execute("SELECT statement FROM comments WHERE run_id = ? AND status = 'open'", (run_id,)).fetchall()
    assert [r["statement"] for r in left] == ["SOPL"]


async def test_a_doubt_that_cannot_be_read_still_says_the_figures_were_not_compared(run_id, monkeypatch):
    def broken(_self):
        raise OSError("gone")
    monkeypatch.setattr(second.SecondReading, "_doubt", broken)
    await _run(run_id, _saves("FP-s404"), [ASK], monkeypatch)
    assert "the comparison failed" in _unchecked(run_id)


async def test_its_entry_ends_when_the_first_agent_stops_to_ask(run_id, monkeypatch):
    async def slow(_messages, _info):
        await asyncio.sleep(60)
    await asyncio.wait_for(_run(run_id, [ASK], FunctionModel(slow), monkeypatch), 20)
    kinds = [e["kind"] for e in list_events(run_id=run_id) if "Second" in ((e["data"] or {}).get("agent") or "")]
    assert kinds == ["statement", "stopped"]


async def test_a_persons_figure_is_never_compared(run_id, monkeypatch):
    with db.connect(immediate=True) as conn:
        from app.extraction import outline
        from app.catalog.lookup import run_family
        family = run_family(conn, run_id)
        field = outline.build(conn, family).get("FP-s404")
        store.save_figure(conn, run_id, store.FigureWrite(field.concept_uuid, "CY", "Company", 999,
                                                            [store.Line("Trade payables", 2, 999)]),
                          store.Actor("person", "aina@firm.my"))
    await _run(run_id, [("save_figures", {"figures": [
        {"field": "FP-s28", "lines": [{"label": "Plant and equipment", "page": 2, "cy": 1200}]}]}),
        ("run_checks", {}), (FINAL, {"summary": "x"}), DONE], _saves("FP-s404"), monkeypatch)
    assert _comments(run_id) == []


async def test_its_steps_stay_out_of_the_activity_and_its_figures_are_kept(run_id, monkeypatch):
    await _run(run_id, _saves("FP-s404"), _saves("FP-s404", 330), monkeypatch)
    began, ended, about = [e for e in list_events(run_id=run_id) if "Second" in ((e["data"] or {}).get("agent") or "")]
    assert began["kind"] == "statement" and "a second time" in began["message"]   # its time counts from here
    assert ended["kind"] == "completed"   # to here
    assert about["kind"] == "notice" and "see its comments" in about["message"]
    [record] = (output_dir() / "runs" / f"run-{run_id}").glob("second-reading-*.json")
    kept = json.loads(record.read_text())
    assert 330 in {f["value"] for f in kept["figures"]} and len(kept["differences"]) == 1
    with db.connect() as conn:   # the guidance both agents were given is on record
        assert conn.execute("SELECT COUNT(*) FROM run_guidance WHERE run_id = ? AND stage = 'extract'",
                            (run_id,)).fetchone()[0] == 2


async def test_a_doubt_about_the_setup_becomes_a_comment_not_a_question(run_id, monkeypatch):
    await _run(run_id, _saves("FP-s404"), [ASK], monkeypatch)
    unchecked, doubt = [c["text"] for c in _comments(run_id)]
    assert "doubts the setup" in doubt and ASK[1]["question"] in doubt
    assert "No second reading checked" in unchecked and "doubt about the setup" in unchecked
    assert "doubt about the setup" in _notice(run_id)
    assert not [e for e in list_events(run_id=run_id) if e["kind"] == "asked"]


async def test_an_unfinished_second_reading_is_not_compared(run_id, monkeypatch):
    # It saves and stops without checking: its figures stand for nothing.
    monkeypatch.setattr(second.progress, "covered", lambda deps, done: () if deps.agent and "Second" in deps.agent
                        else tuple(deps.statements))
    await _run(run_id, _saves("FP-s404"), _saves("FP-s427"), monkeypatch)
    assert "did not cover" in _unchecked(run_id) and "did not cover" in _notice(run_id)


def _fields(*statements: str):
    made = {f"f{i}": SimpleNamespace(id=f"f{i}", concept_uuid=f"u{i}", name=f"Line {i}", statement=s, kind="line",
                                     on_face=True, parent=None) for i, s in enumerate(statements)}
    return SimpleNamespace(fields=made, get=made.get, above=lambda f: f, person_name=lambda f: f.name)


def _held(**values) -> dict:
    return {(uuid, "CY"): {"value": v, "person_edited": 0, "from_workbook": 0, "locked": 0, "origin": "agent"}
            for uuid, v in values.items()}


def test_equal_amounts_in_two_statements_are_two_differences():
    apart = compare.differences(_fields("SOFP", "SOPL"), ("SOFP", "SOPL"), _held(u0=300), _held(u1=300))
    assert len(apart) == 2 and not any("put this amount in" in d.text for d in apart)
    together = compare.differences(_fields("SOFP", "SOFP"), ("SOFP",), _held(u0=300), _held(u1=300))
    assert len(together) == 1 and "put this amount in" in together[0].text


@pytest.mark.parametrize("first, other", [(_held(u0=0), {}), ({}, _held(u0=0))])
def test_a_blank_is_not_a_zero(first, other):
    [difference] = compare.differences(_fields("SOFP"), ("SOFP",), first, other)
    assert "nothing" in difference.text and "sign" not in difference.text


@pytest.mark.parametrize("first, other", [(_held(u0=0), {}), (_held(u0=300), _held(u0=0, u1=300))])
def test_a_zero_is_not_taken_for_a_blank_field(first, other):
    found = compare.differences(_fields("SOFP", "SOFP"), ("SOFP",), first, other)
    assert not any("put this amount in" in d.text or "opposite sign" in d.text for d in found)


async def test_a_question_about_several_fields_is_closed_by_done_only(run_id, signed_in, monkeypatch):  # noqa: F811
    monkeypatch.setattr(compare, "differences", lambda outline, *_: [
        compare.Difference(outline.get("FP-s404"), "Two fields differ. Check which is right.", several=True)])
    await _run(run_id, _saves("FP-s404"), _saves("FP-s404"), monkeypatch)
    [comment] = _comments(run_id)
    with db.connect() as conn:
        figure = conn.execute("SELECT id FROM figures WHERE run_id = ? AND concept_uuid = ? AND period = 'CY'",
                              (run_id, comment["concept_uuid"])).fetchone()[0]
    right = f"/api/runs/{run_id}/figures/{figure}/confirm"
    assert signed_in.post(right, json={"comments": [comment["id"]]}).status_code == 200
    assert len(_comments(run_id)) == 1
    assert signed_in.post(f"/api/runs/{run_id}/comments/{comment['id']}/done").status_code == 200
    assert _comments(run_id) == []


def test_lines_split_differently_under_one_heading_are_a_question_about_several_fields():
    fields = _fields("SOFP", "SOFP")
    fields.above = lambda _f: fields.fields["f0"]
    [found] = compare.differences(fields, ("SOFP",), _held(u0=100, u1=200), _held(u0=150, u1=150))
    assert found.several and "Line 0" in found.text and "Line 1" in found.text


async def test_a_comparison_cut_off_by_a_restart_is_said_once(run_id, monkeypatch):
    async def killed(self, *_):
        raise asyncio.CancelledError()
    monkeypatch.setattr(second.SecondReading, "compare_with", killed)
    with pytest.raises(asyncio.CancelledError):
        await _run(run_id, _saves("FP-s404"), _saves("FP-s404"), monkeypatch)
    for _ in range(2):   # the statements are finished, so the next attempts have nothing to fill
        await job.run_extraction(run_id, model=script([], []))
    said = [e["message"] for e in list_events(run_id=run_id) if "not compared" in e["message"]]
    assert len(said) == 1 and "the server stopped" in said[0] and "the server stopped" in _unchecked(run_id)
