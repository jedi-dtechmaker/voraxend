"""OpenRouter stays free, text-only, and respects its local request budget."""

import json
import time
from unittest.mock import AsyncMock

import httpx
import pytest

from sellbird import openrouter
from sellbird.brain import Brain
from sellbird.config import BrainConfig


@pytest.mark.asyncio
async def test_openrouter_request_and_usage():
    def handle(request):
        assert str(request.url) == openrouter.OPENROUTER_URL
        assert request.headers["authorization"] == "Bearer test-secret"
        assert json.loads(request.content) == {
            "model": openrouter.DEFAULT_MODEL,
            "messages": [{"role": "user", "content": "hello"}],
        }
        return httpx.Response(200, json={
            "choices": [{"finish_reason": "stop", "message": {"content": " answer "}}],
            "usage": {"prompt_tokens": 12, "completion_tokens": 3},
        })

    result = await openrouter.generate("hello", key="test-secret", model=openrouter.DEFAULT_MODEL,
                                       timeout=10, transport=httpx.MockTransport(handle))
    assert (result.text, result.input_tokens, result.output_tokens) == ("answer", 12, 3)


@pytest.mark.asyncio
@pytest.mark.parametrize("model", ["qwen/qwen3.8-27b", "openrouter/free:online", "x/y:free?paid=true", "x/y:free:online"])
async def test_nonfree_or_plugin_models_never_send_a_request(model):
    def handle(request):
        pytest.fail("must not send a request")

    with pytest.raises(openrouter.OpenRouterError, match="free"):
        await openrouter.generate("hello", key="secret", model=model, timeout=10,
                                  transport=httpx.MockTransport(handle))


@pytest.mark.asyncio
@pytest.mark.parametrize(("status", "kind"), [(401, "auth"), (403, "auth"), (404, "temporary"), (429, "usage_limit"), (500, "temporary"), (302, "temporary")])
async def test_errors_do_not_expose_response_body_or_follow_redirect(status, kind):
    def handle(request):
        return httpx.Response(status, text="test-secret private data", headers={"Location": "https://example.com/", "retry-after": "12"})

    with pytest.raises(openrouter.OpenRouterError) as caught:
        await openrouter.generate("hello", key="test-secret", model=openrouter.DEFAULT_MODEL,
                                  timeout=10, transport=httpx.MockTransport(handle))
    assert caught.value.kind == kind
    assert "test-secret" not in str(caught.value)
    assert "private data" not in str(caught.value)
    if status == 429:
        assert caught.value.retry_after == 12
    if status == 404:
        assert "model" in str(caught.value)
        assert "privacy settings" in str(caught.value)


@pytest.mark.parametrize("model", ["openrouter/free", "qwen/qwen3.8-27b:free"])
def test_free_model_identifiers_are_allowed(model):
    assert openrouter.is_free_model(model)


@pytest.mark.asyncio
@pytest.mark.parametrize("choice", [
    {"finish_reason": "length", "message": {"content": "partial"}},
    {"finish_reason": "stop", "message": {"content": "answer", "tool_calls": [{"id": "1"}]}},
    {"finish_reason": "stop", "message": {"content": ""}},
])
async def test_incomplete_or_tool_responses_are_rejected(choice):
    transport = httpx.MockTransport(lambda request: httpx.Response(200, json={"choices": [choice]}))
    with pytest.raises(openrouter.OpenRouterError, match="incomplete or invalid"):
        await openrouter.generate("hello", key="test-secret", model=openrouter.DEFAULT_MODEL,
                                  timeout=10, transport=transport)


@pytest.mark.asyncio
async def test_brain_reserves_before_request_and_honours_retry_delay(monkeypatch):
    monkeypatch.setattr(openrouter, "api_key", lambda: "test-secret")
    state = AsyncMock()
    state.get_setting.return_value = ""
    state.get_usage_today.return_value = 0
    state.reserve_openrouter_call.return_value = True

    async def limited(*args, **kwargs):
        state.reserve_openrouter_call.assert_awaited_once()
        raise openrouter.OpenRouterError("rate limited", "usage_limit", retry_after=12)

    monkeypatch.setattr(openrouter, "generate", limited)
    brain = Brain(state, BrainConfig(provider="openrouter", model=openrouter.DEFAULT_MODEL))
    before = time.time()
    assert await brain.think("hello") == ""
    status = json.loads(state.set_setting.await_args.args[1])
    assert status["provider"] == "openrouter"
    assert status["kind"] == "usage_limit"
    assert 12 <= status["until"] - before < 14
    assert "usage limit" in await brain.preflight()


@pytest.mark.asyncio
async def test_other_provider_pause_does_not_block_openrouter(monkeypatch):
    monkeypatch.setattr(openrouter, "api_key", lambda: "test-secret")
    state = AsyncMock()
    state.get_setting.return_value = json.dumps({"provider": "groq", "status": "paused", "kind": "usage_limit", "until": time.time() + 600})
    state.get_usage_today.return_value = 0
    brain = Brain(state, BrainConfig(provider="openrouter", model=openrouter.DEFAULT_MODEL))
    assert await brain.preflight() == ""


@pytest.mark.asyncio
async def test_openrouter_pause_survives_restart(monkeypatch):
    monkeypatch.setattr(openrouter, "api_key", lambda: "test-secret")
    state = AsyncMock()
    state.get_setting.return_value = json.dumps({"provider": "openrouter", "status": "paused", "kind": "usage_limit", "until": time.time() + 600})
    state.get_usage_today.return_value = 0
    brain = Brain(state, BrainConfig(provider="openrouter", model=openrouter.DEFAULT_MODEL))
    assert "usage limit" in await brain.preflight()
    state.reserve_openrouter_call.assert_not_awaited()


@pytest.mark.asyncio
async def test_success_records_usage_under_openrouter(monkeypatch):
    monkeypatch.setattr(openrouter, "api_key", lambda: "test-secret")
    async def generate(*args, **kwargs):
        return openrouter.OpenRouterResult("answer", openrouter.DEFAULT_MODEL, 12, 3, 20)
    monkeypatch.setattr(openrouter, "generate", generate)
    state = AsyncMock()
    state.get_setting.return_value = ""
    state.get_usage_today.return_value = 0
    state.reserve_openrouter_call.return_value = True
    brain = Brain(state, BrainConfig(provider="openrouter", model=openrouter.DEFAULT_MODEL))
    assert await brain.think("hello", agent="writer", task="draft") == "answer"
    assert state.record_usage_event.await_args.kwargs["provider"] == "openrouter"
    assert state.record_usage_event.await_args.kwargs["input_tokens"] == 12
