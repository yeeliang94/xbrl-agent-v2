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
