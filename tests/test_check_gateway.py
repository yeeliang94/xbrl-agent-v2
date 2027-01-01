"""scripts/check_gateway.py: step 3 must send what the app sends when an answer goes back to be done again, and the
result must be a pass only when every step the app depends on passed."""
from __future__ import annotations

import json

import httpx2
import pytest

from app.agents import resilience
from scripts import check_gateway

GPT = {"id": "r", "object": "response", "created_at": 1, "model": "gpt-6-luna", "status": "completed",
       "parallel_tool_calls": True, "tool_choice": "auto", "tools": [],
       "output": [{"id": "m", "type": "message", "role": "assistant", "status": "completed",
                   "content": [{"type": "output_text", "text": "ready", "annotations": []}]}],
       "usage": {"input_tokens": 1, "input_tokens_details": {"cached_tokens": 0}, "output_tokens": 1,
                 "output_tokens_details": {"reasoning_tokens": 0}, "total_tokens": 2}}
CLAUDE = {"id": "c", "object": "chat.completion", "created": 1, "model": "claude", "choices": [
    {"index": 0, "finish_reason": "stop", "message": {"role": "assistant", "content": "ready"}}],
    "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2}}


@pytest.fixture(autouse=True)
def _gateway(monkeypatch):
    monkeypatch.setenv("LLM_PROXY_URL", "https://gateway.test/v1")
    monkeypatch.setenv("LLM_PROXY_API_KEY", "a-made-up-key")
    monkeypatch.setattr(check_gateway, "RESULTS", [])
    monkeypatch.setattr(resilience, "MAX_CALLS", resilience.MAX_CALLS)
    monkeypatch.setattr(resilience, "RETRY_WAITS", (0.0, 0.0, 0.0))


@pytest.mark.parametrize("takes_it", [True, False])
@pytest.mark.parametrize("model", ["openai.global.gpt-6-luna", "bedrock.anthropic.claude-sonnet-4-6"])
def test_an_answer_sent_back_shows_whether_the_gateway_takes_a_later_system_message(monkeypatch, model, takes_it):
    later_system = []

    async def gateway(self, request, **_):
        body = json.loads(request.content)
        said = [item.get("role") for item in body.get("input") or body["messages"]]
        later_system.append("system" in said[1:] or "developer" in said[1:])
        if later_system[-1] and not takes_it:
            return httpx2.Response(400, request=request, json={"error": {"message": "system must come first"}})
        return httpx2.Response(200, request=request, json=GPT if "input" in body else CLAUDE)

    monkeypatch.setattr(httpx2.AsyncClient, "send", gateway)
    check_gateway.check_sent_back("3", model)

    assert later_system == [False, True]
    (step, ok, detail), = check_gateway.RESULTS
    assert ok is takes_it and ("system must come first" in detail) is not takes_it


def test_a_busy_gateway_is_tried_again_and_an_error_never_shows_the_key_or_address(monkeypatch):
    replies = [200, 503, 200, 401]

    async def gateway(self, request, **_):
        status = replies.pop(0)
        words = "a-made-up-key is not known at https://gateway.test/v1"
        return httpx2.Response(status, request=request, json=GPT if status == 200 else {"error": {"message": words}})

    monkeypatch.setattr(httpx2.AsyncClient, "send", gateway)
    check_gateway.check_sent_back("3", "openai.global.gpt-6-luna")
    check_gateway.check_sent_back("3", "openai.global.gpt-6-luna")

    (_, busy, _), (_, refused, detail) = check_gateway.RESULTS
    assert busy is True and refused is False
    assert "is not known at" in detail and "a-made-up-key" not in detail and "gateway.test" not in detail


@pytest.mark.parametrize("step", ["1", "1b", "2", "3", "3b"])
@pytest.mark.parametrize("ok", [False, None])
def test_the_result_fails_when_a_step_the_app_needs_did_not_pass(capsys, step, ok):
    for name in ("1", "1b", "2", "3", "3b"):
        check_gateway.record(name, ok if name == step else True)
    assert check_gateway.summary() == 1
    assert f"Result: FAIL, see step {step}\n" in capsys.readouterr().out


def test_the_result_passes_without_the_sandbox_and_cache_steps(capsys):
    for name in ("1", "1b", "2", "3", "3b"):
        check_gateway.record(name, True)
    for name in ("1c", "A1", "B1"):
        check_gateway.record(name, False)
    assert check_gateway.summary() == 0
    assert "Result: PASS\n" in capsys.readouterr().out


@pytest.mark.parametrize("claude, result", [(True, "PASS"), (False, "FAIL, see step 2")])
def test_a_copy_without_the_app_says_which_steps_were_left_out(capsys, monkeypatch, tmp_path, claude, result):
    monkeypatch.setattr(check_gateway, "PROJECT_ROOT", tmp_path)
    for name, ok in (("1", True), ("1b", True), ("2", claude), ("3", None), ("3b", None)):
        check_gateway.record(name, ok)
    assert check_gateway.summary() == (0 if claude else 1)
    assert f"Result: {result} (steps 3 and 3b were left out" in capsys.readouterr().out


def test_a_step_that_was_tried_counts_wherever_the_script_sits(monkeypatch, tmp_path):
    monkeypatch.setattr(check_gateway, "PROJECT_ROOT", tmp_path)
    for name in ("1", "1b", "2", "3b"):
        check_gateway.record(name, True)
    check_gateway.record("3", False)
    assert check_gateway.summary() == 1
