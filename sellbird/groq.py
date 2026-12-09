"""Groq text generation. No tools, redirects, or automatic provider fallback."""

import math
import os
import time
from dataclasses import dataclass

import httpx
from dotenv import dotenv_values

from sellbird.workspace_home import current_home

GROQ_URL = "https://api.groq.com/openai/v1/chat/completions"
DEFAULT_MODEL = "qwen/qwen3.8-27b"
# Ordinary text models only: provider-hosted agent/tool models are excluded.
ALLOWED_MODELS = frozenset({DEFAULT_MODEL, "openai/gpt-oss-20b", "openai/gpt-oss-120b"})


class GroqError(Exception):
    def __init__(self, message: str, kind: str = "temporary", retry_after: float | None = None):
        super().__init__(message)
        self.kind = kind
        self.retry_after = retry_after


def _retry_after_seconds(value: str | None) -> float | None:
    """Accept Groq's numeric delay; reject invalid values without logging them."""
    try:
        seconds = float(value or "")
    except (TypeError, ValueError):
        return None
    if not math.isfinite(seconds) or not 0 <= seconds <= 365 * 86400:
        return None
    return max(1.0, seconds)


def api_key() -> str:
    """Use the environment first, then this workspace's private .env."""
    if current_home().hosted:
        return ""
    key = os.environ.get("GROQ_API_KEY", "").strip()
    if key:
        return key
    try:
        return (dotenv_values(current_home().env_file).get("GROQ_API_KEY") or "").strip()
    except OSError:
        return ""


@dataclass
class GroqResult:
    text: str
    model: str
    input_tokens: int = 0
    output_tokens: int = 0
    duration_ms: int = 0


async def generate(prompt: str, *, key: str, model: str, timeout: float,
                   transport=None) -> GroqResult:
    """Submit one text-only call. Errors never include response bodies or keys."""
    if model not in ALLOWED_MODELS:
        raise GroqError("Groq model is not supported; choose a documented text model.", "setup")
    started = time.monotonic()
    try:
        async with httpx.AsyncClient(timeout=timeout, transport=transport,
                                     follow_redirects=False) as client:
            response = await client.post(
                GROQ_URL,
                headers={"Authorization": f"Bearer {key}"},
                json={"model": model, "messages": [{"role": "user", "content": prompt}]},
            )
    except httpx.HTTPError as exc:
        raise GroqError(f"Groq request failed ({type(exc).__name__}).") from None
    if response.status_code in (401, 403):
        raise GroqError("Groq rejected the API key or account access; check your key and model access.", "auth")
    if response.status_code == 429:
        raise GroqError("Groq rate limit reached; try again later.", "usage_limit",
                        retry_after=_retry_after_seconds(response.headers.get("retry-after")))
    if response.status_code != 200:
        raise GroqError(f"Groq request failed (HTTP {response.status_code}).")
    try:
        data = response.json()
        choice = data["choices"][0]
        message = choice["message"]
        text = message["content"]
        if (choice.get("finish_reason") != "stop" or message.get("tool_calls")
                or message.get("function_call") or not isinstance(text, str) or not text.strip()):
            raise ValueError("incomplete or non-text response")
        usage = data.get("usage") or {}
        return GroqResult(text=text.strip(), model=model,
                          input_tokens=max(0, int(usage.get("prompt_tokens") or 0)),
                          output_tokens=max(0, int(usage.get("completion_tokens") or 0)),
                          duration_ms=int((time.monotonic() - started) * 1000))
    except (KeyError, IndexError, TypeError, ValueError, AttributeError):
        raise GroqError("Groq returned an incomplete or invalid response.") from None
