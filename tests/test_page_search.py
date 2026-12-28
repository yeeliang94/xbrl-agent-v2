"""Page search finds an amount however a statement prints it, and lists pages read with doubts."""
import json
from types import SimpleNamespace

import pytest

from app.agents import page_question, pages


def _ctx(contents):
    deps = pages.PageSource(run_id=1, pdf_path="x.pdf", page_count=9, contents=contents)
    return SimpleNamespace(deps=deps)


def _page(text, uncertain=()):
    return {"kind": "statement", "folio": None, "rotation": 0,
            "blocks": [{"type": "paragraph", "text": text}], "uncertain": list(uncertain)}


CONTENTS = {3: _page("Trade payables 8 (45,200) 39,100"), 4: _page("Revenue 1,284,300 1,102,000"),
            5: _page("Note 8 payables 45200.00", [{"seen": "4S,200", "reading": "45,200"}])}


@pytest.mark.parametrize("asked", ["45200", "45,200", "(45,200)", "-45,200", "45,200.00"])
def test_an_amount_is_found_however_it_is_printed(asked):
    found = pages.search_pages(_ctx(CONTENTS), asked)
    assert "2 page(s)" in found and "PDF page 3" in found and "PDF page 5" in found


def test_a_number_matches_whole_amounts_only():
    assert "No transcription holds" in pages.search_pages(_ctx(CONTENTS), "284")
    assert "PDF page 4" in pages.search_pages(_ctx(CONTENTS), "1284300")


def test_words_are_still_found_and_doubtful_pages_can_be_listed():
    assert "PDF page 3" in pages.search_pages(_ctx(CONTENTS), "trade payables")
    listed = pages.search_pages(_ctx(CONTENTS), unsure=True)
    assert "1 page(s)" in listed and "PDF page 5" in listed and "4S,200" in listed
    assert "PDF page 3" not in pages.search_pages(_ctx(CONTENTS), "45200", unsure=True)


def test_an_empty_search_is_refused_in_a_sentence():
    assert pages.search_pages(_ctx(CONTENTS), "") == "Search for at least two characters, or a number."


async def test_a_page_question_is_answered_in_words_and_recorded(monkeypatch, tmp_path):
    from pydantic_ai.messages import ModelResponse, TextPart
    from pydantic_ai.models.function import FunctionModel

    from app import db
    from app.models import factory
    from tests import reading_fakes as fakes
    from tests.test_reading_pages import make_reading_run

    run_id = make_reading_run()
    pdf = tmp_path / "t.pdf"
    pdf.write_bytes(fakes.build_pdf())
    asked = []

    def answer(messages, info):
        asked.append(messages[-1].parts[-1].content)
        return ModelResponse(parts=[TextPart("Under the 2021 column, (300).")])
    monkeypatch.setattr(factory, "build_model", lambda model_id: FunctionModel(answer))
    deps = pages.PageSource(run_id=run_id, pdf_path=str(pdf), page_count=4, contents={})

    said = await page_question.ask_about_page(SimpleNamespace(deps=deps), 2, "Which column holds trade payables?")

    assert said == "About PDF page 2: Under the 2021 column, (300)."
    assert "Question: Which column holds trade payables?" in asked[0][0]
    with db.connect() as conn:
        rows = conn.execute("SELECT source, page FROM model_calls WHERE run_id = ?", (run_id,)).fetchall()
    assert [tuple(r) for r in rows] == [("page_question", 2)]
    from app.utils.paths import output_dir
    kept = json.loads(next((output_dir() / "transcripts" / f"run-{run_id}").glob("page_question-*.json")).read_text())
    assert kept["question"] == "Which column holds trade payables?" and kept["messages"]

    # The Reports agent counts an answered page as opened, so it may cite it.
    from app.reports import tools as report_tools
    report_deps = SimpleNamespace(**vars(deps), opened=set())
    report_deps.rotation, report_deps.folio = deps.rotation, deps.folio
    await report_tools.ask_about_page(SimpleNamespace(deps=report_deps), 2, "Who signed the report?")
    assert report_deps.opened == {2}


async def test_a_page_question_outside_the_document_is_refused_in_a_sentence():
    deps = pages.PageSource(run_id=1, pdf_path="x.pdf", page_count=4, contents={})
    said = await page_question.ask_about_page(SimpleNamespace(deps=deps), 9, "What is the total?")
    assert said == "Page 9 is outside the document, which has 4 pages."


@pytest.mark.parametrize("asked", ["45200", "45,200"])
def test_an_amount_touching_a_currency_or_prose_punctuation_is_found(asked):
    contents = {7: _page("Revenue rose to RM45,200, against RM39,100, at 31.12.2021.")}
    assert "PDF page 7" in pages.search_pages(_ctx(contents), asked)
    assert "PDF page 7" in pages.search_pages(_ctx(contents), "2021")
    assert "No transcription holds" in pages.search_pages(_ctx(contents), "200")


async def test_one_agents_page_questions_share_one_model_client(monkeypatch, tmp_path):
    from pydantic_ai.messages import ModelResponse, TextPart
    from pydantic_ai.models.function import FunctionModel

    from app.models import factory
    from tests import reading_fakes as fakes
    from tests.test_reading_pages import make_reading_run

    pdf = tmp_path / "t.pdf"
    pdf.write_bytes(fakes.build_pdf())
    built = []

    def build(model_id):
        built.append(model_id)
        return FunctionModel(lambda messages, info: ModelResponse(parts=[TextPart("(300).")]))
    monkeypatch.setattr(factory, "build_model", build)
    deps = pages.PageSource(run_id=make_reading_run(), pdf_path=str(pdf), page_count=4, contents={})

    for page in (1, 2):
        await page_question.ask_about_page(SimpleNamespace(deps=deps), page, "What is the total here?")
    assert len(built) == 1


@pytest.mark.parametrize("printed", ["45200", "45,200", "(45,200)", "-45,200", "−45,200", "45,200.00"])
def test_the_file_the_pages_and_as_printed_agree_on_an_amount(printed):
    from app.documents.reading_copy import parse_amount
    from app.reading.amounts import amount_key
    from app.reading.printed import is_amount

    assert amount_key(printed) == "45200" and abs(parse_amount(printed)) == 45200 and is_amount(printed)


@pytest.mark.parametrize("cell", ["12, 13", "2021 2020", "1,234 5,678", "12 13", "Note 4"])
def test_several_numbers_in_one_cell_are_not_one_amount(cell):
    from app.reading.printed import is_amount

    assert not is_amount(cell)


@pytest.mark.parametrize("cell", ["( RM 1,234 )", "(1,234", "1,234)", "- RM 1,234", "RM 1,234"])
def test_an_amount_with_spaces_a_currency_or_half_a_bracket_is_still_an_amount(cell):
    from app.reading import printed

    assert printed.is_amount(cell) and printed._value(cell) == 1234


def test_a_percentage_and_a_nil_dash_still_read_as_before():
    from app.documents.reading_copy import looks_numeric, parse_amount
    from app.reading.printed import is_amount

    assert parse_amount("12.5%") == 0.125 and parse_amount("(1,234)") == -1234 and looks_numeric("—")
    assert parse_amount("( 1,234 )") == -1234
    assert is_amount("( RM 1,234 )") and is_amount("nil") and not is_amount("2021")


async def test_a_failed_page_question_records_the_masked_error_and_returns_a_plain_sentence(monkeypatch, tmp_path):
    from pydantic_ai.models.function import FunctionModel

    from app.agents import loop
    from app.models import factory
    from app.utils.paths import output_dir
    from tests import reading_fakes as fakes
    from tests.test_reading_pages import make_reading_run

    monkeypatch.setenv("LLM_PROXY_URL", "https://secret-gateway.example/v1")
    run_id = make_reading_run()
    pdf = tmp_path / "t.pdf"
    pdf.write_bytes(fakes.build_pdf())

    def broken(messages, info):
        raise RuntimeError("POST https://secret-gateway.example/v1/responses refused")
    monkeypatch.setattr(factory, "build_model", lambda model_id: FunctionModel(broken))
    deps = pages.PageSource(run_id=run_id, pdf_path=str(pdf), page_count=4, contents={})

    with loop.recording(loop.CallLog(run_id, "reports", "gpt-6-luna")):
        said = await page_question.ask_about_page(SimpleNamespace(deps=deps), 2, "What is the total?")

    assert said == "The page could not be asked about; view page 2 instead."
    kept = json.loads(next((output_dir() / "transcripts" / f"run-{run_id}").glob("page_question-*.json")).read_text())
    assert kept["answer"] is None and kept["error"] == "RuntimeError: POST [masked]/responses refused"
    from app import db
    with db.connect() as conn:
        rows = conn.execute("SELECT source, agent FROM model_calls WHERE run_id = ?", (run_id,)).fetchall()
    assert [tuple(r) for r in rows] == [("page_question", "Reports")]
