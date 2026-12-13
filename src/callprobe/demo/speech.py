"""Simulated speech for demo mode: no Gradium key, no network.

``synthesize`` turns text into a voice-like murmur (a pitched, syllable-shaped harmonic signal)
whose length follows the text, and remembers which clip encodes which text. ``transcribe``
finds the remembered clips inside a recording and returns their text in order. Both sides of a
demo call share one :class:`SimulatedSpeech`, so the "speech recognition" is exact; everything
else (timing, barge-in, scoring) runs exactly as on a real call.
"""

from __future__ import annotations

import functools
import hashlib
import math
import unicodedata
from collections.abc import Mapping

from callprobe import audio
from callprobe.gradium.stt import Transcript, Word

MAX_CLIP_MS = 6000


def _ms_per_char(text: str) -> int:
    wide = sum(1 for ch in text if unicodedata.east_asian_width(ch) in ("W", "F"))
    return 150 if wide > len(text) / 2 else 55


@functools.lru_cache(maxsize=512)
def murmur(text: str, voice: str) -> bytes:
    """A deterministic, speech-like clip for ``text`` spoken by ``voice``."""
    voice_seed = int(hashlib.sha256(voice.encode()).hexdigest()[:8], 16)
    digest = hashlib.sha256(f"{voice}:{text}".encode()).digest()
    f0 = 110 + voice_seed % 110  # the voice's pitch, 110-220 Hz
    ms = min(MAX_CLIP_MS, max(400, len(text) * _ms_per_char(text)))
    n = audio.SAMPLE_RATE * ms // 1000
    syllable = 0.17 + (voice_seed % 5) / 100
    samples = []
    for i in range(n):
        t = i / audio.SAMPLE_RATE
        index, phase = divmod(t / syllable, 1.0)
        envelope = math.sin(math.pi * phase) ** 2
        # every syllable gets its own intonation from the text's hash, so two different texts
        # never share a waveform (otherwise a short clip could be "heard" inside a longer one)
        accent = (digest[int(index) % len(digest)] - 128) / 640
        pitch = f0 * (1 + accent + 0.04 * math.sin(2 * math.pi * 3 * t))
        value = sum(math.sin(2 * math.pi * pitch * k * t) / k for k in (1, 2, 3, 4))
        samples.append(int(5200 * envelope * value))
    return audio.pcm16_to_ulaw(samples)


class SimulatedSpeech:
    """Implements the runner's ``Speech`` protocol offline."""

    def __init__(self) -> None:
        self._clips: dict[bytes, str] = {}

    def speak(self, text: str, voice: str) -> bytes:
        clip = murmur(text, voice)
        self._clips[clip] = text
        return clip

    async def synthesize(self, text: str, voice: str) -> bytes:
        return self.speak(text, voice)

    def hear(self, recording: bytes) -> list[tuple[int, str]]:
        """Every known clip found in ``recording``, as ``(byte offset, text)`` in order."""
        found = []
        for clip, text in self._clips.items():
            start = recording.find(clip)
            while start != -1:
                found.append((start, text))
                start = recording.find(clip, start + len(clip))
        if not found:
            # a clip cut short by a barge-in: match its opening second instead
            for clip, text in self._clips.items():
                head = clip[: audio.SAMPLE_RATE]
                start = recording.find(head)
                if start != -1:
                    found.append((start, text))
        return sorted(found)

    async def transcribe(self, ulaw: bytes) -> Transcript:
        words: list[Word] = []
        for offset, text in self.hear(ulaw):
            start = offset / audio.SAMPLE_RATE
            words.extend(Word(w, round(start + i * 0.3, 3)) for i, w in enumerate(text.split()))
        return Transcript(tuple(words))

    async def voices_for(self, codes: list[str], overrides: Mapping[str, str]) -> dict[str, str]:
        return {code: overrides.get(code, f"demo-{code}") for code in codes}
