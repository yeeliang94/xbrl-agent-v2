"""The As printed view follows the page: each saved line is put back on its
printed row, under the report's own heading (live run, 30 November 2026:
lines were sorted by label, sections repeated and an agent's own words shown)."""
from __future__ import annotations

from types import SimpleNamespace

from app.figures import views
from app.reading import printed

FACE = {"kind": "statement", "title": "Statement of financial position", "blocks": [
    {"type": "heading", "text": "Statement of financial position", "level": 1},
    {"type": "table", "html": (
        "<table><tr><th></th><th>Note</th><th>2021</th><th>2020</th></tr>"
        "<tr><td>Non-current assets</td><td></td><td></td><td></td></tr>"
        "<tr><td>Office equipment</td><td>4</td><td>7,541</td><td>-</td></tr>"
        "<tr><td>Current assets</td><td></td><td></td><td></td></tr>"
        "<tr><td>Receivables</td><td>5</td><td>391,675</td><td>3,774,428</td></tr>"
        "<tr><td>Cash and bank balances</td><td>6</td><td>2,551,004</td><td>5,003,869</td></tr>"
        "<tr><td></td><td></td><td>2,942,679</td><td>8,778,297</td></tr>"
        "<tr><td>Long term liability</td><td></td><td></td><td></td></tr>"
        "<tr><td>Lease liability</td><td>3</td><td>160,404</td><td>-</td></tr>"
        "<tr><td>Current liabilities</td><td></td><td></td><td></td></tr>"
        "<tr><td>Lease liability</td><td>3</td><td>36,148</td><td>-</td></tr>"
        "</table>")}]}


def test_a_page_s_printed_rows_keep_their_order_heading_and_a_dash_as_nil():
    rows = printed.printed_rows(FACE)
    assert [(r.label, r.heading) for r in rows] == [
        ("Office equipment", "Non-current assets"), ("Receivables", "Current assets"),
        ("Cash and bank balances", "Current assets"), ("", "Current assets"),
        ("Lease liability", "Long term liability"), ("Lease liability", "Current liabilities")]
    assert rows[0].amounts == (7541.0, 0.0)


def test_a_repeated_label_is_told_apart_by_its_amounts_and_an_unlabelled_total_by_its_amount():
    rows = printed.printed_rows(FACE)
    assert printed.find_row(rows, "Lease liability (current)", [36148.0, 0.0]).heading == "Current liabilities"
    assert printed.find_row(rows, "Lease liability (long term)", [160404.0, 0.0]).heading == "Long term liability"
    assert printed.find_row(rows, "Total current assets (unlabelled subtotal)", [2942679.0]).label == ""
    assert printed.find_row(rows, "Deferred income", [0.0]) is None


def test_a_row_printed_with_the_exact_words_wins_over_one_that_only_contains_them():
    """Codex review: a wrongly read "Current assets" total must not move under "Non-current assets" because
    the amounts happen to match that row."""
    rows = [printed.PrintedRow("Non-current assets", 0, "", (200.0, 190.0)),
            printed.PrintedRow("Current assets", 1, "", (100.0, 90.0))]
    assert printed.find_row(rows, "Current assets", [200.0, 190.0]).label == "Current assets"


def _concept(uuid, label, total=False):
    return SimpleNamespace(concept_uuid=uuid, plain_label=label, is_total=total, sheet="SOFP", row=1,
                           writable=True, kind="LEAF")


def _figure(fid, value, label, page=14, section="Current assets › Cash and cash equivalents"):
    return {"id": fid, "value": value, "stated_value": None, "certainty": "sure", "reason": "", "person_edited": 0,
            "origin": "agent", "locked": 0, "children_status": None, "sign_question": 0,
            "lines": [{"page": page, "print_order": 0, "printed_label": label, "amount": value, "section": section}]}


def test_the_as_printed_rows_follow_the_page_under_its_own_headings_once():
    family = SimpleNamespace(level="company", entity_scopes=["Company"], periods=["CY", "PY"])
    concepts = {"lease-cur": _concept("lease-cur", "Lease liabilities"), "cash": _concept("cash", "Cash"),
                "lease-nc": _concept("lease-nc", "Lease liabilities"), "ppe": _concept("ppe", "Office equipment"),
                "tca": _concept("tca", "Total current assets", total=True),
                "note": _concept("note", "Accruals")}
    figures = {   # saved in no particular order, each line with print order 0, as an agent saves them
        ("lease-cur", "Company", "CY"): _figure(1, 36148.0, "Lease liability (current)"),
        ("cash", "Company", "CY"): _figure(2, 2551004.0, "Cash and bank balances"),
        ("tca", "Company", "CY"): _figure(3, 2942679.0, "Total current assets (unlabelled subtotal)"),
        ("lease-nc", "Company", "CY"): _figure(4, 160404.0, "Lease liability (long term)"),
        ("ppe", "Company", "CY"): _figure(5, 7541.0, "Office equipment"),
        ("note", "Company", "CY"): _figure(6, 399113.0, "Accruals", page=32, section="Current liabilities › Accruals"),
    }
    rows = views._report_rows(family, concepts, figures, set(), {14: printed.printed_rows(FACE)})
    assert [(r["kind"], r["label"]) for r in rows] == [
        ("heading", "Non-current assets"), ("line", "Office equipment"),
        ("heading", "Current assets"), ("line", "Cash and bank balances"), ("total", "Total current assets"),
        ("heading", "Long term liability"), ("line", "Lease liability"),
        ("heading", "Current liabilities"), ("line", "Lease liability"),
        # Not in a transcription: kept after the page's lines, under the section it was saved with.
        ("heading", "Current liabilities › Accruals"), ("line", "Accruals")]


def test_words_that_only_resemble_a_row_need_one_of_its_amounts():
    """Live run, 1 December 2026: the working-capital subtotal was shown under "Operating profit before
    changes in working capital" because the one label contains the other."""
    rows = [printed.PrintedRow("Operating profit before changes in working capital", 0, "", (6082.0, 3765.0)),
            printed.PrintedRow("Inventories", 1, "Changes in working capital", (2429.0, 805.0))]
    assert printed.find_row(rows, "Changes in working capital", [-9389.0, 8862.0]) is None
    # A nil both rows print is no evidence (Codex review).
    nil = [printed.PrintedRow("Operating profit before changes in working capital", 0, "", (6082.0, 0.0))]
    assert printed.find_row(nil, "Changes in working capital", [-9389.0, 0.0]) is None
    assert printed.find_row(rows, "Operating profit before working capital changes", [6082.0]).order == 0


def _line(label, amount, page=8):
    return {"page": page, "print_order": 0, "printed_label": label, "amount": amount, "section": "",
            "coefficient": 1.0}


def test_a_printed_line_filling_two_fields_is_shown_once_with_the_face_field_first():
    face = {"kind": "statement", "blocks": [{"type": "table", "html": (
        "<table><tr><td>Cash and bank balances</td><td>8,720</td><td>13,010</td></tr>"
        "<tr><td>Total equity</td><td>(25,237)</td><td>(27,432)</td></tr></table>")}]}
    family = SimpleNamespace(level="company", entity_scopes=["Company"], periods=["CY"])
    sub = SimpleNamespace(concept_uuid="bank", plain_label="Balances with banks", is_total=False,
                          sheet="SOFP-Sub-CuNonCu", row=40, writable=True, kind="LEAF")
    concepts = {"cash": _concept("cash", "Cash and cash equivalents"), "bank": sub,
                "teq": _concept("teq", "Total equity", total=True),
                "teqo": _concept("teqo", "Total equity attributable to owners", total=True)}
    fig = lambda fid, value, label: {**_figure(fid, value, label), "lines": [_line(label, value)]}
    figures = {("bank", "Company", "CY"): fig(1, 8720.0, "Cash and bank balances"),
               ("cash", "Company", "CY"): fig(2, 8720.0, "Cash and bank balances"),
               ("teqo", "Company", "CY"): fig(3, -25237.0, "Total equity attributable to owners"),
               ("teq", "Company", "CY"): fig(4, -25237.0, "Total equity")}
    rows = views._report_rows(family, concepts, figures, set(), {8: printed.printed_rows(face)})
    assert [(r["label"], r["concept_uuid"], [f["field_label"] for f in r["other_fields"]]) for r in rows] == [
        ("Cash and bank balances", "cash", ["Balances with banks"]),
        ("Total equity", "teq", ["Total equity attributable to owners"])]


def test_a_line_filling_several_fields_is_shown_by_the_one_whose_amount_it_prints_then_the_most_specific():
    """Live runs, 1 December 2026: a note line was shown by its total, and a movement row by a field holding
    a 1-unit rounding gap the line does not print."""
    page = {"kind": "statement", "blocks": [{"type": "table", "html": (
        "<table><tr><td>Amount due from a related corporation</td><td>15,814,603</td></tr>"
        "<tr><td>At 30 June 2025</td><td>670,144</td></tr></table>")}]}
    family = SimpleNamespace(level="company", entity_scopes=["Company"], periods=["CY"])
    concepts = {"rel": _concept("rel", "Trade receivables due from related parties"),
                "ttr": _concept("ttr", "Total trade and other receivables", total=True),
                "oppe": _concept("oppe", "Other property, plant and equipment"),
                "ppe": _concept("ppe", "Plant and equipment")}
    fig = lambda fid, value, label, amount: {**_figure(fid, value, ""), "lines": [_line(label, amount, 18)]}
    figures = {("ttr", "Company", "CY"): fig(1, 15814603.0, "Amount due from a related corporation", 15814603.0),
               ("rel", "Company", "CY"): fig(2, 15814603.0, "Amount due from a related corporation", 15814603.0),
               ("oppe", "Company", "CY"): fig(3, 1.0, "At 30 June 2025", 1.0),
               ("ppe", "Company", "CY"): fig(4, 670144.0, "At 30 June 2025", 670144.0)}
    rows = views._report_rows(family, concepts, figures, set(), {18: printed.printed_rows(page)})
    # The gap of 1 is a different amount: it stays a row of its own rather than being hidden.
    assert [(r["concept_uuid"], [f["concept_uuid"] for f in r["other_fields"]]) for r in rows] == [
        ("rel", ["ttr"]), ("ppe", []), ("oppe", [])]


def test_a_field_adding_up_several_printed_lines_shows_each_line_s_own_amount():
    page = {"kind": "statement", "blocks": [{"type": "table", "html": (
        "<table><tr><td>Depreciation of plant and equipment</td><td>2,300</td></tr>"
        "<tr><td>Depreciation of right-of-use assets</td><td>1,526</td></tr></table>")}]}
    family = SimpleNamespace(level="company", entity_scopes=["Company"], periods=["CY"])
    concepts = {"dep": _concept("dep", "Depreciation and amortisation")}
    figure = {**_figure(1, 3826.0, ""), "lines": [_line("Depreciation of plant and equipment", 2300.0, 11),
                                                  _line("Depreciation of right-of-use assets", 1526.0, 11)]}
    rows = views._report_rows(family, concepts, {("dep", "Company", "CY"): figure}, set(),
                              {11: printed.printed_rows(page)})
    assert [(r["label"], r["cells"]["Company:CY"]["part"], r["cells"]["Company:CY"]["value"]) for r in rows] == [
        ("Depreciation of plant and equipment", 2300.0, 3826.0),
        ("Depreciation of right-of-use assets", 1526.0, 3826.0)]


def test_an_equity_grid_row_is_named_by_the_words_its_labels_share():
    assert views._grid_row_label([("At 1 April 2024, share capital", "Issued capital"),
                                  ("At 1 April 2024, accumulated losses", "Retained earnings")],
                                 "Balance at beginning") == "At 1 April 2024"
    assert views._grid_row_label([("Profit, share capital", "Issued capital"),
                                  ("Loss for the year, accumulated losses", "Retained earnings")],
                                 "Profit (loss)") == "Profit (loss)"
    assert views._grid_row_label([("Dividends paid", "Retained earnings")], "Dividends") == "Dividends paid"
    # Codex review: one label carrying its column's name loses it too; words that are not the column stay.
    assert views._grid_row_label([("Dividends paid, retained earnings", "Retained earnings")],
                                 "Dividends") == "Dividends paid"
    assert views._grid_row_label([("Shares issued, net of costs", "Issued capital")], "Issue") == \
        "Shares issued, net of costs"
    assert views._grid_row_label([], "Dividends") is None


def _grid_row(n, label, field, cells):
    cell = lambda v: {"value": v, "concept_uuid": field, "figure_id": 1, "stated": None, "lines_sum": None,
                      "certainty": "sure", "edited": False}
    return {"row": n, "page": 8, "printed_label": label, "field_label": field, "concept_uuid": None,
            "cells": {k: cell(v) for k, v in cells.items()}, "status": None}


def test_rows_saved_from_one_line_show_once_unless_that_hides_an_amount():
    """Live run, 1 December 2026: "Profit and total comprehensive income" filled profit, other comprehensive
    income (nil) and the total, and showed three times. Codex review: a merge must never hide a figure."""
    rows = [_grid_row(11, "Profit and total comprehensive income", "Profit (loss)", {"C": 44.0, "T": 44.0}),
            _grid_row(12, "Profit and total comprehensive income", "Other comprehensive income", {"C": 0.0}),
            _grid_row(13, "Profit and total comprehensive income", "Total comprehensive income", {"C": 44.0})]
    out = views._one_row_per_line(rows, set())
    assert [(r["field_label"], [f["field_label"] for f in r["other_fields"]]) for r in out] == [
        ("Profit (loss)", ["Other comprehensive income", "Total comprehensive income"])]
    # Codex review: each merged field keeps its own field per column, so its comments are found.
    assert out[0]["other_fields"][1]["places"] == {"C": "Total comprehensive income"}
    # Different amounts under the same words (a restated opening balance) stay rows of their own.
    out = views._one_row_per_line([_grid_row(6, "At 1 January 2025", "Opening", {"C": 750.0}),
                                   _grid_row(7, "At 1 January 2025", "Opening, restated", {"C": 800.0})], set())
    assert [r["cells"]["C"]["value"] for r in out] == [750.0, 800.0]
    # A field holding only last year's amount fills the shown row's blank column, not dropped.
    out = views._one_row_per_line([_grid_row(1, "Cash", "A", {"CY": 100.0, "PY": None}),
                                   _grid_row(1, "Cash", "B", {"PY": 90.0})], set())
    assert [(r["cells"]["CY"]["value"], r["cells"]["PY"]["value"], r["cells"]["PY"]["concept_uuid"],
             r["cells"]["PY"]["field_label"]) for r in out] == [(100.0, 90.0, "B", "B")]


def test_a_combined_line_shows_the_field_once_a_person_corrects_it():
    page = {"kind": "statement", "blocks": [{"type": "table", "html": (
        "<table><tr><td>Depreciation of plant and equipment</td><td>2,300</td></tr>"
        "<tr><td>Depreciation of right-of-use assets</td><td>1,526</td></tr></table>")}]}
    family = SimpleNamespace(level="company", entity_scope=["Company"], entity_scopes=["Company"], periods=["CY"])
    concepts = {"dep": _concept("dep", "Depreciation and amortisation")}
    figure = {**_figure(1, 4000.0, ""), "person_edited": 1,
              "lines": [_line("Depreciation of plant and equipment", 2300.0, 11),
                        _line("Depreciation of right-of-use assets", 1526.0, 11)]}
    rows = views._report_rows(family, concepts, {("dep", "Company", "CY"): figure}, set(),
                              {11: printed.printed_rows(page)})
    assert {r["cells"]["Company:CY"]["part"] for r in rows} == {None}


def test_a_year_saved_on_one_of_two_printed_lines_is_not_repeated_on_the_other():
    """PR review: last year saved on the first depreciation line only showed its figure on the second too."""
    page = {"kind": "statement", "blocks": [{"type": "table", "html": (
        "<table><tr><td>Depreciation of plant and equipment</td><td>2,300</td><td>2,000</td></tr>"
        "<tr><td>Depreciation of right-of-use assets</td><td>1,526</td><td>-</td></tr></table>")}]}
    family = SimpleNamespace(level="company", entity_scopes=["Company"], periods=["CY", "PY"])
    concepts = {"dep": _concept("dep", "Depreciation and amortisation")}
    cy = {**_figure(1, 3826.0, ""), "lines": [_line("Depreciation of plant and equipment", 2300.0, 11),
                                              _line("Depreciation of right-of-use assets", 1526.0, 11)]}
    py = {**_figure(2, 2000.0, ""), "lines": [_line("Depreciation of plant and equipment", 2000.0, 11)]}
    rows = views._report_rows(family, concepts, {("dep", "Company", "CY"): cy, ("dep", "Company", "PY"): py},
                              set(), {11: printed.printed_rows(page)})
    assert [(r["label"], views._shown(r["cells"]["Company:CY"]), r["cells"]["Company:PY"]["value"]) for r in rows] == [
        ("Depreciation of plant and equipment", 2300.0, 2000.0),
        ("Depreciation of right-of-use assets", 1526.0, None)]
