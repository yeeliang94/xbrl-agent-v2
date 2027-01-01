"""How the shared loop orders an agent's tools and reads calls whose shape is off."""
from __future__ import annotations

import asyncio
import time

import pytest
from pydantic import BaseModel
from pydantic_ai.messages import ModelResponse, TextPart, ToolCallPart
from pydantic_ai.models.function import FunctionModel

from app.agents import loop


class Item(BaseModel):
    note_id: int
    block: str
    bold: bool = False


class Gap(BaseModel):
    note: str = ""
    reason: str


async def _calls(calls: list[ToolCallPart], tools: list) -> loop.AgentOutcome:
    def model(messages, _info):
        return ModelResponse(parts=calls if len(messages) == 1 else [TextPart("Done.")])
    return await loop.run_agent(loop.AgentSpec(name="t", model_id="gpt-6-luna", instructions="x", tools=tools),
                                "Go.", model=FunctionModel(model))


async def test_a_check_asked_for_beside_a_save_sees_the_save():
    state, seen = {"saved": False}, []

    def save() -> str:
        """Save."""
        time.sleep(0.05)
        state["saved"] = True
        return "ok"

    async def preview() -> str:
        """Preview."""
        seen.append(state["saved"])
        return "ok"

    await _calls([ToolCallPart("save", {}), ToolCallPart("preview", {})], [save, preview])
    assert seen == [True]


async def test_looking_at_pages_still_runs_side_by_side():
    together = asyncio.Barrier(2)

    async def view_pages(page: int) -> str:
        """View."""
        await asyncio.wait_for(together.wait(), 2)
        return "ok"

    outcome = await _calls([ToolCallPart("view_pages", {"page": 1}), ToolCallPart("view_pages", {"page": 2})],
                           [view_pages])
    assert outcome.tool_errors == []


@pytest.mark.parametrize("args", [
    {"note_id": 7, "block": "p1b1", "bold": True},                               # one item, without its list
    {"note_id": 7, "changes": [{"block": "p1b1", "bold": True}]},                # a value for every item, given once
    {"note_id": 7, "changes": [{"note_id": 7, "block": "p1b1", "bold": True}]},  # said twice
    {"changes": '[{"note_id": 7, "block": "p1b1", "bold": true}]'},              # a list sent as text
    {"changes": {"note_id": 7, "block": "p1b1", "bold": True}, "note": "Bold."},
])
async def test_a_call_with_a_plain_meaning_is_put_in_shape(args):
    got = []

    def set_look(changes: list[Item]) -> str:
        """Set."""
        got.extend(changes)
        return "ok"

    outcome = await _calls([ToolCallPart("set_look", args)], [set_look])
    assert got == [Item(note_id=7, block="p1b1", bold=True)]
    assert outcome.refused_calls == []


async def test_a_tools_error_is_logged_with_what_caused_it_and_without_its_words(caplog):
    def look_up() -> str:
        """Look."""
        try:
            raise KeyError("Quill" + "feather")
        except KeyError as exc:
            raise RuntimeError("Quill" + "feather") from exc

    await _calls([ToolCallPart("look_up", {})], [look_up])
    assert "Caused by: " in caplog.text and "KeyError" in caplog.text and "Quillfeather" not in caplog.text


async def test_a_value_that_disagrees_is_refused_and_counted():
    def set_look(changes: list[Item]) -> str:
        """Set."""
        raise AssertionError("never reached")

    outcome = await _calls([ToolCallPart("set_look", {"note_id": 8, "changes": [{"note_id": 7, "block": "b"}]})],
                           [set_look])
    assert len(outcome.refused_calls) == 1 and outcome.refused_calls[0].startswith("set_look:")


async def test_a_status_line_never_becomes_a_note_number():
    got = []

    def report_gap(gaps: list[Gap]) -> str:
        """Report."""
        got.extend(gaps)
        return "ok"

    await _calls([ToolCallPart("report_gap", {"gaps": [{"reason": "Missing."}], "note": "Reporting a gap."})],
                 [report_gap])
    assert got == [Gap(note="", reason="Missing.")]
