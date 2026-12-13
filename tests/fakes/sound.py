"""Deterministic test audio."""

from __future__ import annotations

import math

from callprobe import audio


def tone(ms: int, hz: int = 440, amplitude: int = 8000) -> bytes:
    n = audio.SAMPLE_RATE * ms // 1000
    return audio.pcm16_to_ulaw(
        [int(amplitude * math.sin(2 * math.pi * hz * i / audio.SAMPLE_RATE)) for i in range(n)]
    )


def speech_for(text: str, ms_per_char: int = 20) -> bytes:
    """Fake 'speech' for ``text``: a tone whose length grows with the text."""
    return tone(max(200, min(len(text) * ms_per_char, 4000)), hz=300 + len(text) % 200)
