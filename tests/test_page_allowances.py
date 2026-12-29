"""What one agent run may ask of the pages: every call in one reply counts as one step, so the step limit alone
does not bound the paid questions or the pictures."""
from __future__ import annotations

import pytest
from pydantic_ai.exceptions import ModelHTTPError
from pydantic_ai.messages import BinaryContent, ModelResponse, TextPart, ToolCallPart
from pydantic_ai.models.function import FunctionModel

from app.agents import loop, page_question, pages, resume
from app.models import factory
from app.utils.file_worker import NotRead
from tests import reading_fakes as fakes
from tests.test_reading_pages import make_reading_run


@pytest.fixture
def deps(tmp_path):
    pdf = tmp_path / "t.pdf"
    pdf.write_bytes(fakes.build_pdf())
    run_id = make_reading_run()
    return lambda: pages.PageSource(run_id=run_id, pdf_path=str(pdf), page_count=4, contents={})


@pytest.fixture
def paid(monkeypatch):
    calls = []

    def answer(messages, info):
        calls.append(1)
        return ModelResponse(parts=[TextPart("(300).")])
    monkeypatch.setattr(factory, "build_model", lambda model_id: FunctionModel(answer))
    return calls


def questions(count):
    return [ToolCallPart("ask_about_page", {"page": 1 + i % 3, "question": f"What is on line {i}?"}) for i in range(count)]


def views(count):
    return [ToolCallPart("view_pages", {"pages": [1, 2, 3]}) for _ in range(count)]


async def run(deps, replies, *, resumed=None):
    """An agent that sends `replies` one after another. Returns the outcome and what each request held."""
    seen, left = [], iter(replies)

    def script(messages, info):
        seen.append(list(messages))
        reply = next(left)
        if isinstance(reply, BaseException):
            raise reply
        return ModelResponse(parts=reply if isinstance(reply, list) else [TextPart(reply)])
    spec = loop.AgentSpec(name="t", model_id="gpt-6-luna", instructions="x", max_steps=5, resume=resumed,
                          tools=[page_question.ask_about_page, pages.view_pages, pages.zoom_page])
    return await loop.run_agent(spec, "Go.", deps=deps, model=FunctionModel(script), run_id=deps.run_id), seen


def pictures(messages) -> int:
    return sum(isinstance(item, BinaryContent) for m in messages for p in m.parts
               for item in (p.content if isinstance(getattr(p, "content", None), list) else []))


async def test_page_questions_stop_being_paid_for_at_the_allowance(deps, paid):
    outcome, seen = await run(deps(), [questions(15), questions(15), "Done."])
    assert outcome.status == loop.COMPLETED
    assert len(paid) == pages.MAX_QUESTIONS
    assert "look at the page yourself with view_pages" in str(seen[-1])


async def test_one_reply_brings_in_a_bounded_number_of_pictures_and_the_next_starts_afresh(deps):
    zoom = ToolCallPart("zoom_page", {"page": 1, "left": 0, "top": 0, "right": 1, "bottom": 1})
    outcome, seen = await run(deps(), [views(20) + [zoom], [zoom], "Done."])
    assert outcome.status == loop.COMPLETED
    assert pictures(seen[1]) == pages.MAX_PICTURES
    assert "ask for more in your next reply" in str(seen[1])
    assert pictures(seen[2]) == pages.MAX_PICTURES + 1


async def test_an_interrupted_agent_carries_on_with_the_questions_it_had_left(deps, paid):
    work = resume.Resume("work-1")
    await run(deps(), [questions(15), ModelHTTPError(401, "m")], resumed=work)
    assert len(paid) == 15
    await run(deps(), [questions(15), "Done."], resumed=work)
    assert len(paid) == pages.MAX_QUESTIONS


async def test_a_page_that_cannot_be_drawn_is_said_plainly_and_the_agent_goes_on(deps, monkeypatch):
    def fail(*args, **kwargs):
        raise NotRead()
    monkeypatch.setattr(pages.pdf_viewer, "render_page_jpeg", fail)
    zoom = [ToolCallPart("zoom_page", {"page": 1, "left": 0, "top": 0, "right": 1, "bottom": 0.5})]
    outcome, seen = await run(deps(), [views(1) + zoom, "Done."])
    assert outcome.status == loop.COMPLETED
    assert str(seen[-1]).count("could not be drawn, so read its transcription") == 4
