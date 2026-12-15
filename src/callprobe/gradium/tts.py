"""Gradium text-to-speech: scenario text in, phone-ready caller audio out.

Endpoint ``wss://api.gradium.ai/api/speech/tts``. callprobe asks for ``output_format:
"ulaw_8000"``, which is exactly what a Vobiz media stream carries, so the caller's audio goes on
the line without resampling. There is no language field: the voice decides the language.
"""

from __future__ import annotations

import asyncio
import base64
import time
from collections.abc import AsyncIterator
from contextlib import suppress

from callprobe.gradium.client import GradiumConfig, GradiumError, Session

TTS_PATH = "/api/speech/tts"
DEFAULT_MODEL = "default"


async def synthesize(
    text: str,
    voice_id: str,
    config: GradiumConfig,
    *,
    model: str = DEFAULT_MODEL,
) -> bytes:
    """Speak ``text`` with ``voice_id`` and return mu-law 8 kHz audio."""
    text = text.strip()
    if not text:
        raise ValueError("nothing to synthesize")
    setup = {"model_name": model, "voice_id": voice_id, "output_format": "ulaw_8000"}
    audio = bytearray()
    async with Session(config, TTS_PATH, setup) as session:
        await session.send({"type": "text", "text": text})
        await session.send({"type": "end_of_stream"})
        async for msg in session.messages():
            if msg.get("type") == "audio":
                audio += base64.b64decode(msg["audio"])
    if not audio:
        raise GradiumError(f"Gradium returned no audio for voice {voice_id}")
    return bytes(audio)


# ---- live speaking --------------------------------------------------------------------------


class SpeechStream:
    """One spoken reply: text goes in as the model writes it, audio comes out as Gradium
    speaks it, so the caller hears the first words before the reply is finished."""

    def __init__(self, config: GradiumConfig, voice_id: str, *, model: str = DEFAULT_MODEL):
        setup = {"model_name": model, "voice_id": voice_id, "output_format": "ulaw_8000"}
        self._session = Session(config, TTS_PATH, setup)
        self._pending = ""
        self.opened_at = 0.0

    async def open(self) -> SpeechStream:
        await self._session.__aenter__()
        self.opened_at = time.monotonic()
        return self

    @property
    def is_open(self) -> bool:
        return self._session.is_open

    async def feed(self, text: str) -> None:
        """Send text in whole words. Gradium joins messages with a space, so a word split
        across two model chunks ("appoint" + "ment") would otherwise be spoken as two."""
        self._pending += text
        cut = max(self._pending.rfind(" "), self._pending.rfind("\n"))
        if cut <= 0:
            return
        words, self._pending = self._pending[:cut].strip(), self._pending[cut:]
        if words:
            await self._session.send({"type": "text", "text": words})

    async def finish(self) -> None:
        rest, self._pending = self._pending.strip(), ""
        if rest:
            await self._session.send({"type": "text", "text": rest})
        await self._session.send({"type": "end_of_stream"})

    async def audio(self) -> AsyncIterator[bytes]:
        async for msg in self._session.stream():
            if msg.get("type") == "audio":
                yield base64.b64decode(msg["audio"])

    async def close(self) -> None:
        await self._session.close()


class SpeechPool:
    """Keeps one TTS socket open and ready for the next reply.

    Opening a socket (TCP, TLS, setup, ready) costs a few hundred milliseconds; paying it inside
    a turn is the largest avoidable delay on a call. ``take`` hands over the ready socket and
    starts opening the next one in the background. Gradium closes idle sockets, so a spare older
    than ``max_idle_s`` is replaced rather than trusted. One spare plus one reply in progress fits
    the free plan's two concurrent TTS sessions.
    """

    def __init__(self, config: GradiumConfig, voice_id: str, *, max_idle_s: float = 15.0) -> None:
        self.config, self.voice_id, self.max_idle_s = config, voice_id, max_idle_s
        self._spare: asyncio.Task[SpeechStream] | None = None

    def prime(self) -> None:
        if self._spare is None:
            self._spare = asyncio.create_task(SpeechStream(self.config, self.voice_id).open())

    async def take(self) -> SpeechStream:
        spare, self._spare = self._spare, None
        stream: SpeechStream | None = None
        if spare is not None:
            try:
                stream = await spare
            except GradiumError:
                stream = None
        if (
            stream is None
            or not stream.is_open
            or time.monotonic() - stream.opened_at > self.max_idle_s
        ):
            if stream is not None:
                await stream.close()
            stream = await SpeechStream(self.config, self.voice_id).open()
        self.prime()
        return stream

    async def close(self) -> None:
        spare, self._spare = self._spare, None
        if spare is None:
            return
        spare.cancel()
        with suppress(asyncio.CancelledError, GradiumError):
            await (await spare).close()
