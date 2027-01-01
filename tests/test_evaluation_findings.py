"""Faults the evaluation round of 30 December 2026 led to: definitions the notes agent could not look up, amounts one
call saved over each other, a split the agent ignored, and a stray "ABC" in a person's workbook."""
from __future__ import annotations

from types import SimpleNamespace

import pytest
from pydantic_ai import ModelRetry

from app import db
from app.catalog import definitions
from app.extraction import agent as figures_agent, checking, job, splits, tools
from app.extraction.tools import FigureSave, PrintedLine
from app.figures import store
from app.notes import agent as notes_agent, coverage, figure_tools, tools as note_tools
from app.reading import store as reading
from app.review.needs_you import needs_you
from tests.evaluation_helpers import reference
from tests import reading_fakes as fakes
from tests.notes_agent_helpers import confirmed_notes_run
from tests.test_extraction_job import FINAL, SETUP, read_run, script, signed_in  # noqa: F401


def _numeric(session: str = "numeric") -> SimpleNamespace:
    return SimpleNamespace(deps=notes_agent.build_deps(confirmed_notes_run(), session)[0], run_step=1)


def _shares(cy, py=None, label="Class A", category="OrdinarySharesMember", field="SC-8"):
    return figure_tools.NoteFigure(field=field, category=category, lines=[PrintedLine(label=label, page=24, cy=cy, py=py)])


# Definitions ------------------------------------------------------------------------

def test_every_share_capital_and_related_party_field_has_a_definition_the_agent_can_look_up():
    ctx = _numeric()
    lines = [f.id for f in ctx.deps.outline.fields.values() if f.statement in figure_tools.NUMERIC and f.kind == "line"
             and f.primary_concept and definitions.definition_of("mfrs", f.primary_concept)]
    assert len(lines) > 30
    said = "\n".join(note_tools.lookup_definitions(ctx, lines[i:i + 12]) for i in range(0, len(lines), 12))
    assert all(f"{fid} " in said for fid in lines) and "no official definition" not in said
    assert "Definition: Report the value" in note_tools.show_note_fields(ctx, ["RP-13"])
    assert "RP-13 line: " in note_tools.find_note_fields(ctx, ["management fees"])
    assert "a blank needs no report" in coverage.report_missing_field(
        ctx, [coverage.MissingField(field="RP-13", reason="None printed.")])


def test_the_placing_session_is_not_offered_figure_fields_for_its_notes():
    ctx = _numeric("placing")
    assert "RP-13" not in note_tools.find_note_fields(ctx, ["management fees"])
    assert "RP-13" not in note_tools.lookup_definitions(ctx, ["management fees"])


def test_selling_goods_and_providing_services_have_their_own_definitions():
    for standard, prefix in (("mfrs", "ifrs-full"), ("mpers", "ifrs-smes")):
        goods = definitions.definition_of(standard, f"{prefix}_RevenueFromSaleOfGoodsRelatedPartyTransactions")
        services = definitions.definition_of(standard, f"{prefix}_RevenueFromRenderingOfServicesRelatedPartyTransactions")
        assert "sale of goods" in goods and "rendering of services" in services


# Amounts saved over each other --------------------------------------------------------

def test_share_classes_given_as_separate_entries_for_one_field_are_not_reported_saved():
    ctx = _numeric()
    out = figure_tools.save_figures(ctx, [_shares(1), _shares(12000, label="Class B"), _shares(37000, label="Class C")])
    assert out.startswith("Saved 1 of 3") and "CY 37,000 saved. Official definition:" in out
    assert "CY 1 not kept" in out and "CY 12,000 not kept" in out and "one entry that lists every printed line" in out
    together = _shares(1)
    together.lines += [PrintedLine(label="Class B", page=24, cy=12000), PrintedLine(label="Class C", page=24, cy=37000)]
    assert "CY 49,001 saved, in place of 37,000." in figure_tools.save_figures(ctx, [together])


def test_an_entry_the_store_refuses_does_not_cost_the_good_one_before_it(monkeypatch):
    def one_refused(conn, run_id, writes, actor):   # the last is refused, whatever the store's reason
        return save(conn, run_id, writes[:-1], actor) + [{"ok": False, "refused": "It cannot be saved."}]
    save = figure_tools.store.save_figures
    monkeypatch.setattr(figure_tools.store, "save_figures", one_refused)
    out = figure_tools.save_figures(_numeric(), [_shares(5), _shares(7)])
    assert out.startswith("Saved 1 of 2") and "CY 5 saved" in out and "not kept" not in out


def test_only_a_save_that_went_through_replaces_an_earlier_one():
    assert tools.overtaken([("a",), ("a",), ("b",)], [{"ok": True}, {"ok": True}, {"ok": True}]) == {0}
    assert tools.overtaken([("a",), ("a",)], [{"ok": True}, {"ok": False}]) == set()


def test_two_years_or_two_categories_of_one_field_are_not_the_same_place():
    out = figure_tools.save_figures(_numeric(), [_shares(5), _shares(None, 4), _shares(7, category=None)])
    assert out.startswith("Saved 3 of 3") and "not kept" not in out


@pytest.fixture
def run_id(signed_in):  # noqa: F811
    """A run whose balance sheet cites note 1 for its equipment, and whose note 1 splits it."""
    run_id = read_run(signed_in)
    face, note = fakes.good_page(2), fakes.good_page(3)
    face["blocks"][1]["html"] = ("<table><tr><td></td><td>Note</td><td>2021</td></tr>"
                                 "<tr><td>Plant and equipment</td><td>1</td><td>1,200</td></tr></table>")
    note["blocks"] = [{"type": "heading", "text": "1. Plant and equipment", "level": 2, "html": "", "items": []},
                      {"type": "table", "text": "", "items": [], "html": (
                          "<table><tr><td></td><td>Machinery</td><td>Office equipment</td><td>Total</td></tr>"
                          "<tr><td>At 31 December 2021</td><td>200</td><td>1.000</td><td>1,200</td></tr></table>")}]
    with db.connect(immediate=True) as conn:
        reading.save_page(conn, run_id, 2, face, None)
        reading.save_page(conn, run_id, 3, note, None)
    assert signed_in.post(f"/api/runs/{run_id}/setup", json=SETUP).status_code == 200
    return run_id


WHOLE = {"field": "FP-s28", "lines": [{"label": "Plant and equipment", "page": 2, "cy": 1200}]}


def test_the_figures_agent_is_told_the_same_of_two_entries_for_one_field(run_id):
    ctx = SimpleNamespace(deps=figures_agent.build_deps(run_id, "SOFP")[0], run_step=1)
    out = tools.save_figures(ctx, [FigureSave(**WHOLE), FigureSave(field="FP-s28", lines=[
        PrintedLine(label="Tools", page=2, cy=50)])])
    assert "Saved 1 of 2" in out and "CY 1,200 not kept" in out and "CY 50 saved" in out


def test_an_entry_that_was_refused_is_not_the_one_checked_for_a_split(run_id, monkeypatch):
    seen = []
    monkeypatch.setattr(tools.splits, "after_save", lambda deps, planned, saved: seen.extend(w.value for *_, w in planned) or [])
    real = tools.store.save_figures
    monkeypatch.setattr(tools.store, "save_figures", lambda conn, run, writes, actor: [
        {"ok": False, "refused": "No."}, *real(conn, run, writes[1:], actor)])
    ctx = SimpleNamespace(deps=figures_agent.build_deps(run_id, "SOFP")[0], run_step=1)
    tools.save_figures(ctx, [FigureSave(**WHOLE), FigureSave(field="FP-s28", lines=[
        PrintedLine(label="Machinery", page=3, cy=200)])])
    assert seen == [200]


def test_naming_a_fields_own_category_is_the_same_place_as_leaving_it_out(monkeypatch):
    ctx = _numeric()
    monkeypatch.setattr(figure_tools, "instance_key", lambda conn, uuid, dims: "")   # a field of one category
    monkeypatch.setattr(figure_tools.store, "save_figures", lambda conn, run_id, writes, actor: [{"ok": True}] * len(writes))
    out = figure_tools.save_figures(ctx, [_shares(5), _shares(7, category=None)])
    assert out.startswith("Saved 1 of 2") and "CY 5 not kept" in out


def test_a_notes_own_text_is_offered_as_a_note_and_never_as_a_figure():
    ctx = _numeric()
    outline = ctx.deps.outline
    texts = [f for f in outline.fields.values() if f.concept_uuid in outline.note_ids]
    assert texts   # the numeric templates hold them too
    for f in texts:
        note = outline.note_ids[f.concept_uuid]
        found = note_tools.find_note_fields(ctx, [outline.notes[note].label])
        assert f"- {note} " in found and f"- {f.id} " not in found
        shown = note_tools.show_note_fields(ctx, [f.id])
        assert shown.startswith(note) and "holds a figure" not in shown
        said = note_tools.lookup_definitions(ctx, [f.id])
        assert said.split(": ", 1)[1] == note_tools.lookup_definitions(ctx, [note]).split(": ", 1)[1]
        assert outline.notes[note].label in said
        if outline.notes[note].mandatory:   # by either id it is a note that can be reported missing
            said = coverage.report_missing_field(ctx, [coverage.MissingField(field=f.id, reason="None printed.")])
            assert "needs no report" not in said and "holds a figure" not in said
    assert any(outline.notes[outline.note_ids[f.concept_uuid]].mandatory for f in texts)


# A split the agent keeps whole ----------------------------------------------------------

def _saved_whole(run_id):
    ctx = SimpleNamespace(deps=figures_agent.build_deps(run_id, "SOFP")[0], run_step=1)
    assert "Machinery 200 + Office equipment 1,000" in tools.save_figures(ctx, [FigureSave(**WHOLE)])
    return ctx


def test_a_line_kept_whole_is_asked_about_once_at_the_finish_and_never_holds_it_up(run_id, monkeypatch):
    monkeypatch.setattr(checking, "_reasons", lambda deps: [])   # nothing else is open
    ctx = _saved_whole(run_id)
    with pytest.raises(ModelRetry) as sent_back:
        checking.finish(ctx, checking.FinishReport(summary="Done."))
    assert "FP-s28" in str(sent_back.value) and "page 3 prints what makes it up" in str(sent_back.value)
    assert checking.finish(ctx, checking.FinishReport(summary="Done.")).unresolved == []
    explained = _saved_whole(run_id)   # one that says so by itself is not asked
    checking.finish(explained, checking.FinishReport(summary="Done.", unresolved=["FP-s28 covers both parts."]))
    named = _saved_whole(run_id)   # people are told of a field by its name
    name = named.deps.outline.person_name(named.deps.outline.get("FP-s28"))
    checking.finish(named, checking.FinishReport(summary="Done.", unresolved=[f"{name} covers both parts."]))


def test_a_line_split_since_or_settled_by_a_person_is_not_asked_about(run_id):
    ctx = _saved_whole(run_id)
    uuid = ctx.deps.outline.get("FP-s28").concept_uuid
    assert set(splits.still_whole(ctx.deps)) == {"FP-s28"}
    ctx.deps.kept_by_person.add((uuid, "CY"))   # a redo that keeps what a person confirmed
    assert splits.still_whole(ctx.deps) == {}
    ctx.deps.kept_by_person.clear()
    with db.connect() as conn:   # confirmed while the agent was paused, outside any redo
        [figure] = [r for r in store.run_figures(conn, run_id) if r["concept_uuid"] == uuid and r["period"] == "CY"]
        store.confirm_figure(conn, run_id, figure["id"], store.Actor("person", "ana@firm.com"))
    still = splits.still_whole(ctx.deps)
    assert not any(write.period == "CY" for write, _ in still.values())
    tools.save_figures(ctx, [FigureSave(field="FP-s28", lines=[PrintedLine(label="Machinery", page=3, cy=200)])])
    assert splits.still_whole(ctx.deps) == {}


async def test_a_line_still_whole_when_the_agent_is_done_waits_for_a_person(run_id):
    steps = [("save_figures", {"figures": [WHOLE]}), ("run_checks", {}), (FINAL, {"summary": "Saved it."}),
             (FINAL, {"summary": "Saved it.", "unresolved": ["Kept whole."]})]
    await job.run_extraction(run_id, model=script(steps, []))
    with db.connect() as conn:
        [item] = [i for i in needs_you(conn, run_id)["items"] if "what makes it up" in i["message"]]
    assert "filed whole in" in item["message"] and "FP-s28" not in item["message"] and item["statement"] == "SOFP"


# The scoring kit ------------------------------------------------------------------------

@pytest.mark.parametrize("text, company, expected", [
    ("<p>ABC</p><p>5. Receivables</p><p>Nil.</p>", "Kilat Sdn. Bhd.", ["5. Receivables", "Nil."]),
    ("<p>ABC 5. Receivables</p>", "Kilat Sdn. Bhd.", ["5. Receivables"]),
    ("ABCThe Company has none.", "Kilat Sdn. Bhd.", ["The Company has none."]),
    ("<p>ABC Holdings sells chairs.</p>", "ABC Holdings Sdn. Bhd.", ["ABC Holdings sells chairs."]),
    ("<p>ABC Holdings Berhad is the holding company.</p>", "Kilat Sdn. Bhd.",
     ["ABC Holdings Berhad is the holding company."]),
    ("<p>ABCD Bank lends to ABC.</p>", "Kilat Sdn. Bhd.", ["ABCD Bank lends to ABC."]),
    ("<table><tr><td>ABC</td><td>1,200</td></tr></table>", "Kilat Sdn. Bhd.", ["ABC 1,200"]),
])
def test_a_stray_abc_before_a_persons_note_is_not_part_of_it(text, company, expected):
    assert [u.text for u in reference.note_units(text, company)] == expected
