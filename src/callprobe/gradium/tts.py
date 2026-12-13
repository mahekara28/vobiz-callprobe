"""Gradium text-to-speech: scenario text in, phone-ready caller audio out.

Endpoint ``wss://api.gradium.ai/api/speech/tts``. callprobe asks for ``output_format:
"ulaw_8000"``, which is exactly what a Vobiz media stream carries, so the caller's audio goes on
the line without resampling. There is no language field: the voice decides the language.
"""

from __future__ import annotations

import base64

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
