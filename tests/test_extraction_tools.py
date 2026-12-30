"""The figures agent's tools and finish check, called directly on a real run:
page checks on a save, advice given once, coverage of printed lines, and
when the finish is sent back. No model."""
from __future__ import annotations

from types import SimpleNamespace

import pytest
from pydantic_ai import ModelRetry

from app.extraction import accounting, agent, checking, coverage, tools
from app.extraction.tools import FigureSave, PrintedLine
from tests import reading_fakes as fakes
from tests.test_extraction_job import SETUP, read_run, signed_in  # noqa: F401 - the fixture


@pytest.fixture
def deps(signed_in):  # noqa: F811
    run_id = read_run(signed_in)
    assert signed_in.post(f"/api/runs/{run_id}/setup", json=SETUP).status_code == 200
    return agent.build_deps(run_id, "SOFP")[0]


def _save(deps, field: str, cy: float, page: int = 2) -> str:
    entry = FigureSave(field=field, lines=[PrintedLine(label="A line", page=page, cy=cy)])
    return tools.save_figures(SimpleNamespace(deps=deps, run_step=1), [entry])


def test_a_save_citing_a_page_outside_the_document_is_refused(deps):
    out = _save(deps, "FP-s28", 1200, page=99)
    assert f"FP-s28 Plant and equipment: not saved. Page 99 is outside the document, which has " \
           f"{deps.page_count} pages." in out
    assert deps.writes == 0


def test_advice_is_given_once_per_field_until_its_value_changes(deps):
    point = "FP-s147 Other current trade receivables is filled while the dedicated fields beside it are empty"
    assert point in _save(deps, "FP-s147", 30)
    assert point not in _save(deps, "FP-s147", 30)       # the same value: said already
    assert point in _save(deps, "FP-s147", 31)           # the value changed: said again


def test_a_filled_field_is_answered_with_its_whole_official_definition_once(deps):
    first = _save(deps, "FP-s17", 1200)
    assert "FP-s17 Building on short term leasehold land: CY 1,200 saved. Official definition: Report the value" in first
    assert "an unexpired period of less than fifty years." in first      # the deciding words stand at the very end
    assert "Official definition" not in _save(deps, "FP-s17", 1300)
    tools.lookup_definitions(SimpleNamespace(deps=deps), ["FP-s16"])
    assert "Official definition" not in _save(deps, "FP-s16", 5)         # it was looked up already


def test_only_the_lines_no_saved_figure_stands_for_are_left_to_explain(deps):
    ctx = SimpleNamespace(deps=deps, run_step=1)
    tools.save_figures(ctx, [FigureSave(field="FP-s28", lines=[PrintedLine(label="Plant and equipment", page=2,
                                                                          cy=1200)])])
    out = checking.run_checks(ctx)
    assert "'Trade payables' (page 2)" in out and "'Plant and equipment' (page 2)" not in out
    skipped = coverage.CoverageLine(label="Trade payables", page=2, action="skipped", reason="A test.")
    assert accounting.report_coverage(ctx, [skipped]).startswith("Every printed line is accounted for")
    # A later change keeps the explanation, and a cleared figure opens its line again without being asked.
    tools.clear_figures(ctx, [tools.FigureClear(field="FP-s28")])
    assert "'Plant and equipment' (page 2)" in checking.run_checks(ctx) and len(deps.coverage_open) == 1


def test_blank_required_fields_are_information_only(deps):
    _save(deps, "FP-s28", 1200)
    out = checking.run_checks(SimpleNamespace(deps=deps))
    assert "For information, required fields blank this year (blank is right when the report does not show it):" \
        in out
    blank = out.split("For information, required fields")[1].split("Passed:")[0].split(" printed lines are")[0]
    assert "unresolved" not in blank and "coverage" not in blank


def test_a_header_row_of_years_is_not_a_printed_line():
    page = fakes.good_page(2)
    page["blocks"][1]["html"] = ("<table><tr><td>ASSETS</td><td>2021</td><td>2020</td></tr>"
                                 "<tr><td>Plant and equipment</td><td>1,200</td><td>1,000</td></tr>"
                                 "<tr><td>Deposits</td><td>2021</td><td>-</td></tr></table>")
    printed = coverage.printed_lines({2: page}, [2])
    assert [p.label for p in printed] == ["Plant and equipment", "Deposits"]


@pytest.fixture
def _accounted(monkeypatch):
    """The account of the printed lines is taken as given on the deps."""
    monkeypatch.setattr(checking, "account", lambda deps, **_k: [])
    monkeypatch.setattr(checking.splits, "still_whole", lambda deps: {})


def _finish_deps(**state) -> SimpleNamespace:
    base = dict(writes=2, checked_at=2, checks_open=[], coverage_open=[], refused_finish=False,
                max_steps=60, finish=None, event=lambda *a, **k: None)
    return SimpleNamespace(**{**base, **state})


def test_a_printed_line_neither_saved_nor_explained_sends_the_finish_back_naming_it(_accounted):
    deps = _finish_deps(coverage_open=["'Trade payables' (page 2)"])
    with pytest.raises(ModelRetry) as refused:
        checking.finish(SimpleNamespace(deps=deps, run_step=5), checking.FinishReport(summary="x"))
    assert "'Trade payables' (page 2)" in str(refused.value)
    deps = _finish_deps()
    assert checking.finish(SimpleNamespace(deps=deps, run_step=5), checking.FinishReport(summary="x"))


def test_only_failing_checks_left_allows_an_honest_finish_at_once(_accounted):
    honest = checking.FinishReport(summary="x", unresolved=["The report itself does not balance."])
    deps = _finish_deps(checks_open=["Balance: assets differ from equity and liabilities."])
    assert checking.finish(SimpleNamespace(deps=deps, run_step=5), honest) is honest
    # With a printed line open as well, the finish is sent back first.
    stale = _finish_deps(checks_open=["Balance: differs."], coverage_open=["'Cash' (page 2)"])
    with pytest.raises(ModelRetry):
        checking.finish(SimpleNamespace(deps=stale, run_step=5), honest)


def test_advice_worked_out_by_a_refused_finish_is_still_given_by_the_next_check(deps, monkeypatch):
    _save(deps, "FP-s28", 1200)
    monkeypatch.setattr(accounting, "shared_face_fields", lambda *a: ["Two lines share a field."])
    ctx = SimpleNamespace(deps=deps, run_step=1)
    with pytest.raises(ModelRetry) as refused:
        checking.finish(ctx, checking.FinishReport(summary="x"))
    assert "share a field" not in str(refused.value)
    assert "Two lines share a field." in checking.run_checks(ctx)
    assert "Two lines share a field." not in checking.run_checks(ctx)
