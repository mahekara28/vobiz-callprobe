"""The agent's brain: a model writes each reply, streamed word by word into Gradium's voice.

Two brains fit the ``Brain`` protocol: Gemini (``gemini.py``, free tier, used when
``GEMINI_API_KEY`` is set) and Claude (below). ``choose`` picks one from the environment.

Claude uses the official ``anthropic`` SDK. Credentials come from ``ANTHROPIC_API_KEY`` or a profile
from ``ant auth login``. The model is ``claude-opus-5-5`` unless ``CALLPROBE_MODEL`` names
another; effort is ``low`` because a phone reply is short and every millisecond is heard.
Server-side fallbacks are on, so a declined request is retried on a fallback model instead of
leaving the caller in silence.
"""

from __future__ import annotations

import os
from collections.abc import AsyncIterator, Sequence
from typing import Any, Protocol

DEFAULT_MODEL = "claude-opus-5-5"
FALLBACK_BETA = "server-side-fallback-2026-07-01"
MAX_REPLY_TOKENS = 400
CALL_CONNECTED = "[call connected]"

Message = dict[str, str]  # {"role": "user" | "assistant", "content": text}


class BrainError(RuntimeError):
    """The model could not produce a reply."""


class Brain(Protocol):
    def reply(self, messages: Sequence[Message]) -> AsyncIterator[str]:
        """Stream the next assistant reply to ``messages`` as text pieces."""
        ...


def has_credentials() -> bool:
    """Whether the SDK will find credentials: an env key, or an ``ant auth login`` profile."""
    if os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN"):
        return True
    config_home = os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config")
    return os.path.isdir(os.path.join(config_home, "anthropic"))


def choose() -> str:
    """``"gemini"`` if a Gemini key is set (the free option), else ``"claude"`` if Claude
    credentials are found, else ``""``."""
    if os.environ.get("GEMINI_API_KEY", "").strip():
        return "gemini"
    return "claude" if has_credentials() else ""


def make(kind: str, system: str) -> Brain:
    if kind == "gemini":
        from callprobe.gemini import GeminiBrain

        return GeminiBrain(system)
    return ClaudeBrain(system)


class ClaudeBrain:
    def __init__(self, system: str, *, model: str | None = None, client: Any = None) -> None:
        self.system = system
        self.model = model or os.environ.get("CALLPROBE_MODEL", "").strip() or DEFAULT_MODEL
        if client is None:
            from anthropic import AsyncAnthropic

            client = AsyncAnthropic()
        self.client = client

    async def reply(self, messages: Sequence[Message]) -> AsyncIterator[str]:
        try:
            async with self.client.beta.messages.stream(
                model=self.model,
                max_tokens=MAX_REPLY_TOKENS,
                system=self.system,
                messages=list(messages),
                output_config={"effort": "low"},
                betas=[FALLBACK_BETA],
                fallbacks="default",
            ) as stream:
                async for text in stream.text_stream:
                    yield text
                final = await stream.get_final_message()
        except BrainError:
            raise
        except Exception as exc:  # the SDK's errors carry the useful message
            raise BrainError(f"Claude request failed: {exc}") from exc
        if final.stop_reason == "refusal":
            raise BrainError("Claude declined to answer this turn")
