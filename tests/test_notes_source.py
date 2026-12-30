"""Where a note ends, and what is still missing from it: the notes agent reads and is checked on the whole note,
and what it leaves out reaches a person. The document text is made up."""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from app import db
from app.notes import agent, coverage, job as notes_job, source, store, tools
from app.review import needs_you
from tests.notes_agent_helpers import FINAL, NUMERIC_GAP, confirmed_notes_run, field_ids, script
from tests.test_notes_agent import PLACE, placements


def head(text):
    return {"type": "heading", "level": 2, "text": text}


def words(text):
    return {"type": "paragraph", "text": text}


def listed(number, title, first, last):
    return {"number": number, "title": title, "first_page": first, "last_page": last}


NOTES = [listed("4", "Leases", 1, 1), listed("5", "Financial instruments", 1, 3), listed("6", "Related parties", 4, 4)]


def pages(*each):
    return {i: {"blocks": blocks} for i, blocks in enumerate(each, 1)}


def span(contents, position=1, notes=None):
    return [b.id for b in source.note_spans(contents, notes or NOTES, len(contents))[position]]


def test_a_sub_heading_that_repeats_another_notes_title_does_not_end_the_note():
    contents = pages(
        [head("4. Leases"), words("Offices."), head("5. Financial instruments"), head("5.1 Credit risk")],
        [head("5. Financial instruments (continued)"), head("Amount due from related parties"), words("Low risk."),
         head("Related parties"), words("Monitored."), head("(b) Leases"), words("4. The fourth step.")],
        [head("5.2 Liquidity risk"), words("Enough cash.")],
        [head("6. Related parties"), words("Sales.")])
    assert span(contents) == ["p1b2", "p1b3", *[f"p2b{i}" for i in range(7)], "p3b0", "p3b1"]
    assert span(contents, 0) == ["p1b0", "p1b1"]


def test_another_notes_heading_ends_the_note_however_it_is_printed():
    body = [head("5. Financial instruments"), words("Text.")]
    for printed in ("6. Related parties", "Note 6: Related parties", "6 RELATED PARTIES", "Related parties", "6. Relatd partes"):
        assert span(pages([], body, [], [head(printed), words("Sales.")]),
                    notes=[NOTES[0], listed("5", "Financial instruments", 2, 3), NOTES[2]]) == ["p2b0", "p2b1"], printed
    # Printed a page earlier than the list says: the number and the title together still end it.
    early = pages([*body, head("6. Related parties"), words("Sales.")], [], [], [])
    assert span(early) == ["p1b0", "p1b1"]
    # Its own sub-heading repeats the next note's title on the page where that note starts.
    shared = pages([*body, head("Related parties"), words("Low risk."), words("6. Related parties"), words("Sales.")])
    assert span(shared, 0, [listed("5", "Financial instruments", 1, 1), listed("6", "Related parties", 1, 1)]) == [
        "p1b0", "p1b1", "p1b2", "p1b3"]
    # Numbers of several levels, and a lettered heading the list could not read.
    deep = [listed("3.2.1", "Leases", 1, 1), listed("3.2.2", "Revenue", 1, 1)]
    assert span(pages([head("3.2.1 Leases"), words("Offices."), head("3.2.2 Revenue"), words("Sales.")]), 0, deep) == ["p1b0", "p1b1"]
    letters = [listed("", "Leases", 1, 1), listed("", "Revenue", 1, 1)]
    assert span(pages([head("(a) Leases"), words("Offices."), head("(b) Revenue"), words("Sales.")]), 0, letters) == ["p1b0", "p1b1"]
    # A note with no number is known by its title.
    bare = [listed("", "Basis of preparation", 1, 1), listed("", "Leases", 1, 1)]
    assert span(pages([head("Basis of preparation"), words("Text."), head("Leases"), words("Offices.")]), 0, bare) == ["p1b0", "p1b1"]


def test_a_list_of_the_notes_far_from_a_note_is_not_its_heading():
    contents = pages([head("4. Leases"), words("Offices."), head("5. Financal instruments"), words("Text.")], [words("More.")], [],
                     [], [words("5. Financial instruments"), words("6. Related parties")])
    notes = [listed("4", "Leases", 1, 1), listed("5", "Financial instruments", 1, 2)]
    assert span(contents, 1, notes) == ["p1b2", "p1b3", "p2b0"]


def test_numbers_with_a_letter_in_brackets_and_words_that_only_look_like_one():
    notes = [listed("12(a)", "Leases", 1, 1), listed("12(b)", "Revenue", 1, 1), listed("13", "U.S. dollar loans", 1, 1)]
    for a, b in (("12(a) Leases", "12(b) Revenue"), ("12 (a) Leases", "12 (b). Revenue")):
        contents = pages([head(a), words("Offices."), head(b), words("Sales."), head("U.S. dollar loans"), words("Rates.")])
        assert [span(contents, i, notes) for i in range(3)] == [["p1b0", "p1b1"], ["p1b2", "p1b3"], ["p1b4", "p1b5"]]
    assert source._label("U.S. dollar loans") == ("", "U.S. dollar loans") and source._label("(a)Leases") == ("a", "Leases")


def test_a_note_listed_a_page_early_starts_at_its_own_heading():
    contents = pages([head("4. Leases"), words("Offices.")], [head("5. Financial instruments"), words("Text.")], [], [])
    assert span(contents) == ["p2b0", "p2b1"]


def test_a_heading_printed_again_on_the_next_page_is_not_where_a_note_starts():
    contents = pages([head("4. Leases"), words("Offices."), head("Financial instruments"), words("Text.")],
                     [head("5. Financial instruments"), words("More.")], [], [])
    assert span(contents) == ["p1b2", "p1b3", "p2b0", "p2b1"] and span(contents, 0) == ["p1b0", "p1b1"]
    # Its number stands in the heading that starts it, and its title alone in a sub-heading further down.
    contents = pages([head("4. Leases"), words("Offices."), head("5. Financial instruments and risks"), words("Text."),
                      head("Financial instruments"), words("More.")], [], [], [])
    assert span(contents)[0] == "p1b2"


def test_a_first_page_whose_heading_cannot_be_read_is_never_dropped():
    note = [listed("5", "Financial instruments", 1, 2)]
    for later in ("5. Financial instruments (continued)", "5. Financial instruments", "5. We defaulted."):
        contents = pages([words("The first page of the note, its heading lost.")], [head(later), words("More.")])
        assert span(contents, 0, note) == ["p1b0", "p2b0", "p2b1"], later
    assert span(pages([words("The opening."), words("5. We defaulted.")], []), 0, note) == ["p1b0", "p1b1"]


def test_page_headers_and_numbers_are_not_a_notes_words_but_a_sub_heading_is():
    contents = pages(*[[head("Company"), words("For the year"), head("Group"), words(f"Text {i}."), words(str(i + 9))] for i in range(1, 4)],
                     *[[head("Company"), words("For the year"), words("More.")] for _ in range(9)])
    for i in range(1, 4):
        contents[i]["folio"] = str(i + 9)
    contents[1]["running_text"], contents[12]["blocks"][2] = ["Draft"], words("Draft")
    headers = source.page_headers(contents)
    assert {"p1b0", "p1b1", "p3b4", "p12b2"} <= headers and not {"p1b2", "p2b2", "p1b3"} & headers


def test_a_note_is_judged_to_the_end_of_its_listed_pages_whatever_was_placed():
    banner = head("Notes to the financial statements")
    contents = pages([banner, head("5. Financial instruments"), words("One.")],
                     [banner, head("5. Financial instruments (continued)"), head("Credit risk (cont'd)"), words("Two.")],
                     [banner, words("Three."), words("5. We defaulted.")],
                     [banner, head("Statement by directors"), words("Signed.")])
    notes = [NOTES[1]]
    [whole] = source.note_spans(contents, notes, 4)
    judged, missing = source.unplaced(whole, {"p1b1", "p1b2"}, {"p1b1", "p1b2"}, notes[0], source.page_headers(contents))
    assert [b.id for b in missing] == ["p2b3", "p3b1", "p3b2"] and len(judged) == 5


def test_a_long_note_is_shown_and_judged_to_the_end_of_its_listed_pages():
    contents = pages([head("5. Financial instruments"), *[words(f"Point {i}.") for i in range(99)]],
                     [words("The last point.")], [words("Another section.")])
    note = listed("5", "Financial instruments", 1, 2)
    [whole] = source.note_spans(contents, [note], 3)
    assert [b.id for b in source.shown(whole, note)][-1] == "p2b0" and whole[-1].id == "p3b0"
    # Only its end was placed: the start is missing, however long the note is.
    _, missing = source.unplaced(whole, {"p2b0"}, {"p2b0"}, note, set())
    assert len(missing) == 100


def _waiting(run_id, kind="note_to_check"):
    with db.connect() as conn:
        return [i for i in needs_you.notes_items(conn, run_id) if i["kind"] == kind and "in no field" in i["message"].lower()]


def _steps(run_id, note_4=None, numbers=("4", "5", "6"), **other):
    placed = placements(field_ids(run_id), numbers)
    if note_4:
        placed["placements"][0]["blocks"] = note_4
    return {"numeric": NUMERIC_GAP, **other, "placing": [
        (PLACE, placed), ("report_coverage", {}), (FINAL, {"summary": "Placed."}),
        (FINAL, {"summary": "Placed.", "unresolved": ["Something is left: test."]})]}


def _place(run_id, blocks, **split):
    deps, _ = agent.build_deps(run_id, "placing")
    note = {**placements(field_ids(run_id), ("4",))["placements"][0], "blocks": blocks, **split}
    tools.place_note(SimpleNamespace(deps=deps), [tools.Placement(**note)])


def _check(run_id):
    deps, _ = agent.build_deps(run_id, "placing")
    with db.connect(immediate=True) as conn:
        coverage.flag_left_out(conn, deps)


PERSON = store.Actor("person", "person@example.com")
MISSING = ("In no field: 2 passages on page 23, starting with \u201cProperty, plant and equipment are stated at cost less "
           "accumulated depreciation and…\u201d. mTool will not get what is in no field.")


async def test_words_left_out_of_a_placed_note_wait_for_a_person():
    run_id = confirmed_notes_run()
    await notes_job.run_notes(run_id, model=script(_steps(run_id, ["p23b0"]), {}))
    [item] = _waiting(run_id)
    assert item["title"].endswith("Property, plant and equipment") and item["message"] == MISSING
    with db.connect(immediate=True) as conn:
        store.confirm_note(conn, run_id, item["note_id"], PERSON)
    _check(run_id)   # a person took it as it is
    assert _waiting(run_id) == []
    _place(run_id, ["p23b1"])   # placed again with other words left out: nobody has looked at that
    _check(run_id)
    assert "starting with \u201c4. Property" in _waiting(run_id)[0]["message"]
    _place(run_id, ["p23b0-p23b2"])
    _check(run_id)
    assert _waiting(run_id) == []


async def test_confirming_only_the_field_keeps_the_missing_words_waiting():
    run_id = confirmed_notes_run()
    await notes_job.run_notes(run_id, model=script(_steps(run_id, ["p23b0"]), {}))
    [item] = _waiting(run_id)
    with db.connect(immediate=True) as conn:
        store.confirm_placement(conn, run_id, item["note_id"], PERSON)
    assert [i["message"] for i in _waiting(run_id)] == [MISSING]


async def test_only_a_confirm_of_the_whole_note_that_still_stands_settles_its_missing_words():
    run_id = confirmed_notes_run()
    _place(run_id, ["p23b0"])
    with db.connect(immediate=True) as conn:
        [note] = store.run_notes(conn, run_id)
        store.confirm_placement(conn, run_id, note["id"], PERSON)
    _check(run_id)   # the person said the field is right, before anyone knew that words are missing
    assert [i["message"] for i in _waiting(run_id)] == [MISSING]
    with db.connect(immediate=True) as conn:
        done = store.confirm_note(conn, run_id, note["id"], PERSON)
    _check(run_id)
    assert _waiting(run_id) == []
    with db.connect(immediate=True) as conn:
        store.undo_change(conn, run_id, done["history_id"], PERSON)
        conn.execute("UPDATE notes SET certainty = 'sure', certainty_reason = '' WHERE id = ?", (note["id"],))
    _check(run_id)
    assert [i["message"] for i in _waiting(run_id)] == [MISSING]


async def test_a_confirmed_part_does_not_hide_what_another_part_loses_later():
    run_id = confirmed_notes_run()
    _place(run_id, ["p23b0"], part=1, parts=2)
    _place(run_id, ["p23b1-p23b2"], part=2, parts=2)
    with db.connect(immediate=True) as conn:
        first, second = [n["id"] for n in store.run_notes(conn, run_id)]
        store.confirm_note(conn, run_id, first, PERSON)
    _place(run_id, ["p23b2"], part=2, parts=2)
    _check(run_id)
    [item] = _waiting(run_id)
    assert item["note_id"] == second and "1 passage on page 23" in item["message"]


@pytest.mark.parametrize("change", ["content_json = NULL, read_error = 'test'",
                                    "content_json = json_set(content_json, '$.part_read', json('true'))"])
async def test_a_page_not_read_in_full_is_told_to_the_agent_and_to_a_person(change):
    run_id = confirmed_notes_run()
    with db.connect() as conn:
        conn.execute(f"UPDATE pages SET {change} WHERE page = 24")
        conn.execute("UPDATE run_notes SET last_page = 24 WHERE run_id = ? AND number = '4'", (run_id,))
    deps, message = agent.build_deps(run_id, "placing")
    assert "(Page 24 could not be read in full, so words are missing here. View it, and report a gap.)" in message
    _place(run_id, ["p23b0-p23b2"])
    _check(run_id)
    [item] = _waiting(run_id)
    assert item["message"].startswith("In no field: page 24, which could not be read in full.")


async def test_a_page_past_the_listed_ones_that_a_note_was_placed_from_must_have_been_read():
    run_id = confirmed_notes_run()
    with db.connect() as conn:
        conn.execute("UPDATE pages SET content_json = json_set(content_json, '$.part_read', json('true')) WHERE page = 24")
    _place(run_id, ["p23b0-p23b2"])
    _check(run_id)
    assert not _waiting(run_id)
    _place(run_id, ["p23b0-p23b2", "p24b0"])
    _check(run_id)
    [item] = _waiting(run_id)
    assert item["message"].startswith("In no field: page 24, which could not be read in full.")


async def test_a_note_with_no_number_clears_when_a_person_confirms_it():
    run_id = confirmed_notes_run()
    with db.connect() as conn:
        conn.execute("UPDATE run_notes SET number = '' WHERE run_id = ? AND number = '4'", (run_id,))
    steps = _steps(run_id, ["p23b0"])
    steps["placing"][0][1]["placements"][0].update(number="", title="Property, plant and equipment")
    await notes_job.run_notes(run_id, model=script(steps, {}))
    [item] = _waiting(run_id)
    with db.connect(immediate=True) as conn:
        store.confirm_note(conn, run_id, item["note_id"], PERSON)
    assert _waiting(run_id) == []


async def test_a_stage_that_fails_after_placing_still_says_what_is_missing(monkeypatch):
    run_id = confirmed_notes_run()

    async def broken(*args, **kw):
        raise RuntimeError("test")
    monkeypatch.setattr(notes_job._Sessions, "formatting", broken)
    with pytest.raises(notes_job.NotesFailed):
        await notes_job.run_notes(run_id, model=script(_steps(run_id, ["p23b0"]), {}))
    assert [i["message"] for i in _waiting(run_id)] == [MISSING]


async def test_a_note_neither_placed_nor_reported_waits_for_a_person_until_it_is_placed():
    run_id = confirmed_notes_run()
    await notes_job.run_notes(run_id, model=script(_steps(run_id, numbers=("5", "6")), {}))
    assert [(i["title"], i["message"]) for i in _waiting(run_id, "unplaced_note")] == [("Note 4", "This note is in no field.")]
    _check(run_id)
    assert len(_waiting(run_id, "unplaced_note")) == 1
    _place(run_id, ["p23b0-p23b2"])
    assert _waiting(run_id, "unplaced_note") == [] and _waiting(run_id) == []


def test_text_shown_in_part_says_so_and_short_text_is_shown_whole():
    long = "The Company leases offices. " * 40
    [shown] = source.describe(source.Block(1, 0, words(long)))
    assert f"[the first 400 of {len(long.strip())} characters]" in shown
    assert "…" not in shown
    assert source.describe(source.Block(1, 1, words("Offices."))) == ["p1b1 paragraph: Offices."]
