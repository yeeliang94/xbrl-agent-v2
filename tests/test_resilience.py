"""Tests for proxy timeouts, retry backoff (including Retry-After), cache-key fallback, and tool error context."""
from __future__ import annotations

from types import SimpleNamespace

import pytest
from pydantic_ai.exceptions import ModelConnectionError, ModelHTTPError, ModelQuotaExceededError
from pydantic_ai.messages import ModelResponse, TextPart, ThinkingPart, ToolCallPart
from pydantic_ai.models.function import AgentInfo, FunctionModel

from app.agents import loop, resilience
from app.models import factory
from app.runs.events import list_events


def test_factory_builds_split_timeout_and_zero_sdk_retries(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "openai-key")
    model = factory.build_model("gpt-6-luna")
    client = model.client
    assert client.timeout.connect == 30.0
    assert client.timeout.write == 120.0
    assert client.timeout.read == 600.0
    assert client.max_retries == 0


def test_factory_sends_cache_settings_on_both_setups(monkeypatch):
    for url in ("", "https://gateway.example/v1"):
        monkeypatch.setenv("LLM_PROXY_URL", url)
        settings = factory.model_settings("gpt-6-luna", cache_key="run-42-figures")
        assert settings["openai_prompt_cache_key"] == "run-42-figures"
        assert settings["openai_cache_instructions"] is True


def test_claude_direct_caches_a_conversation_but_not_a_one_call_agent(monkeypatch):
    monkeypatch.setenv("LLM_PROXY_URL", "")
    settings = factory.model_settings("claude-haiku-5-5", thinking="medium")
    assert settings["anthropic_cache"] is True
    assert settings["anthropic_cache_instructions"] is True
    one_call = factory.model_settings("claude-haiku-5-5", cache_history=False)
    assert "anthropic_cache" not in one_call and one_call["anthropic_cache_instructions"] is True


def test_page_reading_is_a_one_call_agent(monkeypatch):
    from app.reading import transcribe
    seen = {}
    real = factory.model_settings
    monkeypatch.setattr(factory, "model_settings", lambda *a, **k: seen.update(k) or real(*a, **k))
    transcribe.build_agent("claude-haiku-5-5", FunctionModel(lambda m, i: ModelResponse(parts=[TextPart("x")])),
                           run_id=7)
    assert seen["cache_history"] is False and seen["cache_key"] == "run-7-transcription"


def test_claude_cache_writes_cost_a_quarter_more_and_openai_writes_nothing():
    from app.models import usage
    base = usage.cost_usd("claude-haiku-5-5", 1_000_000, 0, 0)
    assert usage.cost_usd("claude-haiku-5-5", 1_000_000, 0, 0, 1_000_000) == pytest.approx(base * 1.25)
    assert usage.cost_usd("gpt-6-luna", 1_000_000, 0, 0, 1_000_000) == usage.cost_usd("gpt-6-luna", 1_000_000, 0, 0)


def test_retryable_status_codes_and_retry_after():
    assert resilience.is_retryable(ModelConnectionError("gpt-6-luna", "drop"))
    assert resilience.is_retryable(ModelHTTPError(408, "gpt-6-luna"))
    assert resilience.is_retryable(ModelHTTPError(409, "gpt-6-luna"))
    assert resilience.is_retryable(ModelHTTPError(429, "gpt-6-luna"))
    assert resilience.is_retryable(ModelHTTPError(503, "gpt-6-luna"))
    assert not resilience.is_retryable(ModelHTTPError(400, "gpt-6-luna"))
    assert not resilience.is_retryable(ModelHTTPError(403, "gpt-6-luna"))
    assert not resilience.is_retryable(ModelQuotaExceededError("gpt-6-luna", "out"))

    class _Cause(Exception):
        def __init__(self, header: str):
            self.response = SimpleNamespace(headers={"Retry-After": header})

    err = ModelHTTPError(429, "gpt-6-luna")
    err.__cause__ = _Cause("12.5")
    assert resilience.retry_delay(err, 0) == 12.5

    huge = ModelHTTPError(429, "gpt-6-luna")
    huge.__cause__ = _Cause("999")
    assert resilience.retry_delay(huge, 0) == 60.0


async def test_loop_retries_transient_error_and_succeeds(monkeypatch):
    sleeps: list[float] = []

    async def fake_sleep(s: float) -> None:
        sleeps.append(s)

    monkeypatch.setattr(resilience, "sleep_retry", fake_sleep)
    attempts = 0

    def flaky(messages, info: AgentInfo) -> ModelResponse:
        nonlocal attempts
        attempts += 1
        if attempts < 3:
            raise ModelHTTPError(503, "gpt-6-luna", body={"error": "busy"})
        return ModelResponse(parts=[ThinkingPart(content="**Checking totals**\nDetails."), TextPart("Done.")])

    spec = loop.AgentSpec(name="test", model_id="gpt-6-luna", instructions="Be brief.")
    outcome = await loop.run_agent(spec, "Go.", model=FunctionModel(flaky))
    assert outcome.status == loop.COMPLETED
    assert outcome.output == "Done."
    assert attempts == 3
    assert len(sleeps) == 2
    assert 1.6 <= sleeps[0] <= 2.4
    assert 8.0 <= sleeps[1] <= 12.0


@pytest.mark.parametrize("refused", ["prompt_cache_key", "prompt_cache_breakpoint"])
async def test_a_refused_cache_setting_is_dropped_for_every_later_agent(refused):
    seen: list[tuple] = []

    def gateway(messages, info: AgentInfo) -> ModelResponse:
        settings = info.model_settings or {}
        sent = (settings.get("openai_prompt_cache_key"), settings.get("openai_cache_instructions"))
        seen.append(sent)
        if any(sent):
            raise ModelHTTPError(400, "gpt-6-luna", body={"error": f"Unrecognized request argument: {refused}"})
        return ModelResponse(parts=[TextPart("OK")])

    spec = loop.AgentSpec(name="test", model_id="gpt-6-luna", instructions="Be brief.")
    agent, _ = loop.build_agent(spec, model=FunctionModel(gateway), cache_key="run-9-test")
    assert (await agent.run("Go.")).output == "OK"
    assert seen == [("run-9-test", True), (None, None)]

    seen.clear()   # a second agent never sends them: one refused call per server start, not per agent
    agent, _ = loop.build_agent(spec, model=FunctionModel(gateway), cache_key="run-9-other")
    assert (await agent.run("Go.")).output == "OK"
    assert seen == [(None, None)]


@pytest.mark.parametrize("message", ["Input is too long.", "Unsupported value: prompt_cache_options.ttl"])
async def test_other_bad_requests_are_not_mistaken_for_a_cache_refusal(message):
    def gateway(messages, info: AgentInfo) -> ModelResponse:
        raise ModelHTTPError(400, "gpt-6-luna", body={"error": message})

    spec = loop.AgentSpec(name="test", model_id="gpt-6-luna", instructions="Be brief.")
    agent, _ = loop.build_agent(spec, model=FunctionModel(gateway), cache_key="run-9-test")
    with pytest.raises(ModelHTTPError):
        await agent.run("Go.")
    assert resilience._cache_settings_refused is False


async def test_a_refusal_is_remembered_only_once_a_call_without_the_settings_works(caplog):
    def gateway(messages, info: AgentInfo) -> ModelResponse:
        raise ModelHTTPError(400, "gpt-6-luna", body={"error": "Unknown prompt_cache_key; echoed: Revenue 1,284,300"})

    spec = loop.AgentSpec(name="test", model_id="gpt-6-luna", instructions="Be brief.")
    agent, _ = loop.build_agent(spec, model=FunctionModel(gateway), cache_key="run-9-test")
    with pytest.raises(ModelHTTPError):
        await agent.run("Go.")
    assert resilience._cache_settings_refused is False


async def test_the_refusal_warning_never_quotes_the_gateway(caplog):
    def gateway(messages, info: AgentInfo) -> ModelResponse:
        if (info.model_settings or {}).get("openai_prompt_cache_key"):
            raise ModelHTTPError(400, "gpt-6-luna", body={"error": "Unknown prompt_cache_key; echoed: Revenue 1,284,300"})
        return ModelResponse(parts=[TextPart("OK")])

    spec = loop.AgentSpec(name="test", model_id="gpt-6-luna", instructions="Be brief.")
    agent, _ = loop.build_agent(spec, model=FunctionModel(gateway), cache_key="run-9-test")
    with caplog.at_level("WARNING"):
        assert (await agent.run("Go.")).output == "OK"
    assert "refused the prompt cache settings (HTTP 400)" in caplog.text
    assert "Revenue" not in caplog.text


async def test_tool_error_feedback_names_tool_and_safe_args():
    def bad_tool(page: int) -> str:
        """Read a page."""
        raise RuntimeError("disk hiccup")

    calls = 0

    def driver(messages, info: AgentInfo) -> ModelResponse:
        nonlocal calls
        calls += 1
        if calls == 1:
            return ModelResponse(parts=[ToolCallPart("bad_tool", {"page": 7})])
        # Second call sees the retry message from _tool_error_hook
        last = str(messages[-1])
        assert "bad_tool" in last and "page=7" in last
        return ModelResponse(parts=[TextPart("Recovered")])

    spec = loop.AgentSpec(name="test", model_id="gpt-6-luna", instructions="Be brief.", tools=[bad_tool])
    outcome = await loop.run_agent(spec, "Go.", model=FunctionModel(driver))
    assert outcome.status == loop.COMPLETED
    assert outcome.output == "Recovered"


async def test_thinking_heading_is_recorded_as_event():
    def thinker(messages, info: AgentInfo) -> ModelResponse:
        if len(messages) == 1:
            return ModelResponse(parts=[
                ThinkingPart(content="**Checking statement of financial position**\nLong reasoning..."),
                ToolCallPart("noop", {}),
            ])
        return ModelResponse(parts=[TextPart("All set.")])

    def noop() -> str:
        """No-op."""
        return "ok"

    spec = loop.AgentSpec(name="test", model_id="gpt-6-luna", instructions="Be brief.", tools=[noop])
    outcome = await loop.run_agent(spec, "Go.", model=FunctionModel(thinker))
    assert outcome.status == loop.COMPLETED
    thinking = [e for e in list_events() if e["kind"] == "thinking"]
    assert len(thinking) == 1
    assert thinking[0]["message"] == "Checking statement of financial position"


def test_pictures_after_results_hoists_tool_images_into_user_prompt():
    from pydantic_ai.messages import BinaryContent, ModelRequest, ToolReturnPart, UserPromptPart
    from app.agents import history

    pic1 = BinaryContent(b"\xff\xd8\xff\x01", media_type="image/jpeg", vendor_metadata={"detail": "high"})
    pic2 = BinaryContent(b"\xff\xd8\xff\x02", media_type="image/jpeg", vendor_metadata={"detail": "high"})
    req = ModelRequest(parts=[ToolReturnPart("view_pages", ["PDF page 2:", pic1, "PDF page 3:", pic2], "call-1")])
    shaped = history.pictures_after_results([req])
    assert len(shaped) == 1
    parts = shaped[0].parts
    assert len(parts) == 2
    assert isinstance(parts[0], ToolReturnPart)
    assert all(not isinstance(item, BinaryContent) for item in parts[0].content)
    assert history.PICTURES_FOLLOW in parts[0].content
    assert isinstance(parts[1], UserPromptPart)
    # Each picture keeps its own preceding label in order.
    content = parts[1].content
    assert content.index("PDF page 2:") < content.index(pic1) < content.index("PDF page 3:") < content.index(pic2)
    # Original message is never mutated
    assert pic1 in req.parts[0].content and pic2 in req.parts[0].content


def test_render_page_jpeg_trim_and_text_layer(tmp_path):
    import pymupdf
    from app.documents import pdf_viewer

    pdf = tmp_path / "sample.pdf"
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    page.insert_text((200, 300), "Revenue 1,234,567", fontsize=14)
    doc.save(pdf)
    doc.close()

    png = pdf_viewer.render_page_png(str(pdf), 1)
    jpg = pdf_viewer.render_page_jpeg(str(pdf), 1, trim=True)
    assert jpg[:2] == b"\xff\xd8"
    assert len(jpg) < len(png)
    assert "Revenue" in pdf_viewer.page_text_layer(str(pdf), 1)

    # All four rotations must preserve ink pixels when trimmed (no negative-origin corruption).
    for angle in (0, 90, 180, 270):
        rotated = pdf_viewer.render_page_jpeg(str(pdf), 1, rotate=angle, trim=True)
        gray = pymupdf.Pixmap(pymupdf.csGRAY, pymupdf.Pixmap(rotated))
        dark = sum(1 for v in gray.samples if v < 180)
        assert dark > 50, f"Rotation {angle} lost ink after trimming (dark={dark})"


async def test_instant_stop_cancels_inflight_model_request(monkeypatch):
    import asyncio
    import time

    monkeypatch.setattr(loop, "STOP_POLL_SECONDS", 0.05)
    stop_flag = False

    async def slow_model(messages, info: AgentInfo) -> ModelResponse:
        await asyncio.sleep(10)
        return ModelResponse(parts=[TextPart("too late")])

    async def trigger_stop():
        nonlocal stop_flag
        await asyncio.sleep(0.08)
        stop_flag = True

    started = time.monotonic()
    stopper = asyncio.create_task(trigger_stop())
    spec = loop.AgentSpec(name="test", model_id="gpt-6-luna", instructions="Be brief.")
    outcome = await loop.run_agent(spec, "Wait.", model=FunctionModel(slow_model), should_stop=lambda: stop_flag)
    await stopper
    elapsed = time.monotonic() - started
    assert outcome.status == loop.STOPPED
    assert elapsed < 2.0


async def test_retry_attempt_durations_do_not_include_earlier_attempts_or_waits(monkeypatch):
    import asyncio
    from app import db
    from tests.conftest import make_run

    async def slow_sleep(_seconds: float) -> None:
        await asyncio.sleep(0.25)

    monkeypatch.setattr(resilience, "sleep_retry", slow_sleep)
    attempts = 0

    def flaky(messages, info: AgentInfo) -> ModelResponse:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise ModelHTTPError(503, "gpt-6-luna", body={"error": "busy"})
        return ModelResponse(parts=[TextPart("Recovered.")])

    run_id = make_run()
    spec = loop.AgentSpec(name="test", model_id="gpt-6-luna", instructions="Be brief.")
    outcome = await loop.run_agent(spec, "Go.", run_id=run_id, model=FunctionModel(flaky))
    assert outcome.status == loop.COMPLETED

    with db.connect() as conn:
        rows = [
            dict(r)
            for r in conn.execute(
                "SELECT duration_ms, error FROM model_calls WHERE run_id = ? ORDER BY id",
                (run_id,),
            )
        ]
    assert len(rows) == 2
    assert rows[0]["error"] is not None
    assert rows[1]["error"] is None
    # The final successful call took milliseconds, not the 250ms retry sleep.
    assert rows[1]["duration_ms"] < 200


