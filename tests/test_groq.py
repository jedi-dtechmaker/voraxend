"""Groq requests remain text-only and respect the local usage limit."""

import asyncio
import json
import time
from unittest.mock import AsyncMock

import httpx
import pytest

from sellbird import groq
from sellbird.brain import Brain
from sellbird.config import BrainConfig
from sellbird.state import StateManager


@pytest.mark.asyncio
@pytest.mark.parametrize("remaining", [-60, 600])
async def test_preflight_restores_or_clears_a_saved_rate_limit(monkeypatch, remaining):
    monkeypatch.setattr(groq, "api_key", lambda: "test-secret")
    state = AsyncMock()
    state.get_setting.return_value = json.dumps({
        "provider": "groq", "status": "paused", "kind": "usage_limit",
        "until": time.time() + remaining,
    })
    state.get_usage_today.return_value = 0
    brain = Brain(state, BrainConfig(provider="groq", model=groq.DEFAULT_MODEL))

    problem = await brain.preflight()
    if remaining > 0:
        assert "usage limit" in problem
        state.set_setting.assert_not_awaited()
    else:
        assert problem == ""
        saved = json.loads(state.set_setting.await_args.args[1])
        assert saved["status"] == "ok"


@pytest.mark.asyncio
async def test_generate_sends_only_text_and_reads_usage():
    def handle(request):
        assert request.url == groq.GROQ_URL
        assert request.headers["authorization"] == "Bearer test-secret"
        assert json.loads(request.content) == {
            "model": groq.DEFAULT_MODEL,
            "messages": [{"role": "user", "content": "hello"}],
        }
        return httpx.Response(200, json={
            "choices": [{"finish_reason": "stop", "message": {"content": " answer "}}],
            "usage": {"prompt_tokens": 12, "completion_tokens": 3},
        })

    result = await groq.generate("hello", key="test-secret", model=groq.DEFAULT_MODEL,
                                 timeout=10, transport=httpx.MockTransport(handle))
    assert (result.text, result.input_tokens, result.output_tokens) == ("answer", 12, 3)


@pytest.mark.asyncio
@pytest.mark.parametrize(("status", "kind"), [(401, "auth"), (403, "auth"), (429, "usage_limit"), (500, "temporary"), (302, "temporary")])
async def test_http_errors_do_not_expose_response_body_or_follow_redirect(status, kind):
    def handle(request):
        return httpx.Response(status, text="test-secret private data", headers={"Location": "https://example.com/"})

    with pytest.raises(groq.GroqError) as caught:
        await groq.generate("hello", key="test-secret", model=groq.DEFAULT_MODEL,
                            timeout=10, transport=httpx.MockTransport(handle))
    assert caught.value.kind == kind
    assert "test-secret" not in str(caught.value)
    assert "private data" not in str(caught.value)


@pytest.mark.asyncio
@pytest.mark.parametrize(("header", "expected"), [("12", 12.0), ("0", 1.0), ("bad", None), ("nan", None), ("-1", None)])
async def test_rate_limit_retry_delay_is_safely_parsed(header, expected):
    transport = httpx.MockTransport(lambda request: httpx.Response(
        429, headers={"retry-after": header}, text="private response"))
    with pytest.raises(groq.GroqError) as caught:
        await groq.generate("hello", key="test-secret", model=groq.DEFAULT_MODEL,
                            timeout=10, transport=transport)
    assert caught.value.retry_after == expected
    assert "private response" not in str(caught.value)


@pytest.mark.asyncio
async def test_brain_honours_provider_retry_delay(monkeypatch):
    monkeypatch.setattr(groq, "api_key", lambda: "test-secret")
    async def limited(*args, **kwargs):
        raise groq.GroqError("rate limited", "usage_limit", retry_after=12)
    monkeypatch.setattr(groq, "generate", limited)
    state = AsyncMock()
    state.get_setting.return_value = ""
    state.get_usage_today.return_value = 0
    state.reserve_groq_call.return_value = True
    brain = Brain(state, BrainConfig(provider="groq", model=groq.DEFAULT_MODEL))

    before = time.time()
    assert await brain.think("hello") == ""
    status = json.loads(state.set_setting.await_args.args[1])
    assert 12 <= status["until"] - before < 14
    assert status["kind"] == "usage_limit"


@pytest.mark.asyncio
@pytest.mark.parametrize("choice", [
    {"finish_reason": "length", "message": {"content": "partial"}},
    {"finish_reason": "stop", "message": {"content": "answer", "tool_calls": [{"id": "1"}]}},
    {"finish_reason": "stop", "message": {"content": ""}},
])
async def test_incomplete_or_tool_responses_are_rejected(choice):
    transport = httpx.MockTransport(lambda request: httpx.Response(200, json={"choices": [choice]}))
    with pytest.raises(groq.GroqError, match="incomplete or invalid"):
        await groq.generate("hello", key="test-secret", model=groq.DEFAULT_MODEL,
                            timeout=10, transport=transport)


@pytest.mark.asyncio
async def test_daily_cap_is_atomic_and_persists(tmp_path):
    state = StateManager(str(tmp_path / "isolated.db"))
    await state.init_db()
    reservations = await asyncio.gather(*(state.reserve_groq_call(3) for _ in range(8)))
    assert sum(reservations) == 3
    assert await state.get_usage_today("groq") == 3
    assert not await state.reserve_groq_call(3)


@pytest.mark.asyncio
async def test_brain_counts_failed_calls_and_stops_at_cap(tmp_path, monkeypatch):
    state = StateManager(str(tmp_path / "isolated.db"))
    await state.init_db()
    monkeypatch.setattr(groq, "api_key", lambda: "test-secret")
    calls = []

    async def fail(*args, **kwargs):
        calls.append(args)
        raise groq.GroqError("temporary failure")

    monkeypatch.setattr(groq, "generate", fail)
    brain = Brain(state, BrainConfig(provider="groq", model=groq.DEFAULT_MODEL, groq_daily_calls=1))
    assert await brain.think("hello") == ""
    assert await brain.think("again") == ""
    assert len(calls) == 1
    assert await state.get_usage_today("groq") == 1
