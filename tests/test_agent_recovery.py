"""An agent run survives a busy database, a short outage and a hung call, and carries on after an interruption."""
from __future__ import annotations

import asyncio
import contextlib
import json
import sqlite3

import pytest
from pydantic_ai.exceptions import ModelConnectionError, ModelHTTPError
from pydantic_ai.messages import ModelResponse, TextPart, ToolCallPart
from pydantic_ai.models.function import FunctionModel

from app import db
from app.agents import loop, resilience, resume, stopping
from app.runs.events import list_events
from tests.conftest import make_user


@pytest.fixture
def run_id():
    make_user("owner@example.com")
    with db.connect() as conn:
        return int(conn.execute("INSERT INTO runs(status, owner_email, created_at, updated_at) VALUES "
                                "('extracting', 'owner@example.com', ?, ?)", (db.now(), db.now())).lastrowid)


def add(a: int, b: int) -> int:
    """Add two numbers."""
    return a + b


def _spec(**more) -> loop.AgentSpec:
    return loop.AgentSpec(**{"name": "t", "model_id": "gpt-6-luna", "instructions": "x", "tools": [add], **more})


def _steps(count: int, seen: list | None = None):
    """A model that adds `count` times, then answers."""
    def model(messages, _info):
        if seen is not None:
            seen.append(messages)
        done = sum(isinstance(m, ModelResponse) for m in messages)
        return ModelResponse(parts=[ToolCallPart("add", {"a": done, "b": 1})] if done < count else [TextPart("Done.")])
    return model


async def test_a_busy_database_does_not_end_the_run(monkeypatch):
    monkeypatch.setattr(stopping, "STOP_POLL_SECONDS", 0.01)

    async def slow(messages, info):
        await asyncio.sleep(0.05)
        return _steps(2)(messages, info)

    def stop():
        raise sqlite3.OperationalError("database is locked")

    outcome = await loop.run_agent(_spec(), "Go.", model=FunctionModel(slow), should_stop=stop)
    assert outcome.status == loop.COMPLETED


def _failing(errors: dict[int, Exception], count: int = 4):
    """`_steps`, with the calls numbered in `errors` failing."""
    calls, answer = [0], _steps(count)

    def model(messages, info):
        calls[0] += 1
        if calls[0] in errors:
            raise errors[calls[0]]
        return answer(messages, info)
    return model


async def test_an_outage_of_minutes_is_waited_out(monkeypatch):
    waits = []

    async def sleep(seconds):
        waits.append(seconds)
    monkeypatch.setattr(resilience, "sleep_retry", sleep)
    down = {n: ModelConnectionError("m", "down") for n in range(3, 10)}
    outcome = await loop.run_agent(_spec(), "Go.", model=FunctionModel(_failing(down)))
    assert outcome.status == loop.COMPLETED
    assert len(waits) == 7 and sum(waits) > 200
    assert any("not answering" in e["message"] for e in list_events())


async def test_an_outage_that_does_not_end_is_given_up(monkeypatch):
    waits = []

    async def sleep(seconds):
        waits.append(seconds)
    monkeypatch.setattr(resilience, "sleep_retry", sleep)
    down = {n: ModelConnectionError("m", "down") for n in range(2, 500)}
    outcome = await loop.run_agent(_spec(), "Go.", model=FunctionModel(_failing(down)))
    assert outcome.status == loop.FAILED and sum(waits) <= resilience.OUTAGE_PATIENCE


@pytest.mark.parametrize("errors", [
    {n: ModelConnectionError("m", "down") for n in range(1, 50)},      # never answered: the address may be wrong
    {n: ModelHTTPError(500, "m") for n in range(2, 50)},               # the service answers, with an error
])
async def test_other_failures_are_reported_after_three_more_tries(errors):
    outcome = await loop.run_agent(_spec(), "Go.", model=FunctionModel(_failing(errors)))
    assert outcome.status == loop.FAILED
    assert outcome.calls == min(errors) - 1 + 1 + len(resilience.RETRY_WAITS)


async def test_a_hung_call_is_cut_off_and_sent_again():
    calls = [0]

    async def model(messages, info):
        calls[0] += 1
        if calls[0] == 1:
            await asyncio.sleep(30)
        return ModelResponse(parts=[TextPart("Done.")])

    outcome = await loop.run_agent(_spec(call_limits=(0.05, 5)), "Go.", model=FunctionModel(model))
    assert outcome.status == loop.COMPLETED and calls[0] == 2


async def test_calls_under_way_are_limited_for_the_whole_server(monkeypatch):
    monkeypatch.setattr(resilience, "MAX_CALLS", 2)
    now, most = [0], [0]

    async def model(messages, info):
        now[0] += 1
        most[0] = max(most[0], now[0])
        await asyncio.sleep(0.02)
        now[0] -= 1
        return ModelResponse(parts=[TextPart("Done.")])

    await asyncio.gather(*(loop.run_agent(_spec(), "Go.", model=FunctionModel(model)) for _ in range(6)))
    assert most[0] == 2


async def test_an_interrupted_agent_carries_on_from_its_last_turn(run_id):
    spec = _spec(resume=resume.Resume("work-1", "Saved now: nothing."))
    refused = {n: ModelHTTPError(503, "m") for n in range(4, 500)}
    first = await loop.run_agent(spec, "Go.", model=FunctionModel(_failing(refused)), run_id=run_id)
    assert first.status == loop.FAILED and first.steps == 4

    seen: list = []
    second = await loop.run_agent(spec, "Go.", model=FunctionModel(_steps(4, seen)), run_id=run_id)
    assert second.status == loop.COMPLETED
    assert second.steps == 2   # the three turns done before are not done again
    text = str(seen[0])
    assert "Go." in text and resume.INTERRUPTED[:30] in text and "Saved now: nothing." in text

    seen.clear()   # finished, so the same work asked for again starts afresh
    await loop.run_agent(spec, "Go.", model=FunctionModel(_steps(1, seen)), run_id=run_id)
    assert resume.INTERRUPTED[:30] not in str(seen[0])


async def test_an_interruption_during_carried_on_work_loses_nothing(run_id):
    spec = _spec(resume=resume.Resume("work-1"))
    for fail_at in (3, 2):
        down = {n: ModelHTTPError(503, "m") for n in range(fail_at, 500)}
        await loop.run_agent(spec, "Go.", model=FunctionModel(_failing(down, 9)), run_id=run_id)
    seen: list = []
    await loop.run_agent(spec, "Go.", model=FunctionModel(_steps(4, seen)), run_id=run_id)
    assert sum(isinstance(m, ModelResponse) for m in seen[0]) == 3


async def test_a_cancelled_run_is_taken_up_but_changed_work_starts_afresh(run_id):
    spec = _spec(resume=resume.Resume("setup-1"))
    here = asyncio.Event()

    async def hangs(messages, info):
        if sum(isinstance(m, ModelResponse) for m in messages) == 2:
            here.set()
            await asyncio.sleep(30)
        return _steps(4)(messages, info)

    task = asyncio.create_task(loop.run_agent(spec, "Go.", model=FunctionModel(hangs), run_id=run_id))
    await here.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    seen: list = []
    changed = _spec(resume=resume.Resume("setup-2"))
    await loop.run_agent(changed, "Go.", model=FunctionModel(_steps(1, seen)), run_id=run_id)
    assert len(seen[0]) == 1
    seen.clear()
    await loop.run_agent(spec, "Go.", model=FunctionModel(_steps(4, seen)), run_id=run_id)
    assert sum(isinstance(m, ModelResponse) for m in seen[0]) == 2


async def test_waiting_for_the_service_does_not_use_up_the_agents_time(monkeypatch):
    async def sleep(_seconds):
        await asyncio.sleep(0.4)
    monkeypatch.setattr(resilience, "sleep_retry", sleep)
    down = {3: ModelConnectionError("m", "down")}
    outcome = await loop.run_agent(_spec(max_seconds=0.35), "Go.", model=FunctionModel(_failing(down)))
    assert outcome.status == loop.COMPLETED

    async def hangs(messages, info):
        await asyncio.sleep(30)
    outcome = await loop.run_agent(_spec(max_seconds=0.1), "Go.", model=FunctionModel(hangs))
    assert outcome.status == loop.TIME_LIMIT   # a slow answer still counts


async def test_a_free_place_goes_to_the_filing_with_the_fewest_calls_under_way():
    gate, order, done = resilience._Gate(2), [], asyncio.Event()

    async def call(filing):
        async with gate.place(filing):
            order.append(filing)
            await done.wait()
    tasks = [asyncio.create_task(call(f)) for f in (1, 1, 1, 1, 2)]
    await asyncio.sleep(0)
    assert order == [1, 1]
    tasks[2].cancel()          # one that gives up its turn costs the others nothing
    tasks[0].cancel()
    await asyncio.sleep(0.01)
    assert order == [1, 1, 2]
    done.set()
    await asyncio.gather(*tasks, return_exceptions=True)
    assert order == [1, 1, 2, 1] and gate.free == 2 and not gate.busy


def test_an_unreadable_kept_conversation_never_reaches_the_log(run_id, caplog):
    turns = resume.SavedTurns(run_id, "t", resume.Resume("w"), "m", "x", [])
    turns.folder.mkdir(parents=True)
    (turns.folder / "turn-0001.json").write_text(json.dumps(
        {"mark": turns.mark, "from": 0, "messages": [{"kind": "SECRET WORDS"}]}))
    assert turns.load() is None
    assert "could not be read" in caplog.text and "SECRET" not in caplog.text


@pytest.mark.parametrize("cancelled", [False, True])
async def test_a_stop_while_a_call_waits_its_turn_ends_cleanly_and_frees_its_place(monkeypatch, cancelled):
    monkeypatch.setattr(stopping, "STOP_POLL_SECONDS", 0.01)
    gate = resilience._Gate(1)
    monkeypatch.setattr(resilience, "_gate", lambda: gate)
    ended: list = []
    place = gate.place

    @contextlib.asynccontextmanager
    async def watched(filing):
        try:
            async with place(filing):
                yield
        except BaseException as exc:
            ended.append(type(exc))
            raise
    async with place("another filing"):
        monkeypatch.setattr(gate, "place", watched)
        stop = [False]
        task = asyncio.create_task(loop.run_agent(_spec(), "Go.", model=FunctionModel(_steps(1)),
                                                  should_stop=lambda: stop[0]))
        while not gate.queue:
            await asyncio.sleep(0.01)
        if cancelled:
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
        else:
            stop[0] = True
            assert (await task).status == loop.STOPPED
    assert ended == [asyncio.CancelledError] and gate.free == 1
