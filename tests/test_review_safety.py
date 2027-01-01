"""What the live run of 29 December 2026 showed a person could miss: a line whose note splits it, words printed
before the first note, printed lines with no figure, and Accept all with no way back. No network."""
from __future__ import annotations

import time
from types import SimpleNamespace

from app import db
from app.extraction import feedback, splits
from app.extraction.state import FiguresDeps
from app.figures import printed_only, store, views
from app.figures.store import FigureWrite, Line
from app.notes import source
from app.reading import content, printed
from tests.test_as_printed_order import _concept, _figure
from tests.test_extraction_job import signed_in  # noqa: F401 - the fixture
from tests.test_review_comments import reviewed_run, save


def _page(kind, title, *blocks):
    return {"kind": kind, "title": title, "blocks": list(blocks)}


def _table(*rows):
    return {"type": "table", "html": "<table>" + "".join(
        "<tr>" + "".join(f"<td>{c}</td>" for c in row) + "</tr>" for row in rows) + "</table>"}


def _heading(text):
    return {"type": "heading", "text": text, "level": 1}


def _text(text):
    return {"type": "paragraph", "text": text}


# The lines a statement prints ---------------------------------------------------

FACE = _page("statement", "Statement of financial position", _table(
    ["", "Note", "2025", "2024"], ["Assets", "", "", ""], ["Equipment", "3", "480,121", "912,304"],
    ["Trade and other receivables", "6", "52,416,903", "47,208,115"], ["Change in payables", "", "(827)", "-"],
    ["Total assets", "", "52,896,197", "48,120,419"]))


def _face_rows(own=(6,), shared=None, face=FACE, last_year=True):
    family = SimpleNamespace(level="company", entity_scopes=["Company"], periods=["CY", "PY"])
    concepts = {"eq": _concept("eq", "Office equipment"), "ta": _concept("ta", "Total assets", total=True)}
    figures = {("eq", "Company", "CY"): _figure(1, 480121.0, "Equipment", page=6),
               ("eq", "Company", "PY"): _figure(2, 912304.0, "Equipment", page=6),
               ("ta", "Company", "CY"): _figure(3, 52896197.0, "Total assets", page=6)}
    if not last_year:   # a starting workbook's last year has no printed lines behind it
        del figures[("eq", "Company", "PY")]
    return views._report_rows(family, concepts, figures, set(), {6: printed.printed_rows(face)}, list(own), shared)


def test_a_printed_line_no_figure_stands_for_is_shown_in_its_place_as_printed_and_not_editable():
    rows = [r for r in _face_rows() if r["kind"] != "heading"]
    assert [r["label"] for r in rows] == ["Equipment", "Trade and other receivables", "Change in payables",
                                          "Total assets"]
    receivables, payables = rows[1], rows[2]
    assert receivables["printed_only"] and "printed_only" not in rows[0]
    assert [c["value"] for c in receivables["cells"].values()] == [52416903.0, 47208115.0]
    assert payables["cells"]["Company:CY"]["value"] == -827.0   # the sign the page prints
    assert not any(c["writable"] or c["agent_writable"] for c in receivables["cells"].values())


def _named(rows):
    return [r["label"] for r in rows if r["kind"] != "heading"]


def _amounts(rows, label):
    return [c["value"] for c in next(r for r in rows if r["label"] == label)["cells"].values()]


def test_on_a_shared_page_the_lines_beyond_a_statements_own_go_to_the_one_printed_there():
    face = _page("statement", "Profit or loss", _table(
        ["", "Note", "2025", "2024"], ["Revenue", "", "900", "800"], *[r.split("|") for r in (
            "Equipment|3|480,121|912,304", "Gross profit||77|66", "Total assets||52,896,197|48,120,419",
            "Item of the next statement||5|4")]))
    every = ["Revenue", "Equipment", "Gross profit", "Total assets", "Item of the next statement"]
    assert _named(_face_rows(face=face)) == every
    assert _named(_face_rows(face=face, shared={6: (False, True)})) == every[:-1]   # the first of the two
    assert _named(_face_rows(face=face, shared={6: (True, False)})) == every[1:]    # the second
    assert "Revenue" not in _named(_face_rows(face=face, own=()))


def test_an_added_line_is_never_shown_under_the_wrong_year():
    rows = _face_rows(last_year=False)   # only this year's amounts say where the columns are
    assert _amounts(rows, "Trade and other receivables") == [52416903.0, 47208115.0]
    # A second table laid out without a note column, and one whose years nothing tells.
    second = {**FACE, "blocks": [*FACE["blocks"], _table(["", "2025", "2024"], ["Share capital", "100", "90"]),
                                 _table(["", "2025"], ["Lease payments", "33"])]}
    rows = _face_rows(face=second)
    assert _amounts(rows, "Share capital") == [100.0, 90.0]
    assert "Lease payments" not in _named(rows)


def test_a_closing_balance_the_year_did_not_move_is_not_named_after_the_opening_one():
    rows = {8: printed.printed_rows(_page("statement", "Changes in equity", _table(
        ["", "Share capital", "Total"], ["At 1 January 2025", "100", "100"], ["At 31 December 2025", "100", "100"])))}
    assert printed_only.grid_row(rows, [8], [100.0, 100.0], None)[1].label == "At 1 January 2025"
    assert printed_only.grid_row(rows, [8], [100.0, 100.0], None, after=(8, 0))[1].label == "At 31 December 2025"


def _columns_of(*tables, saved=(10.0, 20.0)):
    """What each table's last row shows, when only the first table's first row has saved figures."""
    rows = printed.printed_rows(_page("statement", "Assets", *tables))
    matches = [(6, rows[0], key, amount) for key, amount in zip(("CY", "PY"), saved)]
    layout = printed_only.table_columns({6: rows}, matches, ["CY", "PY"])
    return {row.label: printed_only.amounts(row, layout.get((6, row.table), {})) for row in rows}


def test_group_amounts_are_never_shown_under_the_company_when_a_table_swaps_them():
    keys, saved = ["Group:CY", "Group:PY", "Company:CY", "Company:PY"], (10.0, 20.0, 30.0, 40.0)

    def table(head, label, *amounts):
        return {"type": "table", "html": f"<table>{head}<tr><td>{label}</td>"
                + "".join(f"<td>{a}</td>" for a in amounts) + "</tr></table>"}

    def heads(*whose):
        merged = "".join(f'<th colspan="2">{w}</th>' for w in whose)
        return f"<tr><th></th>{merged}</tr><tr><th></th>" + "<th>2025</th><th>2024</th>" * 2 + "</tr>"

    def loans(head):
        rows = printed.printed_rows(_page("statement", "Assets", table(heads("The Group", "The Company"), "Cash", *saved),
                                          table(head, "Loans", 1, 2, 3, 4)))
        layout = printed_only.table_columns({6: rows}, [(6, rows[0], k, a) for k, a in zip(keys, saved)], keys)
        return printed_only.amounts(rows[1], layout[6, 1])

    same = dict(zip(keys, (1.0, 2.0, 3.0, 4.0)))
    assert loans(heads("The Group", "The Company")) == same
    assert loans("<tr><th></th><th>Group 2025</th><th>Group 2024</th><th>Company 2025</th><th>Company 2024</th></tr>") == same
    assert loans(heads("The Company", "The Group")) == {}
    assert loans(heads()) == {} == loans("")   # nothing says whose the amounts are


def test_a_table_of_huge_merged_cells_is_placed_without_counting_every_position():
    """Position by position, this small table took the server a minute on every opening of the statement."""
    row = "<tr>" + '<td rowspan="100" colspan="100">1</td>' * 100 + "</tr>"
    started = time.monotonic()
    placed = content.table_cells({"type": "table", "html": "<table>" + row * 20 + "</table>"})
    assert time.monotonic() - started < 5
    assert [cells[0][0] for cells in placed[:3]] == [0, 10_000, 20_000] and placed[0][1] == (100, "1")


def test_merged_cells_and_reversed_headings_never_move_an_amount_to_the_other_year():
    merged = {"type": "table", "html": "<table><tr><th></th><th>Note</th><th>2025</th><th>2024</th></tr>"
              "<tr><td>Cash</td><td>3</td><td>10</td><td>20</td></tr>"
              '<tr><td colspan="2">Total</td><td>30</td><td>40</td></tr></table>'}
    assert _columns_of(merged)["Total"] == {"CY": 30.0, "PY": 40.0}
    first = _table(["", "2025", "2024"], ["Cash", "10", "20"])
    assert _columns_of(first, _table(["", "2025", "2024"], ["Loans", "7", "8"]))["Loans"] == {"CY": 7.0, "PY": 8.0}
    assert _columns_of(first, _table(["", "2024", "2025"], ["Loans", "8", "7"]))["Loans"] == {}
    # Both years saved with one amount that the row prints once: it does not say which column is which.
    assert _columns_of(_table(["", "2025", "2024"], ["Cash", "10", "20"]), saved=(10.0, 10.0))["Cash"] == {}


def test_a_printed_line_with_only_dashes_is_shown():
    face = {**FACE, "blocks": [*FACE["blocks"], _table(["", "2025", "2024"], ["Tax expense", "-", "-"])]}
    assert _amounts(_face_rows(face=face), "Tax expense") == [0.0, 0.0]


# A line its note splits -----------------------------------------------------------

NOTE = _page("notes", "Notes to the financial statements", _heading("3. Equipment"), _table(
    ["", "Office equipment", "Renovation", "Total"], ["Carrying amounts", "", "", ""],
    ["At 31 December 2021", "1", "480,120", "480,121"]))


def _split(value, lines, fid="s29", rows=None):
    field = SimpleNamespace(id="s29", kind=feedback.LINE, name="Office equipment", parent="s1", face_label="")
    face = SimpleNamespace(id="s1", kind=feedback.TOTAL, name="Equipment", parent="", face_label="Equipment")
    outline = SimpleNamespace(fields={"s29": field, "s1": face})
    rows = rows or [(14, row) for row in printed.printed_rows(NOTE)]
    write = FigureWrite("u", "CY", "Company", value, lines)
    found = splits.find(outline, fid, write, rows)
    return found and splits.point(outline, fid, write, found)


def test_saving_a_line_whole_names_the_note_that_splits_it():
    said = _split(480121.0, [Line("Equipment", 6, 480121.0)])
    assert "page 14" in said and "Office equipment 1 + Renovation 480,120" in said and "'Equipment'" in said
    assert _split(480120.0, [Line("Renovation", 14, 480120.0)]) is None                    # already a part
    assert _split(480121.0, [Line("A", 14, 1.0), Line("B", 14, 480120.0)]) is None         # already its parts


def _cash(*rows, label="Cash and bank balances", value=10000.0):
    """The split of a line saved whole as 'Other cash', beside a template line for cash in hand."""
    line = lambda i, name: SimpleNamespace(id=i, kind=feedback.LINE, name=name, parent="s1", face_label="")  # noqa: E731
    outline = SimpleNamespace(fields={"s1": SimpleNamespace(id="s1", kind=feedback.TOTAL, name="Cash", parent="",
                                                            face_label="Cash"),
                                      "s2": line("s2", "Cash in hand"), "s3": line("s3", "Other cash")})
    note = _page("notes", "Notes", _heading("7. Cash"), _table(["", "2025", "2024"], *rows))
    return splits.find(outline, "s3", FigureWrite("u", "CY", "Company", value, [Line(label, 6, value)]),
                       [(14, row) for row in printed.printed_rows(note)])


def test_parts_listed_down_the_page_are_seen_when_the_template_has_a_line_for_one():
    found = _cash(["Cash in hand", "500", "400"], ["Cash at bank", "9,500", "8,600"], ["", "10,000", "9,000"])
    assert found.parts == "2025, Cash in hand 500 + Cash at bank 9,500" and found.fields == "s2 Cash in hand"
    # An ageing table and a movement add up the same way, but nothing in the template is named for their rows.
    assert _cash(["Not past due", "500", "400"], ["Past due", "9,500", "8,600"], ["", "10,000", "9,000"]) is None
    assert _cash(["At 1 July", "500", "400"], ["Additions", "9,500", "100"], ["At 30 June", "10,000", "500"]) is None
    # The line itself, before an allowance, is not a part of itself.
    assert _cash(["Cash in hand", "10,500", ""], ["Allowance", "(500)", ""], ["", "10,000", ""],
                 label="Cash in hand") is None


def test_a_breakdown_headed_with_the_other_entity_or_another_year_is_not_this_amounts():
    line = lambda i, name: SimpleNamespace(id=i, kind=feedback.LINE, name=name, parent="s1", face_label="")  # noqa: E731
    outline = SimpleNamespace(fields={"s1": SimpleNamespace(id="s1", kind=feedback.TOTAL, name="Cash", parent="",
                                                            face_label="Cash"),
                                      "s2": line("s2", "Cash in hand"), "s3": line("s3", "Other cash")})

    def split(entity, period, *blocks):
        write = FigureWrite("u", period, entity, 1200.0, [Line("Cash", 6, 1200.0)])
        rows = [(14, row) for row in printed.printed_rows(_page("notes", "Notes", *blocks))]
        return splits.find(outline, "s3", write, rows, 2025) is not None

    down = [["Cash in hand", "200", "1,200"], ["Cash at bank", "1,000", "-"], ["Total", "1,200", "1,200"]]
    across = ["", "Cash in hand", "Cash at bank", "Total"]
    assert split("Group", "CY", _table(["", "Group", "Company"], *down))
    assert not split("Company", "CY", _table(["", "Group", "Company"], *down))
    assert split("Company", "CY", _table(["", "2025", "2024"], *down))
    assert not split("Company", "PY", _table(["", "2025", "2024"], *down))
    # A heading merged over two years stands for both of its columns.
    merged = {"type": "table", "html": (
        "<table><tr><th></th><th colspan='2'>The Group</th><th colspan='2'>The Company</th></tr>"
        "<tr><th></th><th>2025</th><th>2024</th><th>2025</th><th>2024</th></tr>"
        "<tr><td>Cash in hand</td><td>5</td><td>200</td><td>5</td><td>1,200</td></tr>"
        "<tr><td>Cash at bank</td><td>4</td><td>1,000</td><td>4</td><td>-</td></tr>"
        "<tr><td>Total</td><td>9</td><td>1,200</td><td>9</td><td>1,200</td></tr></table>")}
    assert split("Group", "PY", merged) and not split("Company", "PY", merged) and not split("Group", "CY", merged)
    # Said above the table, or at the start of its heading row, it holds through the headings inside the table.
    dated = [["Carrying amount", "", "", ""], ["At 31 December 2025", "200", "1,000", "1,200"]]
    for blocks in ([_heading("The Group"), _table(across, *dated)], [_table(["Group", *across[1:]], *dated)]):
        assert split("Group", "CY", *blocks) and not split("Company", "CY", *blocks)
        assert not split("Group", "PY", *blocks)
    for said in ("(a) The Group", "Group 31 December 2025 RM", "The Group - 31.12.2025"):
        assert split("Group", "CY", _heading(said), _table(across, ["Total", "200", "1,000", "1,200"]))
        assert not split("Company", "CY", _heading(said), _table(across, ["Total", "200", "1,000", "1,200"]))
    # Plain text between two tables says so too, and a heading row that lacks its first cell says nothing.
    other = _table(across, ["Total", "300", "1,000", "1,300"])
    assert split("Company", "CY", _heading("The Group"), other, _text("The Company"),
                 _table(across, ["Total", "200", "1,000", "1,200"]))
    assert split("Group", "PY", {**merged, "html": merged["html"].replace("<tr><th></th><th colspan", "<tr><th colspan")})
    # A second heading inside the table starts another year, whose rows are its own.
    halves = _table(["", "2025"], ["Cash in hand", "700"], ["", "2024"], *(r[:2] for r in down))
    assert split("Company", "PY", halves) and not split("Company", "CY", halves)
    # An opening balance at 1 January is last year's, and last year may have ended two calendar years ago.
    for label, period in (("At 1 January 2025", "PY"), ("At 1.1.2025", "PY"), ("At 31 December 2023", "PY"),
                          ("Balance at 31 December 2025", "CY")):
        assert split("Company", period, _table(across, [label, "200", "1,000", "1,200"]))
        assert not split("Company", "CY" if period == "PY" else "PY", _table(across, [label, "200", "1,000", "1,200"]))
    # A row can say whose it is as well.
    both = _table(across, ["Group 2025", "200", "1,000", "1,200"], ["Company 2025", "-", "1,200", "1,200"])
    assert split("Group", "CY", both) and not split("Company", "CY", both)
    # That has the last word over a heading above the table, and none over a column's own heading.
    under = [_text("The Company"), _table(across, ["Group 2025", "200", "1,000", "1,200"])]
    assert split("Group", "CY", *under) and not split("Company", "CY", *under)
    # A year in a heading that says more is not the amounts' year.
    maturing = ["", "Cash in hand", "Deposits maturing 2027", "Total"]
    assert split("Company", "CY", _table(maturing, ["At 31 December 2025", "200", "1,000", "1,200"]))
    running = _heading("Notes to the financial statements - 31 December 2025")
    assert split("Company", "PY", running, _table(across, ["Total", "200", "1,000", "1,200"]))
    # "Group companies" is a kind of balance, and a heading for both is for each.
    assert split("Company", "CY", _table(["", "Group companies", "Cash in hand", "Total"], ["2025", "200", "1,000", "1,200"]))
    assert split("Company", "CY", _heading("Group and Company"), _table(across, *dated))


def test_words_that_only_join_a_heading_together_name_no_line():
    line = lambda i, name: SimpleNamespace(id=i, kind=feedback.LINE, name=name, parent="s1", face_label="")  # noqa: E731
    outline = SimpleNamespace(fields={"s1": SimpleNamespace(id="s1", kind=feedback.TOTAL, name="Receivables", parent="",
                                                            face_label="Receivables"),
                                      "s2": line("s2", "Amount due from a director"), "s3": line("s3", "Balances less than a year")})
    def split(*heads):
        note = _page("notes", "x", _table(["", *heads, "Total"], ["2025", "150", "50", "200"]))
        return splits.find(outline, "s3", FigureWrite("u", "CY", "Company", 200.0, [Line("Debtors", 6, 200.0)]),
                           [(14, row) for row in printed.printed_rows(note)])
    assert split("Transferred from stage 1", "Less: allowance for the year") is None
    assert split("Directors", "Staff").fields == "s2 Amount due from a director"


def test_column_headings_under_a_merged_first_cell_are_all_read():
    page = _page("notes", "x", {"type": "table", "html": (
        "<table><tr><th rowspan='2'></th><th colspan='3'>Carrying amounts</th></tr>"
        "<tr><th>Machinery</th><th>Office equipment</th><th>Total</th></tr>"
        "<tr><td>At 31 December 2021</td><td>1.200</td><td>300</td><td>1,500</td></tr></table>")})
    [row] = printed.printed_rows(page, restore_commas=True)
    assert dict(row.columns) == {1: "Carrying amounts Machinery", 2: "Office equipment", 3: "Total"}
    assert row.amounts == (1200, 300, 1500)


def test_a_comma_the_scan_shows_as_a_full_stop_is_restored_only_where_the_split_check_asks():
    page = _page("notes", "x", _table(
        ["", "Office equipment", "Renovation", "Total"], ["At 31 December 2020", "1", "1,204,299", "1,204,300"],
        ["At 31 December 2021", "1", "480.120", "480.121"], ["At 1 July", "(1.310.702)", "0.125", "4.5"]))
    rows = printed.printed_rows(page, restore_commas=True)
    assert rows[1].amounts == (1, 480120, 480121) and rows[2].amounts == (1310702, 0.125, 4.5)
    rates = _page("notes", "x", _table(["", "2025"], ["US Dollar", "4.475"]))
    assert printed.printed_rows(rates, restore_commas=True)[0].amounts == (4.475,)   # no thousands comma beside it
    # Everything else reads the page as it is: earnings per share of 1.250 is not 1,250.
    income = _page("statement", "x", _table(["", "2025"], ["Revenue", "1,204,300"], ["Basic earnings per share (sen)", "1.250"]))
    assert printed.printed_rows(income)[1].amounts == (1.25,)


def test_amounts_that_add_up_without_being_parts_are_not_a_split():
    for heads, cells in ((["", "Gross", "Loss allowance", "Net"], ["2025", "480,221", "(100)", "480,121"]),
                         (["", "Within 1 year", "1 to 5 years", "Total"], ["2025", "1", "480,120", "480,121"]),
                         (["", "Opening", "Cash flows", "Closing"], ["2025", "1", "480,120", "480,121"]),
                         (["", "Group", "Company"], ["2025", "1", "480,120", "480,121"])):
        rows = [(14, row) for row in printed.printed_rows(_page("notes", "x", _table(heads, cells)))]
        assert _split(480121.0, [Line("Equipment", 6, 480121.0)], rows=rows) is None


def test_a_split_adds_up_with_the_signs_the_note_prints():
    def said(net):
        note = _page("notes", "x", _table(["", "Office equipment", "Write-back", "Net"], ["2025", "150", "(50)", net]))
        return _split(float(net), [Line("Equipment", 6, float(net))], rows=[(14, r) for r in printed.printed_rows(note)])
    assert said("100") is not None and said("200") is None


def test_only_the_tables_of_the_note_a_line_cites_can_split_it():
    face = _page("statement", "Assets", _table(["", "Note", "2025"], ["Equipment", "3", "480,121"],
                                               ["Deposits", "4(a)", "100"], ["Loans", "", "100"]))
    # Note 5 prints an amount equal to the deposits of note 4, on the same page.
    shared = _page("notes", "Notes", _heading("4. Deposits"), _table(["", "2025"], ["Deposits", "100"]),
                   _heading("5. Commitments"), _table(["", "Office", "Vehicles", "Total"], ["2025", "40", "60", "100"]))
    notes = [{"number": n, "title": t, "first_page": p, "last_page": p} for n, t, p in (
        ("3", "Equipment", 14), ("4", "Deposits", 15), ("5", "Commitments", 15))]
    line = SimpleNamespace(id="s29", kind=feedback.LINE, name="Office equipment", parent="s1", face_label="")
    total = SimpleNamespace(id="s1", kind=feedback.TOTAL, name="Assets", parent="", face_label="Assets")
    deps = FiguresDeps(run_id=1, pdf_path="", page_count=15, contents={6: face, 14: NOTE, 15: shared}, family=None,
                       outline=SimpleNamespace(fields={"s29": line, "s1": total}), statement_pages=[6], notes=notes)

    def said(label, value):
        write = FigureWrite("u", "CY", "Company", value, [Line(label, 6, value)])
        return splits.after_save(deps, [("s29", "CY", write)], {("s29", "CY")})

    assert "Office equipment 1 + Renovation 480,120" in said("Equipment", 480121.0)[0][1]
    assert said("Deposits", 100.0) == [] == said("Loans", 100.0)
    assert {row.label for _page_no, row in deps.note_rows("4(a), 5")} == {"Deposits", "2025"}
    # Rows of two notes on one page are never added up together, though one line cites both.
    assert len({row.table for _page_no, row in deps.note_rows("4, 5")}) == 2


# The words before the first note ---------------------------------------------------

def test_words_printed_before_the_first_note_lead_the_notes_list_without_the_page_title():
    title = "Notes to the financial statements"
    contents = {11: _page("notes", title, _heading(title), _text("The Company is incorporated in Malaysia."),
                          _text("It is a service centre."), _heading("1. Basis of preparation"), _text("MFRS.")),
                12: _page("notes", title, _heading("2. Equipment"), _text("Cost."))}
    notes = [{"number": "1", "title": "Basis of preparation", "first_page": 11, "last_page": 11},
             {"number": "2", "title": "Equipment", "first_page": 12, "last_page": 12}]
    listed = source.with_opening(contents, notes)
    assert [n["title"] for n in listed] == [source.OPENING_TITLE, "Basis of preparation", "Equipment"]
    spans = source.note_spans(contents, listed, 12)
    assert [b.id for b in spans[0]] == ["p11b1", "p11b2"] and spans[1][0].id == "p11b3"
    contents[11]["blocks"] = [_heading(title), *contents[11]["blocks"][3:]]
    assert source.with_opening(contents, notes) == notes   # nothing but the page's title stands before note 1


def test_the_opening_words_leave_out_letterhead_and_never_take_a_listed_notes_text():
    title = "Notes to the financial statements"
    page = _page("notes", title, _text("(Registration No. 1) (Incorporated in Malaysia)"), _heading(title),
                 _text("The Company makes chairs."), _heading("1. Basis of preparation"), _text("MFRS."),
                 _heading("2. Equipment"), _text("Cost."))
    notes = [{"number": "1", "title": "Basis of preparation", "first_page": 11, "last_page": 11},
             {"number": "2", "title": "Equipment", "first_page": 11, "last_page": 11}]
    listed = source.with_opening({11: page}, notes)
    assert [b.id for b in source.note_spans({11: page}, listed, 11)[0]] == ["p11b2"]
    lost = {**page, "blocks": [b for b in page["blocks"] if b.get("text") != "1. Basis of preparation"]}
    assert source.with_opening({11: lost}, notes) == notes   # the words may be note 1's own


def test_a_table_before_the_first_note_is_kept_on_a_page_with_no_title():
    page = _page("notes", "", {"type": "paragraph", "text": "The Company is a private limited company."},
                 _table(["Registered office", "Penang"]), _heading("1. Basis of preparation"))
    notes = [{"number": "1", "title": "Basis of preparation", "first_page": 11, "last_page": 11}]
    assert source.with_opening({11: page}, notes)[0]["opening"] == (11, 0)


# Accept all -------------------------------------------------------------------------

def test_accept_all_settles_only_the_lines_shown_and_undo_brings_them_back(signed_in):
    run_id = reviewed_run(signed_in)
    save(run_id, "FP-s28", "CY", 1200, "Machinery", reason="No split on the face.")
    url = f"/api/runs/{run_id}/needs-you"

    def alike():
        return next((i for i in signed_in.get(url).json()["items"] if i["kind"] == "alike"), None)

    line = alike()["lines"][0]
    assert line["reason"] == "No split on the face."
    stale = {i: r + 1 for i, r in line["revisions"].items()}
    for unseen in ({}, stale):   # a line that joined the list, and one that changed, since the person looked
        body = signed_in.post(f"{url}/alike/accept", json={"seen": unseen}).json()
        assert body["accepted"] == {} and alike() is not None

    accepted = list(signed_in.post(f"{url}/alike/accept", json={"seen": line["revisions"]}).json()["accepted"].values())
    assert len(accepted) == 1 and alike() is None
    assert signed_in.post(f"{url}/alike/undo", json={"accepted": accepted}).status_code == 200
    assert alike()["lines"][0]["figure_id"] == line["figure_id"]
    with db.connect() as conn:
        actions = [r["action"] for r in conn.execute(
            "SELECT action FROM figure_history WHERE run_id = ? AND figure_id = ? ORDER BY id",
            (run_id, line["figure_id"]))]
        other = conn.execute("SELECT MIN(id) FROM figure_history WHERE run_id = ?", (run_id,)).fetchone()[0]
    assert len(actions) >= 3 and "confirm" in actions   # nothing is erased from the history
    assert signed_in.post(f"{url}/alike/undo", json={"accepted": [other]}).status_code == 422


def test_a_line_whose_years_were_filed_for_different_reasons_shows_both(signed_in):
    run_id = reviewed_run(signed_in)
    save(run_id, "FP-s28", "CY", 1200, "Machinery", reason="No split on the face.")
    save(run_id, "FP-s28", "PY", 1000, "Machinery", reason="Restated last year.")
    line = signed_in.get(f"/api/runs/{run_id}/needs-you").json()["items"][-1]["lines"][0]
    assert line["reason"] == "No split on the face. Restated last year." and len(line["revisions"]) == 2


def test_accept_all_takes_a_line_whole_and_undo_never_reverses_a_later_confirmation(signed_in):
    run_id = reviewed_run(signed_in)
    save(run_id, "FP-s28", "CY", 1200, "Machinery")
    save(run_id, "FP-s28", "PY", 1000, "Machinery")
    url = f"/api/runs/{run_id}/needs-you"
    seen = signed_in.get(url).json()["items"][-1]["lines"][0]["revisions"]
    one_year = dict(list(seen.items())[:1])
    assert signed_in.post(f"{url}/alike/accept", json={"seen": one_year}).json()["accepted"] == {}
    accepted = signed_in.post(f"{url}/alike/accept", json={"seen": seen}).json()["accepted"]
    assert len(accepted) == 2
    with db.connect() as conn:
        store.confirm_figure(conn, run_id, int(list(accepted)[-1]), store.Actor("person", "second@example.com"))
    assert signed_in.post(f"{url}/alike/undo", json={"accepted": list(accepted.values())}).status_code in (409, 422)
    assert not [i for i in signed_in.get(url).json()["items"] if i["kind"] == "alike"]   # nothing came back


def test_accept_all_leaves_a_line_whose_other_year_left_the_list_since(signed_in):
    run_id = reviewed_run(signed_in)
    url = f"/api/runs/{run_id}/needs-you"
    for change in ("cleared", "unsure"):
        save(run_id, "FP-s28", "CY", 1200, "Machinery")
        last_year = save(run_id, "FP-s28", "PY", 1000, "Machinery")["id"]
        seen = signed_in.get(url).json()["items"][-1]["lines"][0]["revisions"]
        assert len(seen) == 2
        if change == "cleared":
            with db.connect() as conn:
                store.clear_figure(conn, run_id, last_year, store.Actor("agent", "figures"))
        else:
            save(run_id, "FP-s28", "PY", 1000, "Machinery", certainty="unsure")
        assert signed_in.post(f"{url}/alike/accept", json={"seen": seen}).json()["accepted"] == {}
