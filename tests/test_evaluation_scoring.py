"""The evaluation kit catches every planted fault, and passes a filing with none."""
import copy

import pytest

from tests.conftest import make_run
from tests.evaluation_helpers import (LAYOUTS, NOTES, RISK, add_note, chosen_cells, db, listed, make_filed_run,
                                      make_pdf, make_workbook, reference)
from evaluation import figures, notes, pdf_text
from evaluation.figures import key_text
from evaluation.text_match import Text, Unit, look_up, words

RECEIVABLES = NOTES[1][3]


_MADE: dict = {}


@pytest.fixture
def filing(tmp_path):
    """(the person's amounts, what the workbook says, the PDF's pages). Built once: every test's catalogue is a
    copy of the same one."""
    if not _MADE:
        with db.connect() as conn:
            cells = chosen_cells(conn)
            make_workbook(conn, tmp_path / "filled.xlsx", cells)
            ref = reference.read(conn, tmp_path / "filled.xlsx")
        # The template works out one more line, this year's profit in the statement of comprehensive income.
        cells |= {k: (c.value, c.workbook_cell) for k, c in ref.figures.cells.items()
                  if c.value and k not in cells and not c.is_formula}
        make_pdf(tmp_path / "source.pdf", ref.company, "31 December 2021", [v for v, _ in cells.values()])
        _MADE["filing"] = (cells, ref, pdf_text.pages(tmp_path / "source.pdf"))
    return copy.deepcopy(_MADE["filing"])


def _statement(ref, name):
    from app.catalog.fields import run_fields
    with db.connect() as conn:
        return {uuid for uuid, f in run_fields(conn, ref.family).items() if f.statement == name}


def _figures(run_id, ref, settled=()):
    with db.connect() as conn:
        return figures.score(conn, run_id, ref, settled)


def _notes(filing, changed, extra=(), settled=None):
    _, ref, pages = filing
    run_id = make_filed_run({}, changed)
    with db.connect() as conn:
        for note in extra:
            add_note(conn, run_id, *note)
        return notes.score(conn, run_id, ref, listed(), notes.prepare(ref, listed(), pages), settled)


def _note(number, scored):
    return next(r for r in scored["rows"] if r["number"] == number)


def _with(number, body=None, field=None):
    out = [list(n) for n in copy.deepcopy(NOTES)]
    for n in out:
        if n[0] == number:
            n[3], n[2] = body or n[3], field or n[2]
    return [tuple(n) for n in out]


# Figures ---------------------------------------------------------------------

def test_a_perfect_filing_scores_full_marks(filing):
    cells, ref, _ = filing
    scored = _figures(make_filed_run(cells), ref)
    assert (scored["recovered"], scored["correct"], scored["wrong"], scored["rows"]) == (1.0, 1.0, 0, [])


def test_a_statement_the_app_missed_counts_as_missed(filing):
    cells, ref, _ = filing
    kept = {k: v for k, v in cells.items() if k[0] not in _statement(ref, "SOCF")}
    scored = _figures(make_filed_run(kept), ref)
    assert scored["statements"]["SOCF"]["recovered"] == 0
    assert scored["recovered"] == round(len(kept) / len(cells), 4)
    # The same when the run never had the statement at all.
    empty = make_run([s for s in LAYOUTS if s[0] != "SOCF"])
    assert _figures(empty, ref)["statements"]["SOCF"]["missing"] == len(cells) - len(kept)


def test_figures_in_another_layout_are_wrong_and_the_right_ones_missing(filing):
    from app.figures import store
    from tests.mtool_fill_helpers import AGENT
    cells, ref, _ = filing
    other = make_run([("SOFP", "OrderOfLiquidity"), *LAYOUTS[1:]])
    with db.connect() as conn:
        from app.catalog import lookup
        from app.catalog.fields import run_fields
        line = next(f for f in run_fields(conn, lookup.run_family(conn, other)).values()
                    if f.statement == "SOFP" and not f.is_total and lookup.concept(conn, f.concept_uuid).writable)
        saved = store.save_figures(conn, other, [store.FigureWrite(line.concept_uuid, "CY", "Company", 500.0,
                                                                   [store.Line("Line", 1, 500.0)])], AGENT)
        assert saved[0]["ok"]
    scored = _figures(other, ref)["statements"]["SOFP"]
    assert (scored["recovered"], scored["correct"], scored["wrong"]) == (0, 0, 1)


def test_an_invented_figure_lowers_what_is_correct_as_submitted(filing):
    cells, ref, _ = filing
    spare = next(k for k in _spare(ref, cells) if k[1] == "CY")
    scored = _figures(make_filed_run({**cells, spare: (77.0, "")}), ref)
    assert scored["recovered"] == 1.0 and scored["correct"] < 1.0
    assert [r["kind"] for r in scored["rows"]] == ["extra"]


def _spare(ref, cells):
    from app.catalog import lookup
    from app.catalog.fields import run_fields
    with db.connect() as conn:
        fields = run_fields(conn, ref.family)
        return [k for k, c in ref.figures.cells.items() if k not in cells and c.value is None and not k[3]
                and not fields[k[0]].is_total and fields[k[0]].statement == "SOFP" and lookup.concept(conn, k[0]).writable]


@pytest.mark.parametrize("change, kind", [(lambda v: -v, "sign_only"), (lambda v: v * 1000, "scale"),
                                          (lambda v: v + 9, "different")])
def test_each_kind_of_wrong_amount_is_named(filing, change, kind):
    cells, ref, _ = filing
    key = next(iter(cells))
    scored = _figures(make_filed_run({**cells, key: (change(cells[key][0]), "")}), ref)
    assert [(r["key"], r["kind"]) for r in scored["rows"]] == [(key_text(key), kind)]


def test_an_amount_in_the_wrong_field_or_year_is_named_and_counted_once(filing):
    cells, ref, _ = filing
    key = next(k for k in cells if k[1] == "CY" and k[0] in _statement(ref, "SOFP"))
    spare = next(k for k in _spare(ref, cells) if k[1] == "CY")
    moved = {**{k: v for k, v in cells.items() if k != key}, spare: cells[key]}
    scored = _figures(make_filed_run(moved), ref)
    assert {(r["key"], r["kind"]) for r in scored["rows"]} == {(key_text(key), "missing"), (key_text(spare), "wrong_field")}
    last = (key[0], "PY", *key[2:])
    swapped = {**cells, key: cells[last], last: cells[key]}
    assert {r["kind"] for r in _figures(make_filed_run(swapped), ref)["rows"]} == {"wrong_year"}


def test_a_wrong_figure_is_flagged_when_for_review_names_it_or_a_failed_check_above_it(filing):
    cells, ref, _ = filing
    key = next(iter(cells))
    run_id = make_filed_run({**cells, key: (cells[key][0] + 9, "")})
    nothing = {"figures": [], "cells": [], "totals": []}
    with db.connect() as conn:
        def unflagged(said):
            return figures.score(conn, run_id, ref, flags=said)["wrong_not_flagged"]
        assert unflagged(nothing) == 1
        figure = conn.execute("SELECT id FROM figures WHERE run_id = ? AND concept_uuid = ? AND period = ?",
                              (run_id, *key[:2])).fetchone()[0]
        assert unflagged({**nothing, "figures": [figure]}) == 0
        total = conn.execute("SELECT parent_uuid FROM concept_edges WHERE child_uuid = ?", (key[0],)).fetchone()[0]
        assert unflagged({**nothing, "totals": [[total, key[1], key[2]]]}) == 0
        assert unflagged({**nothing, "totals": [[total, "PY", key[2]]]}) == 1
        conn.execute("UPDATE figures SET certainty = 'unsure' WHERE id = ?", (figure,))
        assert figure in figures.flags_of(conn, run_id)["figures"]


def test_a_settled_answer_replaces_the_workbooks_and_either_field_means_one_of_them(filing):
    cells, ref, _ = filing
    key = next(k for k in cells if k[1] == "CY" and k[0] in _statement(ref, "SOFP"))
    spare = next(k for k in _spare(ref, cells) if k[1] == "CY")
    a, b, amount = key_text(key), key_text(spare), cells[key][0]
    either = [{"cells": [a, b], "accepted": [{a: amount, b: None}, {a: None, b: amount}], "rejected": []}]
    without = {k: v for k, v in cells.items() if k != key}
    assert _figures(make_filed_run({**without, spare: cells[key]}), ref, either)["rows"] == []
    assert _figures(make_filed_run(cells), ref, either)["rows"] == []
    assert _figures(make_filed_run(without), ref, either)["recovered"] < 1   # in neither: still lost
    assert _figures(make_filed_run({**cells, spare: cells[key]}), ref, either)["correct"] < 1   # in both: one is invented


# Notes -----------------------------------------------------------------------

def test_perfect_notes_are_ready(filing):
    scored = _notes(filing, NOTES)
    assert scored["ready"] == 1.0 and scored["kept"] == 1.0
    assert all(v is True for r in scored["rows"] for v in r["checks"].values())


SWAPPED = [[r[0], r[2], r[1]] if i > 1 else r for i, r in enumerate(RECEIVABLES[1])]
FAULTS = {
    "a missing paragraph": ([RECEIVABLES[1]], {"complete"}),
    "a missing table row": ([RISK, RECEIVABLES[1][:-1]], {"complete", "amounts"}),
    "swapped years": ([RISK, SWAPPED], {"complete", "nothing_added", "amounts"}),
    "a lost bracket": ([RISK, [[c.replace("(12,310)", "12,310") for c in r] for r in RECEIVABLES[1]]],
                       {"complete", "nothing_added", "amounts"}),
    "swapped column headings": ([RISK, [["", "2025", "2026"], *RECEIVABLES[1][1:]]],
                                {"complete", "nothing_added", "amounts"}),
    "a lost not": ([RISK.replace("does not expect", "does expect"), RECEIVABLES[1]], {"complete"}),
    "a changed number of days": ([RISK.replace("30 days", "60 days"), RECEIVABLES[1]], {"complete", "nothing_added"}),
    "an invented sentence": ([RISK, "The Company will open a second shop in Penang during the coming financial year.",
                              RECEIVABLES[1]], {"nothing_added"}),
    "a repeated paragraph": ([RISK, RISK, RECEIVABLES[1]], {"nothing_added"}),
}


@pytest.mark.parametrize("fault", FAULTS)
def test_each_planted_fault_fails_its_check(filing, fault):
    body, failing = FAULTS[fault]
    row = _note("2", _notes(filing, _with("2", body)))
    failed = {name for name, passed in row["checks"].items() if passed is False}
    assert failing <= failed and row["ready"] is False
    assert not failed & {"found", "placed"}


def test_a_note_in_the_wrong_field_or_not_filed_fails(filing):
    scored = _notes(filing, _with("3", field="Trade and other receivables"))
    assert _note("3", scored)["checks"]["placed"] is False and _note("3", scored)["checks"]["complete"] is True
    gone = _note("3", _notes(filing, [n for n in NOTES if n[0] != "3"]))
    assert not any(gone["checks"].values()) and gone["kept"] == 0


def test_text_in_another_note_is_misplaced_not_lost(filing):
    changed = [(n[0], n[1], n[2], [*n[3], RISK] if n[0] == "3" else n[3]) for n in _with("2", [RECEIVABLES[1]])]
    scored = _notes(filing, changed)
    assert {p["why"] for p in _note("2", scored)["missing"]} == {"misplaced"}
    assert {p["why"] for p in _note("3", scored)["added"]} == {"from another part of the report"}


def test_a_note_split_over_two_rows_of_one_field_is_whole(filing):
    scored = _notes(filing, _with("2", [RISK]), extra=[("2", "Trade receivables", "Trade and other receivables", [RECEIVABLES[1]])])
    assert _note("2", scored)["ready"] is True


GROUP = [["", "Group 2026", "Group 2025", "Company 2026", "Company 2025"],
         ["Trade and other receivables from customers", "101", "202", "303", "404"],
         ["Cash and bank balances held on deposit", "505", "606", "707", "808"]]


def _look(source, filed):
    """Whether each printed line is held by the filed table, and each filed row by the printed lines."""
    lines, rows = ([Unit(" ".join(r), row=row) for r in table] for table, row in ((source, False), (filed, True)))
    return ([look.held for look in look_up(lines, Text(rows))],
            [look.held for look in look_up(rows, Text(lines, printed_lines=True))])


def test_two_rows_that_traded_all_their_amounts_are_both_caught():
    assert _look(GROUP, GROUP) == ([True] * 3, [True] * 3)
    traded = [GROUP[0], [GROUP[1][0], *GROUP[2][1:]], [GROUP[2][0], *GROUP[1][1:]]]
    assert _look(GROUP, traded) == ([True, False, False], [True, False, False])
    short = [["Trade receivables", "1,000", "2,000"], ["Other receivables", "3,000", "4,000"]]
    assert _look(short, [[short[0][0], *short[1][1:]], [short[1][0], *short[0][1:]]]) == ([False] * 2, [False] * 2)


def test_wrapped_rows_that_traded_amounts_are_caught():
    def lines(first, second):
        return ["Amounts due from related", f"companies {first}", "Amounts due to related", f"companies {second}", "Bank overdraft 7 9"]
    printed, traded = lines("100 200", "300 400"), lines("300 400", "100 200")
    for filed in (traded, [f"{traded[0]} {traded[1]}", f"{traded[2]} {traded[3]}", traded[4]]):
        looks = look_up([Unit(line) for line in printed], Text(Unit(line, row=True) for line in filed))
        assert [look.held for look in looks] == [True, False, True, False, True]
    good = look_up([Unit(line) for line in printed], Text([Unit(f"{printed[0]} {printed[1]}", row=True),
                                                           Unit(f"{printed[2]} {printed[3]}", row=True), Unit(printed[4], row=True)]))
    assert all(look.held for look in good)


def test_a_label_wrapped_around_its_amounts_still_matches():
    lines = [Unit("At 31 March 2024/ 1 April 32,906 1,843"), Unit("2024")]
    row = [Unit("At 31 March 2024/1 April 2024 32,906 1,843", row=True)]
    assert all(look.held for look in look_up(lines[:1], Text(row)))
    assert all(look.held for look in look_up(row, Text(lines, printed_lines=True)))


def test_a_table_filed_twice_is_caught_and_one_honest_repeat_is_not(filing):
    scored = _note("2", _notes(filing, _with("2", [*RECEIVABLES, RECEIVABLES[1]])))
    assert scored["checks"]["nothing_added"] is False and {p["why"] for p in scored["added"]} == {"repeated"}
    small = [["", "2026", "2025"], ["Trade loans", "100", "200"]]
    assert _note("4", _notes(filing, _with("4", [*NOTES[3][3], small, small])))["checks"]["nothing_added"] is False
    once = [RECEIVABLES[0], [*RECEIVABLES[1], RECEIVABLES[1][-1]]]
    assert _note("2", _notes(filing, _with("2", once)))["checks"]["nothing_added"] is True


def test_an_invented_note_costs_something_and_a_printed_one_missing_from_the_list_does_not(filing):
    invented = _notes(filing, NOTES, extra=[("99", "Crypto assets", "Commitments", ["The Company holds 12,345 tokens in cold storage."])])
    assert invented["nothing_added"] < 1.0 and [n["printed"] for n in invented["not_in_the_list"]] == [False]
    printed = _notes(filing, NOTES, extra=[("98", "Customers", "Commitments", [RISK])])
    assert printed["nothing_added"] == 1.0 and [n["printed"] for n in printed["not_in_the_list"]] == [True]


def test_table_rows_at_the_edge_of_pages_are_not_taken_for_a_running_header():
    def page(number, row, footer):
        lines = ["Test Sdn. Bhd. annual report", row, *(f"Body line {number} {i} of words" for i in "abcdefghijkl"), footer]
        return pdf_text.Page(number, lines, True)
    found = pdf_text._without_edges([page(n, f"Cash at bank {n * 100} {n * 77}", f"Annual Report 2026 {n + 3}") for n in (1, 2, 3)])
    same = pdf_text._without_edges([page(n, "Cash at bank 100 200", "Annual Report 2026 9") for n in (1, 2, 3)])
    for p in (*found, *same):
        assert not p.unsure and p.lines[0].startswith("Cash at bank") and not any("nnual" in line for line in p.lines)


def test_a_question_about_one_category_does_not_flag_another(monkeypatch):
    item = {"kind": "unsure", "concept_uuid": "u", "period": "CY", "entity_scope": "Company", "figure_ids": [7]}
    monkeypatch.setattr(figures, "needs_you", lambda conn, run_id: {"items": [item]})
    flags = figures._Flags(figures.flags_of(None, 1), {})
    assert flags.holds(("u", "CY", "Company", "ordinary"), 7) and not flags.holds(("u", "CY", "Company", "preference"), 8)
    item.pop("figure_ids")   # a comment on the whole field covers every category
    assert figures._Flags(figures.flags_of(None, 1), {}).holds(("u", "CY", "Company", "preference"), 8)


def test_policies_gathered_from_several_notes_count_as_kept_in_each(filing):
    policy = NOTES[2][3][0]
    scored = _notes(filing, _with("3", [NOTES[2][3][1]]), extra=[
        ("2, 3", "Policies", "Commitments", [policy])])
    assert _note("3", scored)["checks"]["complete"] is True and _note("3", scored)["checks"]["placed"] is True
    assert _note("2", scored)["ready"] is True and scored["not_in_the_list"] == []


def test_the_last_note_ends_before_the_directors_statement():
    def page(number, *lines):
        return pdf_text.Page(number, list(lines), True, list(lines))
    drafted = pdf_text.draft_notes([page(1, "1. General information", "2. Revenue", "3. Capital management"),
                                    page(2, "More on capital."), page(3, "Statement by Directors", "In our opinion")])
    assert [(n.number, n.last_page) for n in drafted] == [("1", 1), ("2", 1), ("3", 2)]


def test_a_scanned_report_is_checked_against_the_workbook_and_never_called_ready(filing):
    cells, ref, pages = filing
    for p in pages:
        p.has_text, p.lines = False, []
    good = _notes((cells, ref, pages), NOTES)
    assert good["ready"] is None and good["ready_not_checked"] == len(NOTES)
    assert _note("2", good)["basis"] == "workbook" and _note("2", good)["checks"]["nothing_added"] is None
    short = _notes((cells, ref, pages), _with("2", [RISK]))
    assert _note("2", short)["checks"]["complete"] is False


def test_settled_words_and_fields_are_not_failed_again(filing):
    odd = _with("2", ["A line the reviewer accepts as belonging in this note of the report.", *RECEIVABLES])
    first = _note("2", _notes(filing, odd))
    assert first["ready"] is False
    settled = {"2": {"belongs": [p["id"] for p in first["added"]]}}
    assert _note("2", _notes(filing, odd, settled=settled))["ready"] is True
    moved = _with("3", field="Trade and other receivables")
    row = _note("3", _notes(filing, moved))
    assert _note("3", _notes(filing, moved, settled={"3": {"fields": [row["fields"]]}}))["ready"] is True


# Words -----------------------------------------------------------------------

def test_words_keep_what_changes_an_amount_and_drop_what_does_not():
    assert words("RM1,000 ( 30 ) – oﬃce") == ["rm", "1000", "(30)", "-", "office"]
    source = [Unit("Property, plant and 10 20"), Unit("equipment")]
    assert all(look.held for look in look_up(source, Text([Unit("Property, plant and equipment 10 20", row=True)])))
    assert words("31 March 2024/1 April 2024") == words("31 March 2024/ 1 April 2024")
    heads = Text([Unit("2025 2024"), Unit("RM RM")], printed_lines=True)
    assert look_up([Unit("2025 RM 2024 RM", row=True)], heads)[0].held
    assert not look_up([Unit("2024 RM 2025 RM", row=True)], heads)[0].held
