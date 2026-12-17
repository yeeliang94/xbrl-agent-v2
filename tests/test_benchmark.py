"""The benchmark files like a careful person and measures honestly."""
import sys
from pathlib import Path

import pytest

from app import db
from app.scoring.compare import RunValue
from tests.conftest import make_run

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import _benchmark as benchmark  # noqa: E402
import benchmark as driver  # noqa: E402


def _layouts(*values):
    return {"MFRS": [{"value": v, "label": v} for v in values], "MPERS": [{"value": v, "label": v} for v in values]}


SUGGESTED = {
    "company": {"value": "Test Sdn. Bhd."}, "year_end": {"value": "2025-03-31"},
    "standard": {"value": "MFRS"}, "level": {"value": "Company"}, "unit": {"value": "RM"},
    "statements": [
        {"statement": "SOFP", "found": True, "pages": [13], "layout": "OrderOfLiquidity",
         "layouts": _layouts("CuNonCu", "OrderOfLiquidity")},
        {"statement": "SOCI", "found": False, "pages": [], "layout": "NotPrepared",
         "layouts": _layouts("BeforeTax", "NetOfTax", "NotPrepared")},
    ],
}
MAP = {"notes": [{"number": "4", "title": "Revenue", "first_page": 23, "last_page": 24, "sub_notes": []}]}


def test_setup_keeps_the_readers_choices_and_corrects_only_what_the_key_states():
    key = {"unit": "RM thousands", "standard": "MFRS", "level": "Company", "year_end": "2025-03-31"}
    body, corrections = benchmark.confirmed_setup(SUGGESTED, MAP, key)
    assert body["unit"] == "RM'000"
    assert corrections == [{"field": "unit", "reader": "RM", "key": "RM'000"}]
    sofp, soci = body["statements"]
    assert sofp == {"statement": "SOFP", "layout": "OrderOfLiquidity", "included": True, "pages": [13]}
    assert soci["included"] is False
    assert body["notes"] == [{"number": "4", "title": "Revenue", "first_page": 23, "last_page": 24}]


def test_a_vague_key_fact_is_not_used_to_correct_the_reader():
    body, corrections = benchmark.confirmed_setup(SUGGESTED, MAP, {"unit": "see note 2", "level": "Company, by guarantee"})
    assert corrections == []
    assert (body["unit"], body["level"]) == ("RM", "Company")


def test_a_question_is_answered_from_the_key_or_else_keeps_the_setup():
    question = {"id": 1, "field": "unit", "statement": None, "setup_value": "RM",
                "choices": [{"value": "RM'000", "suggested": True}, {"value": "RM", "suggested": False}]}
    assert benchmark.pick_answer(question, {"unit": "RM"}) == {
        "choice": 1, "field": "unit", "statement": None, "value": "RM", "basis": "key", "agent_suggested": False}
    layout = {**question, "field": "layout", "setup_value": "RM"}
    assert benchmark.pick_answer(layout, {})["basis"] == "kept_setup"
    assert benchmark.pick_answer(layout, {})["choice"] == 1


def test_consistency_counts_cells_every_repeat_agrees_on():
    a = {("x", "CY", "Company", ""): RunValue(100.0), ("y", "CY", "Company", ""): RunValue(5.0)}
    b = {("x", "CY", "Company", ""): RunValue(100.0), ("y", "CY", "Company", ""): RunValue(6.0)}
    c = {("x", "CY", "Company", ""): RunValue(100.0)}   # y left blank: a disagreement, not a skip
    assert benchmark.consistency([a, a]) == 1.0
    assert benchmark.consistency([a, b]) == 0.5
    assert benchmark.consistency([a, b, c]) == 0.5
    assert benchmark.consistency([a]) is None


def test_a_millions_document_keeps_its_unit():
    suggested = {**SUGGESTED, "unit": {"value": "RM'000,000"}}
    body, corrections = benchmark.confirmed_setup(suggested, MAP, {"unit": "RM million"})
    assert (body["unit"], corrections) == ("RM'000,000", [])


def test_the_summary_counts_only_clean_filings_and_scores_an_unscored_statement_as_zero():
    def row(outcome, seconds, sofp):
        return {"outcome": outcome, "specialist_seconds": seconds, "cost_usd": 0.1, "scores": {"SOFP": sofp}}
    rows = [row("complete", 100, {"complete_and_accurate": 0.9}),
            row("review_needed", 140, {"complete_and_accurate": 0.8}),
            row("review_needed", 120, {"not_scored": "The run's SOFP template is another layout."}),
            row("failed", 5, {"complete_and_accurate": 1.0}),
            {"doc": "Doc 1", "error": "Reading failed."}]
    summary = benchmark.document_summary(rows)
    assert summary["clean_filings"] == 3
    assert summary["median_specialist_seconds"] == 120      # the fast failure is not counted
    assert summary["max_specialist_seconds"] == 140
    assert "p95_specialist_seconds" not in summary          # far fewer than 100 filings
    assert summary["median_complete_and_accurate"] == {"SOFP": 0.8}
    assert summary["unscored_statements"] == {"SOFP": 1}
    assert summary["outcomes"] == {"complete": 1, "review_needed": 2, "failed": 1, "error": 1}


@pytest.mark.parametrize("label", ["..", "../real", "a/b", "", ".hidden"])
def test_a_label_cannot_point_outside_the_benchmark_folder(label):
    with pytest.raises(SystemExit):
        driver._args(["--label", label])


def test_a_key_for_another_layout_is_reported_not_scored():
    run_id = make_run()
    key = {"statements": {"SOFP": {"lines": [{"label": "Cash", "entry": [
        {"concept_uuid": "not-a-field-of-this-template", "cy": 1, "py": 2}]}]},
        "SOPL": {"pages": [14]}}}
    with db.connect() as conn:
        scores = benchmark.key_scores(conn, run_id, key)
    assert list(scores) == ["SOFP"]
    assert "another layout" in scores["SOFP"]["not_scored"]
