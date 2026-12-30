"""The figures agent's view of the template, its advice after a save, its
coverage receipt, the workbench decision and the definitions."""
from __future__ import annotations

from collections import Counter

import pytest
from pydantic_ai.messages import BinaryContent, ModelRequest, ToolReturnPart

from app import db
from app.agents import history, workbench
from app.catalog import definitions, lookup
from app.extraction import coverage, feedback, outline as ol, outline_text
from app.extraction.coverage import CoverageLine
from tests import reading_fakes as fakes
from tests.conftest import make_run

SOFP = "mfrs-company-sofp-cunoncu-v1"


@pytest.fixture
def sofp():
    run_id = make_run()
    with db.connect() as conn:
        family = lookup.run_family(conn, run_id)
        return ol.build(conn, family), lookup.template_concepts(conn, SOFP), lookup.edges_for(conn, {SOFP})


def test_every_field_has_its_own_id_and_a_repeated_label_is_told_apart_by_its_path(sofp):
    outline, concepts, _ = sofp
    assert len(outline.fields) == len(concepts) == len(outline.by_uuid)
    assert all(outline.get(f.id.lower()) is f for f in outline.fields.values())
    repeated = Counter(c.plain_label.lower() for c in concepts if c.kind != "ABSTRACT")
    assert sum(n for n in repeated.values() if n > 1) > 80          # the trap v1 fell into
    places = Counter(f.where for f in outline.fields.values() if f.kind != ol.HEADING)
    assert [where for where, n in places.items() if n > 1] == []
    current = outline.fields["FP-s141"]
    assert current.where == ("Current assets › Trade and other current receivables › Current trade receivables › "
                             "Trade receivables due from holding company")
    assert outline.fields["FP-s99"].where.startswith("Non-current assets › Trade and other non-current receivables")


def test_headings_are_marked_and_every_total_names_its_parts_with_their_signs(sofp):
    outline, concepts, edges = sofp
    for c in concepts:
        f = outline.for_uuid(c.concept_uuid)
        assert (f.kind == ol.HEADING) == (c.kind == "ABSTRACT")
        if c.concept_uuid in edges:
            assert f.kind == ol.TOTAL
            assert sorted((outline.for_uuid(ch).id, k) for ch, k in edges[c.concept_uuid]) == sorted(f.parts)
    assert ("FP-42", -1.0) in outline.fields["FP-47"].parts     # total equity subtracts treasury shares
    assert outline.overall_sign("FP-42") == (-1.0, "FP-47")


def test_a_face_formula_row_carries_its_sub_sheet_lines(sofp):
    outline, _, _ = sofp
    ppe = outline.fields["FP-s39"]
    assert ppe.on_face and ppe.face_label == "Property, plant and equipment" and "FP-s39" in outline.roots["SOFP"]
    assert "FP-s28" in outline.descendants("FP-s39") and outline.fields["FP-s28"].parent == "FP-s39"
    text = outline_text.render(outline, "SOFP")
    assert "FP-s39 total (face row): *Property, plant and equipment = FP-s20 + FP-s26" in text
    assert "FP-7 heading: Non-current assets" in text
    assert "FP-47 total: *Total equity = FP-41 - FP-42 + FP-46" in text
    assert all(fid in text for fid, f in outline.fields.items() if f.kind != ol.HEADING)
    assert len(text) < 40_000     # fits the first message


def _saved(outline, values: dict) -> dict:
    return {(outline.fields[fid].concept_uuid, period): {"value": v, "stated_value": None, "children_status": None}
            for (fid, period), v in values.items()}


def test_advice_after_a_save_names_signs_double_bookings_catch_alls_and_empty_face_rows(sofp):
    outline, _, _ = sofp
    saved = _saved(outline, {("FP-42", "CY"): -50.0, ("FP-41", "CY"): -10.0, ("FP-s139", "CY"): 700.0,
                             ("FP-s181", "CY"): 700.0, ("FP-s404", "CY"): 30.0, ("FP-s147", "CY"): 30.0})
    saved[(outline.fields["FP-s39"].concept_uuid, "CY")] = {"value": 900.0, "stated_value": 900.0,
                                                           "children_status": "aggregate_only"}
    points = feedback.points(outline, saved, [("FP-42", "CY"), ("FP-41", "CY"), ("FP-s139", "CY"),
                                              ("FP-s147", "CY"), ("FP-s39", "CY")], ("CY", "PY"))
    text = "\n".join(points)
    assert "FP-42 Treasury shares is saved as -50 for this year, but Total equity subtracts this field" in text
    assert "FP-41 Retained earnings is saved as -10 for this year, so it reduces Total equity" in text
    # Cash and receivables both add into total assets, so the same amount there counts twice; an asset and a
    # liability (other receivables and trade payables, 30 each) share no total, so they are not named.
    assert "FP-s139 Trade receivables and FP-s181 Cash in hand both hold 700 for this year" in text
    assert "FP-s404" not in text
    assert "FP-s147 Other current trade receivables is filled while the dedicated fields beside it are empty: " \
           "FP-s140 Trade receivables due from contract customers" in text
    assert "FP-s39 Property, plant and equipment is a face row fed by its sub-sheet lines" in text
    assert "replaced by the formula in mTool" in text
    assert feedback.points(outline, _saved(outline, {("FP-s28", "CY"): 5.0}), [("FP-s28", "CY")],
                           ("CY", "PY")) == []


def test_a_face_row_whose_lines_fall_short_of_the_printed_amount_gets_advice(sofp):
    # A Group filing (owner, 1 December 2026): RM 3 of small lines saved, RM 5,000,000 of combined land and
    # buildings left on no line. The advice comes whichever field was saved: the face row or a line under it.
    outline, _, _ = sofp
    line = next(d for d in outline.descendants("FP-s39") if outline.fields[d].kind == ol.LINE)
    saved = _saved(outline, {(line, "CY"): 3.0})
    saved[(outline.fields["FP-s39"].concept_uuid, "CY")] = {"value": 3.0, "stated_value": 5_000_003.0,
                                                           "children_status": None}
    for written in ([(line, "CY")], [("FP-s39", "CY")]):
        text = "\n".join(feedback.points(outline, saved, written, ("CY", "PY")))
        assert ("FP-s39 Property, plant and equipment prints 5,000,003 for this year, but its sub-sheet lines add "
                "up to 3, so 5,000,000 of what the report prints is on none of them") in text
        assert "only lines can be typed" in text
    # Lines that agree with the printed amount, or a year with no printed amount, get no such advice.
    saved[(outline.fields["FP-s39"].concept_uuid, "CY")]["stated_value"] = 3.0
    assert not [p for p in feedback.points(outline, saved, [(line, "CY")], ("CY", "PY")) if "prints" in p]
    saved[(outline.fields["FP-s39"].concept_uuid, "CY")]["stated_value"] = None
    assert not [p for p in feedback.points(outline, saved, [(line, "CY")], ("CY", "PY")) if "prints" in p]


def test_coverage_finds_the_printed_lines_and_tolerates_wording():
    contents = {2: fakes.good_page(2)}
    printed = coverage.printed_lines(contents, [2])
    assert [(p.label, p.page) for p in printed] == [("Plant and equipment", 2), ("Trade payables", 2)]
    report = [CoverageLine(label="Plant & equipment (Note 1)", page=2, action="written", fields=["FP-s28"])]
    assert [m.label for m in coverage.unaccounted(printed, report)] == ["Trade payables"]
    twice = [coverage.Printed("Lease liabilities", 6, 0), coverage.Printed("Lease liabilities", 6, 1)]
    one = [CoverageLine(label="Lease liabilities", page=6, action="skipped", reason="test")]
    missing = coverage.unaccounted(twice, one)
    assert coverage.describe(missing[0], twice) == "'Lease liabilities' (page 6, the second time it is printed there)"


def test_one_place_decides_the_code_workbench():
    on = {"code_workbench": True, "claude_sandbox_real_documents": False}
    assert workbench.decide("gpt-6-luna", settings=on).on
    assert not workbench.decide("gpt-6-luna", wanted=False, settings=on).on
    off = workbench.decide("gpt-6-luna", settings={**on, "code_workbench": False})
    assert not off.on and "Settings page" in off.why
    claude = workbench.decide("claude-sonnet-4-6", settings=on)
    assert not claude.on and "test documents" in claude.why
    assert workbench.decide("claude-sonnet-4-6", settings={**on, "claude_sandbox_real_documents": True}).on


def test_the_gateway_gives_claude_no_workbench(monkeypatch):
    monkeypatch.setenv("LLM_PROXY_URL", "https://gateway.example/v1")
    settings = {"code_workbench": True, "claude_sandbox_real_documents": True}
    assert not workbench.decide("claude-sonnet-4-6", settings=settings).on
    assert workbench.decide("gpt-6-luna", settings=settings).on


def test_official_definitions_by_field_and_by_words(sofp):
    outline, _, _ = sofp
    text = definitions.definition_of("mfrs", outline.fields["FP-s141"].primary_concept)
    assert "holding company" in text.lower()
    assert definitions.search("mfrs", "trade receivables")[0]["label"]
    with pytest.raises(ValueError):
        definitions.load("ifrs")


def _picture(call_id: str) -> ModelRequest:
    picture = ["PDF page 1:", BinaryContent(b"x", media_type="image/png")]
    return ModelRequest(parts=[ToolReturnPart("view_pages", picture, tool_call_id=call_id)])


def test_page_pictures_stay_until_the_first_save_then_are_cut_in_one_go():
    trimmer = history.Trimmer(text_tools=frozenset(), saved=lambda messages: any(
        isinstance(p, ToolReturnPart) and p.tool_name == "save_figures" for m in messages for p in m.parts),
        picture_budget=4, dropped_note="dropped")
    pictures = [_picture(f"p{i}") for i in range(6)]
    assert trimmer(pictures) == pictures                       # nothing goes before the first save
    saved = pictures + [ModelRequest(parts=[ToolReturnPart("save_figures", "Saved 1", tool_call_id="s")])]
    shaped = trimmer(saved)
    kept = [m for m in shaped[:6] if any(isinstance(i, BinaryContent) for i in m.parts[0].content)]
    assert len(kept) == 2 and shaped[0].parts[0].content[-1] == "dropped"
    assert trimmer(saved + [_picture("p6")])[5] is shaped[5]   # under the budget again: nothing more is cut


def test_separately_printed_lines_that_end_up_in_one_face_field_get_advice(sofp):
    from types import SimpleNamespace

    from app.extraction import accounting
    from app.extraction.coverage import CoverageLine

    outline = sofp[0] if isinstance(sofp, tuple) else sofp
    deps = SimpleNamespace(outline=outline, statement_pages=[5])
    face_lines = [CoverageLine(label="Plant and equipment", page=5, action="written", fields=["FP-s28"]),
                  CoverageLine(label="Motor vehicles", page=5, action="written", fields=["FP-s24"])]
    advice = accounting.shared_face_fields(deps, face_lines)
    assert len(advice) == 1 and "FP-s39" in advice[0] and "Motor vehicles" in advice[0]
    # Note lines (not on the statement page) and a single line per face field get no advice.
    note_lines = [CoverageLine(label=x.label, page=17, action="written", fields=x.fields) for x in face_lines]
    assert accounting.shared_face_fields(deps, note_lines) == []
    assert accounting.shared_face_fields(deps, face_lines[:1]) == []


def test_folding_a_printed_face_line_into_payables_shows_the_filed_amount_and_the_empty_face_fields(sofp):
    """Live run, 30 November 2026: deferred income printed on its own went into payables' breakdown."""
    from types import SimpleNamespace

    from app.extraction import accounting

    outline = sofp[0]
    deps = SimpleNamespace(outline=outline, statement_pages=[14])
    lines = [CoverageLine(label="Deferred income", page=14, action="written", fields=["FP-s429"]),
             CoverageLine(label="Other payables and accruals", page=14, action="written", fields=["FP-s427"])]
    payables = outline.fields["FP-s437"]
    saved = {(payables.concept_uuid, "PY"): {"value": 4271921.0}, (payables.concept_uuid, "CY"): {"value": 401922.0}}
    [advice] = accounting.shared_face_fields(deps, lines, saved)
    assert "4,271,921 last year" in advice and "Contract liabilities" in advice
    assert "Trade and other non-current payables" not in advice      # another total's face fields are not offered


def test_the_equity_grid_s_year_blocks_get_no_face_line_advice():
    from types import SimpleNamespace

    from app.extraction import accounting

    cell = SimpleNamespace(id="CE-6-C", on_face=True, parent=None, used_by=[], kind="line", name="Equity")
    deps = SimpleNamespace(outline=SimpleNamespace(get=lambda fid: cell, above=lambda f: f), statement_pages=[16])
    lines = [CoverageLine(label="As at 1 January 2020", page=16, action="written", fields=["CE-6-C"]),
             CoverageLine(label="As at 1 January 2021", page=16, action="written", fields=["CE-6-C"])]
    assert accounting.shared_face_fields(deps, lines) == []


def test_a_printed_total_skipped_with_amounts_gets_advice_to_save_it_as_printed():
    from types import SimpleNamespace

    from app.extraction import accounting

    deps = SimpleNamespace(statement_pages=[14])
    printed = [coverage.Printed("Total liabilities", 14, 0)]
    lines = [CoverageLine(label="Total liabilities", page=14, action="skipped", reason="The template works it out."),
             CoverageLine(label="Current liabilities (heading)", page=14, action="skipped", reason="Heading.")]
    [advice] = accounting.skipped_with_amounts(deps, lines, printed)
    assert "'Total liabilities'" in advice and 'total "printed"' in advice


PAGE = {"kind": "statement", "blocks": [{"type": "table", "html": (
    "<table><tr><td></td><td>Note</td><td>2025</td><td>2024</td></tr>"
    "<tr><td>Balance at 1 January 2024</td><td></td><td>50</td><td>400</td></tr>"
    "<tr><td>Profit for the year</td><td></td><td>20</td><td>70</td></tr>"
    "<tr><td>Profit for the year</td><td></td><td>30</td><td>90</td></tr>"
    "<tr><td>Dividends</td><td>7</td><td>(10)</td><td>-</td></tr></table>")}]}


def test_saved_figures_account_for_the_lines_they_were_read_from():
    printed = coverage.printed_lines({6: PAGE}, [6])
    line = coverage.SavedLine
    # The first year's profit, and an opening balance named after its column but holding a printed amount.
    written, left = coverage.from_figures(printed, [
        line("CE-5-R", "Profit for the year", 6, 70), line("CE-3-R", "Retained earnings, opening", 6, 400)])
    assert [(w.label, w.fields) for w in written] == [("Balance at 1 January 2024", ["CE-3-R"]),
                                                      ("Profit for the year", ["CE-5-R"])]
    assert [coverage.describe(p, printed) for p in left] == [
        "'Profit for the year' (page 6, the second time it is printed there)", "'Dividends' (page 6)"]


def test_a_saved_amount_the_page_does_not_print_accounts_for_nothing():
    printed = coverage.printed_lines({6: PAGE}, [6])
    written, left = coverage.from_figures(printed, [coverage.SavedLine("CE-9-R", "Dividends payable", 6, 999)])
    assert left == printed and written[0].label == "Dividends payable"


@pytest.mark.parametrize("label, expected", [
    ("Other current trade receivables", True), ("*Revenue from sale of other goods", True),
    ("Miscellaneous payables due to non-controlling interests", True), ("Sundry debtors", True),
    ("Trade and other receivables", False), ("Other comprehensive income, net of tax", False),
    ("Expenses other than finance costs", False), ("Wages, salaries and others", False),
    ("Dividend, other income", False), ("Long term leasehold land", False)])
def test_a_catch_all_is_known_by_other_anywhere_in_its_name(label, expected):
    assert lookup.is_catch_all(label) is expected


def test_the_catch_all_advice_reads_the_whole_name_and_still_names_every_dedicated_field():
    run_id = make_run((("SOPL", "Function"),))
    with db.connect() as conn:
        outline = ol.build(conn, lookup.run_family(conn, run_id))

    def advice(fid):
        return "\n".join(feedback.points(outline, _saved(outline, {(fid, "CY"): 5.0}), [(fid, "CY")], ("CY", "PY")))
    assert "PL-s15 Revenue from sale of other goods is filled while the dedicated fields beside it" in advice("PL-s15")
    assert "PL-s111 Wages, salaries and others" in advice("PL-s120")      # the likeliest right field is still named
    assert "is filled while the dedicated fields" not in advice("PL-s111")
