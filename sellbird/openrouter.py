"""OpenRouter free text models. No tools, redirects, or paid fallback."""

import os
import re
import time
from dataclasses import dataclass

import httpx
from dotenv import dotenv_values

from sellbird.groq import _retry_after_seconds
from sellbird.workspace_home import current_home

OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"
DEFAULT_MODEL = "openrouter/free"
_FREE_MODEL = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9._-]*/[a-zA-Z0-9][a-zA-Z0-9._-]*:free\Z")


def is_free_model(model: str) -> bool:
    """Allow only explicit free model IDs and OpenRouter's free-model router."""
    return model == "openrouter/free" or bool(_FREE_MODEL.fullmatch(model))


class OpenRouterError(Exception):
    def __init__(self, message: str, kind: str = "temporary", retry_after: float | None = None):
        super().__init__(message)
        self.kind = kind
        self.retry_after = retry_after


def api_key() -> str:
    """Use the environment first, then this workspace's private .env."""
    if current_home().hosted:
        return ""
    key = os.environ.get("OPENROUTER_API_KEY", "").strip()
    if key:
        return key
    try:
        return (dotenv_values(current_home().env_file).get("OPENROUTER_API_KEY") or "").strip()
    except OSError:
        return ""


@dataclass
class OpenRouterResult:
    text: str
    model: str
    input_tokens: int = 0
    output_tokens: int = 0
    duration_ms: int = 0


async def generate(prompt: str, *, key: str, model: str, timeout: float,
                   transport=None) -> OpenRouterResult:
    """Submit one text-only request without exposing keys or response bodies."""
    if not is_free_model(model):
        raise OpenRouterError("Choose openrouter/free or an OpenRouter model ending in :free.", "setup")
    started = time.monotonic()
    try:
        async with httpx.AsyncClient(timeout=timeout, transport=transport,
                                     follow_redirects=False) as client:
            response = await client.post(
                OPENROUTER_URL,
                headers={"Authorization": f"Bearer {key}"},
                json={"model": model, "messages": [{"role": "user", "content": prompt}]},
            )
    except httpx.HTTPError as exc:
        raise OpenRouterError(f"OpenRouter request failed ({type(exc).__name__}).") from None
    if response.status_code in (401, 403):
        raise OpenRouterError("OpenRouter rejected the API key or account access; check your key and model access.", "auth")
    if response.status_code == 429:
        raise OpenRouterError("OpenRouter rate limit reached; try again later.", "usage_limit",
                              retry_after=_retry_after_seconds(response.headers.get("retry-after")))
    if response.status_code == 404:
        raise OpenRouterError("OpenRouter could not find the requested model or an available endpoint (HTTP 404). Check the model ID, provider availability, and OpenRouter privacy settings.")
    if response.status_code != 200:
        raise OpenRouterError(f"OpenRouter request failed (HTTP {response.status_code}).")
    try:
        data = response.json()
        choice = data["choices"][0]
        message = choice["message"]
        text = message["content"]
        if (choice.get("finish_reason") != "stop" or message.get("tool_calls")
                or message.get("function_call") or not isinstance(text, str) or not text.strip()):
            raise ValueError("incomplete or non-text response")
        usage = data.get("usage") or {}
        return OpenRouterResult(text=text.strip(), model=model,
                                input_tokens=max(0, int(usage.get("prompt_tokens") or 0)),
                                output_tokens=max(0, int(usage.get("completion_tokens") or 0)),
                                duration_ms=int((time.monotonic() - started) * 1000))
    except (KeyError, IndexError, TypeError, ValueError, AttributeError):
        raise OpenRouterError("OpenRouter returned an incomplete or invalid response.") from None
