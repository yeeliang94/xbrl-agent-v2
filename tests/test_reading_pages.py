"""Transcribing each page once (docs/api-contract.md, "Reading"), with fake models."""
from __future__ import annotations

import asyncio
import json

import pymupdf
import pytest
from pydantic import ValidationError
from pydantic_ai.messages import ModelResponse, ToolCallPart
from pydantic_ai.models.function import FunctionModel

from app import db
from app.agents import loop
from app.documents import pdf_viewer, store as documents
from app.documents.pdf_check import inspect_pdf
from app.models import usage as model_usage
from app.reading import job, part_read, store, transcribe
from app.reading.content import Block, PageContent, as_reading
from app.reading.instructions import page_index
from tests import reading_fakes as fakes
from tests.conftest import OWNER, make_user


def make_reading_run(data: bytes | None = None, owner: str = OWNER) -> int:
    if owner == OWNER:
        make_user(OWNER)
    data = data or fakes.build_pdf()
    with db.connect(immediate=True) as conn:
        return documents.create_run_from_pdf(conn, data, inspect_pdf(data), filename="t.pdf", owner_email=owner)


def stored_pages(run_id: int) -> dict[int, tuple]:
    with db.connect() as conn:
        doc = conn.execute("SELECT id FROM documents WHERE run_id = ?", (run_id,)).fetchone()[0]
        return {r["page"]: (json.loads(r["content_json"]) if r["content_json"] else None, r["read_error"])
                for r in conn.execute("SELECT * FROM pages WHERE document_id = ?", (doc,))}


async def transcribe_only(run_id: int, model) -> None:
    await job._transcribe(run_id, None, "gpt-6-luna", model)


# Content -------------------------------------------------------------------

def test_a_table_keeps_only_its_structure_and_ordinary_spaces():
    block = Block(type="table", html='<table class="x"><tr><td colspan="2" style="a"><b>Total</b>　RM</td>'
                                     "<td>(1,234)</td></tr></table>")
    assert block.html == '<table><tr><td colspan="2">Total RM</td><td>(1,234)</td></tr></table>'


@pytest.mark.parametrize("html, words", [
    ("<table><td>x</td></table>", "directly inside a <tr>"),
    ("<table><tr><td>x</td></tr>", "not all closed"),
    ("<table><tr><td><img src=x></td></tr></table>", "not <img>"),
    ("<p>no table</p>", "exactly one <table>"),
])
def test_a_malformed_table_is_refused_in_a_plain_sentence(html, words):
    with pytest.raises(ValidationError, match=words):
        Block(type="table", html=html)


@pytest.mark.parametrize("given, words", [
    ({"type": "heading", "level": 1, "html": "<table><tr><td>Opinion</td></tr></table>"}, "holds a table in its html; set its type to table"),
    ({"type": "paragraph"}, "words go in its text field; give the words as printed"),
    ({"type": "list", "text": "(a) one"}, "entries go in its items field, one string per entry, not in text"),
    ({"type": "table", "text": "Revenue 1,000"}, "goes in its html field as a <table>, not in text"),
])
def test_a_block_with_its_words_in_the_wrong_field_is_told_which_field_to_use(given, words):
    """Live run, 30 November 2026: three pages failed because the retry did not name the field."""
    with pytest.raises(ValidationError, match=words):
        Block(**given)


@pytest.mark.parametrize("given", [
    {"type": "heading", "level": 1, "items": [], "html": "Independent auditors&#39; <b>report</b>"},
    {"type": "heading", "level": 1, "items": ["Independent auditors' report"]},
])
def test_a_heading_with_its_words_in_html_or_items_is_read_as_its_text(given):
    """Live run, 30 November 2026: Claude Haiku 5.5 kept a heading's words in html even when told, and the
    page failed. The words are plain, so they are taken as the heading's text."""
    block = Block(**given)
    assert (block.text, block.html, block.items) == ("Independent auditors' report", "", [])


def test_a_page_with_content_needs_its_blocks():
    with pytest.raises(ValidationError, match="give its blocks"):
        PageContent(folio="3", rotation=0, kind="notes", blocks=[])


def test_the_model_is_asked_for_every_words_field_and_offered_no_wrong_one():
    """Live runs, December 2026: Claude Haiku 5.5 skipped a heading's optional text, could not go back to it, and
    left the words out."""
    schema = PageContent.model_json_schema()
    shapes = {s["properties"]["type"]["enum"][0]: s for s in schema["$defs"]["Block"]["anyOf"]}
    assert {kind: list(s["properties"]) for kind, s in shapes.items()} == {
        "heading": ["type", "level", "text"], "paragraph": ["type", "text"], "list": ["type", "items"],
        "table": ["type", "html"]}
    assert all(s["required"] == list(s["properties"]) for s in [schema, *shapes.values()])


# Transcription -------------------------------------------------------------

async def test_every_page_is_read_once_and_a_blank_page_needs_no_call():
    run_id = make_reading_run()
    calls: list[int] = []

    await transcribe_only(run_id, fakes.transcriber(calls=calls))

    assert sorted(calls) == [1, 2, 3]
    pages = stored_pages(run_id)
    assert pages[4][0]["blank"] is True and pages[4][0]["kind"] == "blank"
    statement = pages[2][0]
    assert statement["folio"] == "4" and statement["kind"] == "statement"
    assert "　" not in json.dumps(statement, ensure_ascii=False)
    assert pages[3][0]["blocks"][2]["text"] == "Cost and depreciation."
    assert pages[3][0]["running_text"] == ["TEST SDN. BHD."]
    with db.connect() as conn:
        assert store.progress(conn, run_id)["pages"] == {"total": 4, "read": 3, "blank": 1, "failed": 0,
                                                         "waiting": 0}
    messages = [e["message"] for e in __import__("app.runs.events", fromlist=["x"]).list_events(run_id=run_id)]
    assert "Reading 4 pages." in messages and "Read page 2 of 4." in messages and "Page 4 is blank." in messages


async def test_a_malformed_answer_is_retried_once_with_the_problem_and_then_kept():
    run_id = make_reading_run()
    calls: list[int] = []

    await transcribe_only(run_id, fakes.transcriber(malformed_once={2}, calls=calls))

    assert calls.count(2) == 2
    assert stored_pages(run_id)[2][0]["kind"] == "statement"
    record = json.loads(next((transcribe.records_dir(run_id)).glob("page-002-*.json")).read_text(encoding="utf-8"))
    assert record["status"] == "read" and len(record["calls"]) == 2
    sent_back = json.dumps(record["messages"])
    assert "directly inside a <tr>" in sent_back          # the plain sentence went back to the model


async def test_a_page_that_stays_malformed_fails_alone_with_a_plain_reason_and_its_records():
    run_id = make_reading_run()

    await transcribe_only(run_id, fakes.transcriber(always_bad={3}))

    pages = stored_pages(run_id)
    assert pages[3] == (None, "The model's answer for this page was malformed twice, so the page was not read.")
    assert pages[1][0] and pages[2][0]
    record = json.loads(next(transcribe.records_dir(run_id).glob("page-003-*.json")).read_text(encoding="utf-8"))
    assert record["status"] == "failed" and "UnexpectedModelBehavior" in record["error_detail"]
    assert "<picture of" in json.dumps(record["messages"])     # the picture itself is not kept
    with db.connect() as conn:
        rows = conn.execute("SELECT page, duration_ms, cost_usd FROM model_calls WHERE run_id = ? AND page = 3",
                            (run_id,)).fetchall()
    assert len(rows) == 2 and all(r["duration_ms"] is not None and r["cost_usd"] is not None for r in rows)


async def test_a_retry_reads_only_the_pages_not_yet_read():
    run_id = make_reading_run()
    await transcribe_only(run_id, fakes.transcriber(always_bad={3}))
    calls: list[int] = []

    await transcribe_only(run_id, fakes.transcriber(calls=calls))

    assert calls == [3]
    assert stored_pages(run_id)[3][0]["kind"] == "notes"


async def test_when_no_page_can_be_read_the_stage_fails_and_says_why():
    run_id = make_reading_run()
    with db.connect(immediate=True) as conn:
        store.stage_working(conn, run_id)

    with pytest.raises(job.ReadingFailed, match="No page could be read"):
        await transcribe_only(run_id, fakes.transcriber(always_bad={1, 2, 3}))

    with db.connect() as conn:
        assert store.progress(conn, run_id)["status"] == "failed"
        assert conn.execute("SELECT status FROM runs WHERE id = ?", (run_id,)).fetchone()[0] == "failed"


async def test_a_missing_key_fails_the_stage_before_any_page_is_tried():
    run_id = make_reading_run()
    with pytest.raises(job.ReadingFailed, match="OPENAI_API_KEY"):
        await transcribe_only(run_id, None)
    assert all(content is None and error is None for content, error in stored_pages(run_id).values())


def test_cost_is_estimated_from_list_prices_with_cached_input_cheaper():
    assert model_usage.cost_usd("gpt-6-luna", 1_000_000, 0, 0) == pytest.approx(0.10)
    assert model_usage.cost_usd("gpt-6-luna", 1_000_000, 1_000_000, 1_000_000) == pytest.approx(0.51)
    assert model_usage.cost_usd("openai.global.gpt-6-luna", 0, 0, 2_000_000) == pytest.approx(1.0)
    assert model_usage.cost_usd("bedrock.anthropic.claude-haiku-5-5", 1_000_000, 1_000_000, 1_000_000) == pytest.approx(0.51)
    assert model_usage.cost_usd("some-unknown-model", 10, 0, 10) is None


async def test_a_page_that_cannot_be_drawn_fails_alone(monkeypatch):
    run_id = make_reading_run()
    real = transcribe.pdf_viewer.render_page_for_reading

    def render(path, page, **kwargs):
        if page == 2:
            raise RuntimeError("broken page")
        return real(path, page, **kwargs)
    monkeypatch.setattr(transcribe.pdf_viewer, "render_page_for_reading", render)

    await transcribe_only(run_id, fakes.transcriber())

    pages = stored_pages(run_id)
    assert pages[2] == (None, "The agent run stopped on an unexpected error.")
    assert pages[1][0] and pages[3][0] and pages[4][0]["blank"]


async def test_an_unexpected_error_stops_every_page_before_the_stage_fails(monkeypatch):
    # No blank page: it saves without a model call, and would fail before any page is under way.
    run_id = make_reading_run(fakes.build_pdf(blank_last=False))
    started: list[int] = []

    async def answer(messages, info):
        page = fakes.page_of(messages)
        started.append(page)
        if page != 1:
            await asyncio.sleep(30)          # still reading when page 1 fails to save
        while len(started) < 3:              # each page is drawn in a process of its own, so in any order
            await asyncio.sleep(0.01)
        return fakes.transcriber().function(messages, info)

    def broken_save(*args, **kwargs):
        raise RuntimeError("the disk is full")
    monkeypatch.setattr(store, "save_page", broken_save)

    with pytest.raises(job.ReadingFailed, match="Reading stopped on an unexpected error."):
        await job.run_reading(run_id, transcription_model=FunctionModel(answer))

    def snapshot():
        with db.connect() as conn:
            return [tuple(r) for r in conn.execute(
                "SELECT page, error FROM model_calls WHERE run_id = ? ORDER BY id", (run_id,))]
    calls = snapshot()
    assert sorted(started) == [1, 2, 3]
    # The pages still reading were cut off and recorded before the stage was marked failed.
    assert sorted(p for p, error in calls if error == loop.CUT_OFF) == [2, 3]
    await asyncio.sleep(0.2)
    assert snapshot() == calls                # nothing is called or recorded afterwards
    assert all(content is None for content, _ in stored_pages(run_id).values())
    with db.connect() as conn:
        assert store.progress(conn, run_id)["status"] == "failed"


async def test_a_retry_counts_the_failed_pages_as_waiting_again():
    run_id = make_reading_run()
    await transcribe_only(run_id, fakes.transcriber(always_bad={3}))
    with db.connect(immediate=True) as conn:
        store.stage_failed(conn, run_id, "Stopped.")
        assert store.progress(conn, run_id)["pages"]["failed"] == 1
        store.retry(conn, run_id)
        assert store.progress(conn, run_id)["pages"] == {"total": 4, "read": 2, "blank": 1, "failed": 0,
                                                         "waiting": 1}
        assert store.map_pages(conn, run_id)[2]["status"] == "waiting"


async def test_a_page_records_error_is_kept_with_secrets_masked(monkeypatch):
    monkeypatch.setenv("LLM_PROXY_URL", "https://gateway.internal.example/v1")
    run_id = make_reading_run()

    def answer(messages, info):
        raise RuntimeError("POST https://gateway.internal.example/v1/responses refused")

    with pytest.raises(job.ReadingFailed):     # every page fails, so the stage does
        await transcribe_only(run_id, FunctionModel(answer))

    record = json.loads(next(transcribe.records_dir(run_id).glob("page-001-*.json")).read_text(encoding="utf-8"))
    assert record["error_detail"] == "RuntimeError: POST [masked]/responses refused"
    with db.connect() as conn:
        errors = {r[0] for r in conn.execute("SELECT error FROM model_calls WHERE run_id = ?", (run_id,))}
    assert errors == {"RuntimeError: POST [masked]/responses refused"}


# A closer look at unsure pages ----------------------------------------------

def test_a_closer_look_turns_every_disagreement_into_a_doubt_and_never_changes_a_figure():
    from app.reading import closer_look
    content = {"blocks": [{"type": "paragraph", "text": "Revenue 1,284,300 Cost (45,200) Tax 3,100 Note 8"}],
               "uncertain": [{"seen": "45,?00", "reading": "45,200"}]}
    checked = closer_look.compare(dict(content), "Revenue 1,284,300\nCost (45,800) Tax (3,100) Note 8")
    assert checked["blocks"] == content["blocks"]
    # A changed digit and a changed sign are both doubts.
    assert checked["closer_look"] == {"only_first": ["(45,200)", "3,100"], "only_second": ["(3,100)", "(45,800)"]}
    assert checked["uncertain"][0] == {"seen": "45,?00", "reading": "45,200"}
    assert {"seen": "(45,200) (a closer look did not find this figure)", "reading": "(45,200)"} in checked["uncertain"]
    assert {"seen": "(45,800) (seen only on a closer look)", "reading": ""} in checked["uncertain"]


def test_readings_that_agree_add_no_doubt():
    from app.reading import closer_look
    content = {"blocks": [{"type": "paragraph", "text": "Total 1,200 and (RM 300) and ( 450 ) at RM2,500"}],
               "uncertain": [{"seen": "1?"}]}
    checked = closer_look.compare(dict(content), "Total 1200.00 and (300) and -RM450 at RM 2,500")
    assert checked["uncertain"] == [{"seen": "1?"}] and checked["closer_look"]["only_first"] == []


def test_only_a_doubt_about_a_figure_calls_for_a_closer_look():
    from app.reading import closer_look
    assert closer_look.needed({"uncertain": [{"seen": "4?,200", "reading": "45,200"}]})
    assert not closer_look.needed({"uncertain": [{"seen": "Cos?", "reading": "Cost"}]})
    assert not closer_look.needed({"uncertain": []})


async def test_a_failed_closer_look_keeps_the_first_reading_and_is_tried_again_next_time():
    calls = {"closer": 0}

    def answer(messages, info):
        if not info.output_tools:
            calls["closer"] += 1
            raise RuntimeError("the gateway dropped the call")
        return fakes.transcriber().function(messages, info)

    run_id = make_reading_run()
    await transcribe_only(run_id, fakes.FunctionModel(answer))
    with db.connect() as conn:
        keys = dict(conn.execute("SELECT page, reading_key FROM pages p JOIN documents d ON d.id = p.document_id "
                                 "WHERE d.run_id = ?", (run_id,)).fetchall())
    assert stored_pages(run_id)[3][0]["closer_look"]["error"].startswith("RuntimeError")
    assert keys[3] is None and keys[2] is not None
    again = make_reading_run()
    await transcribe_only(again, fakes.FunctionModel(answer))
    assert calls["closer"] == 2


async def test_a_page_past_the_filings_closer_look_cap_is_kept_unreused(monkeypatch):
    monkeypatch.setattr(transcribe, "MAX_CLOSER_LOOKS", 0)
    run_id = make_reading_run()
    await transcribe_only(run_id, fakes.transcriber())
    with db.connect() as conn:
        keys = dict(conn.execute("SELECT page, reading_key FROM pages p JOIN documents d ON d.id = p.document_id "
                                 "WHERE d.run_id = ?", (run_id,)).fetchall())
        sources = {r[0] for r in conn.execute("SELECT source FROM model_calls WHERE run_id = ?", (run_id,))}
    assert "closer_look" not in stored_pages(run_id)[3][0] and sources == {"transcription"}
    assert keys[3] is None and keys[2] is not None


async def test_only_an_unsure_page_gets_a_closer_look_and_its_call_is_recorded():
    run_id = make_reading_run()
    await transcribe_only(run_id, fakes.transcriber())
    pages = stored_pages(run_id)
    assert "closer_look" in pages[3][0] and "closer_look" not in pages[2][0]
    with db.connect() as conn:
        calls = conn.execute("SELECT page, COUNT(*) FROM model_calls WHERE run_id = ? GROUP BY page",
                             (run_id,)).fetchall()
    assert dict(map(tuple, calls)) == {1: 1, 2: 1, 3: 2}
    with db.connect() as conn:
        sources = {r[0] for r in conn.execute("SELECT source FROM model_calls WHERE run_id = ? AND page = 3", (run_id,))}
    assert sources == {"transcription", "closer_look"}
    from app.reading.transcribe import records_dir
    record = json.loads(next(records_dir(run_id).glob("page-003-*.json")).read_text(encoding="utf-8"))
    assert record["closer_look"]["messages"]


async def test_a_reading_is_reused_only_in_the_same_owners_runs():
    calls: list[int] = []
    first = make_reading_run()
    await transcribe_only(first, fakes.transcriber())
    make_user("ben@firm.com")
    other = make_reading_run(owner="ben@firm.com")
    await transcribe_only(other, fakes.transcriber(calls=calls))
    assert sorted(calls) == [1, 2, 3]          # another owner's readings are never used
    calls.clear()
    mine = make_reading_run()
    await transcribe_only(mine, fakes.transcriber(calls=calls))
    assert calls == []


# A page read only in part ---------------------------------------------------

FULL = {"folio": "9", "kind": "notes", "title": "Notes", "blocks": [
    {"type": "heading", "level": 1, "text": "Notes"}, {"type": "paragraph", "text": "The company leases its office. " * 40}]}
HEADING_ONLY = {**FULL, "blocks": FULL["blocks"][:1]}


def dense_run() -> int:
    """A run of one page, full of print."""
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    for line in range(40):
        page.insert_text((60, 80 + line * 16), "The company leases its office for a term of three years.", fontsize=10)
    return make_reading_run(doc.tobytes())


def answering(*answers: dict):
    """A model that gives these answers in turn, and keeps what each call was sent."""
    sent: list[str] = []

    def answer(messages, info) -> ModelResponse:
        sent.append(str(messages[-1].parts))
        return ModelResponse(parts=[ToolCallPart(info.output_tools[0].name, json.dumps(answers[len(sent) - 1]))])
    return FunctionModel(answer), sent


async def test_a_page_read_only_in_part_is_read_again_and_the_fuller_reading_is_kept():
    run_id = dense_run()
    model, sent = answering(HEADING_ONLY, FULL)

    await transcribe_only(run_id, model)

    content = stored_pages(run_id)[1][0]
    assert len(sent) == 2 and "left out most of what is printed" in sent[1]
    assert len(content["blocks"]) == 2 and "part_read" not in content
    record = json.loads(next(transcribe.records_dir(run_id).glob("page-001-*.json")).read_text(encoding="utf-8"))
    assert len(record["calls"]) == 2 and record["read_again"]["messages"]   # both readings are kept


@pytest.mark.parametrize("second", [HEADING_ONLY, {"kind": "nonsense"}])
async def test_a_page_still_read_only_in_part_is_kept_and_said_to_be(second):
    run_id = dense_run()
    model, _ = answering(HEADING_ONLY, second, second)

    await transcribe_only(run_id, model)

    content = stored_pages(run_id)[1][0]
    assert content["part_read"] is True and content["blocks"][0]["text"] == "Notes"
    assert "Only part of this page was read" in as_reading(content)
    with db.connect() as conn:
        assert "only part of it was read, so view the page" in page_index(store.map_pages(conn, run_id),
                                                                          store.page_contents(conn, run_id))
        assert conn.execute("SELECT reading_key FROM pages JOIN documents d ON d.id = document_id "
                            "WHERE d.run_id = ?", (run_id,)).fetchone()[0] is None   # a later run reads it again
    messages = [e["message"] for e in __import__("app.runs.events", fromlist=["x"]).list_events(run_id=run_id)]
    assert "Page 1 could not be read in full." in messages


async def test_a_page_whose_print_cannot_be_measured_keeps_its_reading(monkeypatch):
    def broken(*_):
        raise RuntimeError("no picture")
    monkeypatch.setattr(part_read.pdf_viewer, "print_marks", broken)
    run_id = make_reading_run()
    await transcribe_only(run_id, fakes.transcriber())
    assert stored_pages(run_id)[2][0]["kind"] == "statement"


def test_a_pdfs_own_text_shows_what_a_reading_left_out():
    """Half of a typed page lost is too much print read for the picture to tell, but not for the text."""
    text = "The company leases its office. " * 40
    third = {**FULL, "blocks": [{"type": "paragraph", "text": "The company leases its office. " * 14}]}
    assert part_read.is_part_read(third, marks=8000, own_text=text)
    assert not part_read.is_part_read(third, marks=8000)
    assert not part_read.is_part_read(FULL, marks=8000, own_text=text)
    assert not part_read.is_part_read(FULL, marks=8000, own_text="Certified true copy")   # a stamp on a scan


def test_a_pale_copy_measures_like_a_dark_one(tmp_path):
    def marks(ink: float, paper: float) -> int:
        doc = pymupdf.open()
        page = doc.new_page(width=595, height=842)
        page.draw_rect(page.rect, color=(paper,) * 3, fill=(paper,) * 3)
        for line in range(40):
            page.insert_text((60, 80 + line * 16), "The company leases its office for a term of three years.",
                             fontsize=10, color=(ink,) * 3)
        path = tmp_path / f"{ink}-{paper}.pdf"
        doc.save(path)
        return pdf_viewer.print_marks(str(path), 1)
    dark = marks(0, 1)
    assert dark > part_read.MIN_MARKS and abs(marks(0.68, 0.94) - dark) < dark * 0.1


async def test_a_page_read_whole_is_read_once():
    run_id = dense_run()
    model, sent = answering(FULL)

    await transcribe_only(run_id, model)

    assert len(sent) == 1
