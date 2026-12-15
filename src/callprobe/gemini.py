"""A free brain: Gemini writes each reply, streamed into Gradium's voice.

Gemini's API has a free tier (a key from https://aistudio.google.com, rate-limited), which makes
callprobe free to run apart from the phone call itself. callprobe talks to its REST endpoint
directly with ``httpx``:

    POST https://generativelanguage.googleapis.com/v1beta/models/{model}:streamGenerateContent?alt=sse
    header  x-goog-api-key: <key>
    body    {"systemInstruction": {...}, "contents": [{"role": "user" | "model", "parts": [...]}],
             "generationConfig": {...}}

The reply comes back as server-sent events, each a ``GenerateContentResponse`` whose
``candidates[0].content.parts[].text`` is the next piece of the reply. ``GEMINI_MODEL`` picks
the model; thinking is turned off where the model allows it, because a phone reply is short
and every millisecond is heard.
"""

from __future__ import annotations

import json
import os
from collections.abc import AsyncIterator, Sequence
from typing import Any

import httpx

from callprobe.brain import MAX_REPLY_TOKENS, BrainError, Message

API_BASE = "https://generativelanguage.googleapis.com/v1beta"
DEFAULT_MODEL = "gemini-2.5-flash"


def _error_text(body: bytes) -> str:
    try:
        data = json.loads(body)
    except ValueError:
        return body.decode(errors="replace")[:200]
    if isinstance(data, dict) and isinstance(data.get("error"), dict):
        return str(data["error"].get("message", data["error"]))
    return str(data)[:200]


def request_body(system: str, messages: Sequence[Message], model: str) -> dict[str, Any]:
    config: dict[str, Any] = {"maxOutputTokens": MAX_REPLY_TOKENS}
    if model.startswith("gemini-2.5-flash"):
        config["thinkingConfig"] = {"thinkingBudget": 0}
    return {
        "systemInstruction": {"parts": [{"text": system}]},
        "contents": [
            {
                "role": "model" if m["role"] == "assistant" else "user",
                "parts": [{"text": m["content"]}],
            }
            for m in messages
        ],
        "generationConfig": config,
    }


def pieces(event: dict[str, Any]) -> list[str]:
    """The reply text in one streamed response; raises if Gemini blocked the turn."""
    feedback = event.get("promptFeedback")
    if isinstance(feedback, dict) and feedback.get("blockReason"):
        raise BrainError(f"Gemini blocked this turn ({feedback['blockReason']})")
    out: list[str] = []
    for candidate in event.get("candidates") or []:
        if candidate.get("finishReason") in ("SAFETY", "PROHIBITED_CONTENT", "BLOCKLIST"):
            raise BrainError(f"Gemini declined to answer ({candidate['finishReason']})")
        for part in (candidate.get("content") or {}).get("parts") or []:
            if isinstance(part, dict) and part.get("text") and not part.get("thought"):
                out.append(str(part["text"]))
        break  # one candidate is all callprobe asks for
    return out


class GeminiBrain:
    def __init__(
        self,
        system: str,
        *,
        api_key: str | None = None,
        model: str | None = None,
        client: httpx.AsyncClient | None = None,
        api_base: str = API_BASE,
    ) -> None:
        self.system = system
        self.api_key = api_key or os.environ.get("GEMINI_API_KEY", "").strip()
        self.model = model or os.environ.get("GEMINI_MODEL", "").strip() or DEFAULT_MODEL
        self.client = client
        self.api_base = api_base

    async def reply(self, messages: Sequence[Message]) -> AsyncIterator[str]:
        url = f"{self.api_base}/models/{self.model}:streamGenerateContent?alt=sse"
        headers = {"x-goog-api-key": self.api_key, "Content-Type": "application/json"}
        body = request_body(self.system, messages, self.model)
        client = self.client or httpx.AsyncClient(timeout=httpx.Timeout(30.0, connect=10.0))
        try:
            async with client.stream("POST", url, headers=headers, json=body) as response:
                if response.status_code >= 400:
                    detail = _error_text(await response.aread())
                    raise BrainError(
                        f"Gemini refused the request (HTTP {response.status_code}): {detail}"
                    )
                async for line in response.aiter_lines():
                    if not line.startswith("data:"):
                        continue
                    try:
                        event = json.loads(line[5:].strip())
                    except ValueError:
                        continue
                    for piece in pieces(event):
                        yield piece
        except httpx.HTTPError as exc:
            raise BrainError(f"could not reach Gemini: {exc}") from exc
        finally:
            if self.client is None:
                await client.aclose()
