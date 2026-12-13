"""Disk cache for synthesized caller audio.

Gradium bills TTS per character, and a test matrix repeats the same caller lines on every run.
Audio is cached as playable WAV files keyed by model, voice and text, so a re-run costs nothing
and a listener can open ``.callprobe-cache/`` to hear exactly what the agent heard.
"""

from __future__ import annotations

import hashlib
from collections.abc import Awaitable, Callable
from pathlib import Path

from callprobe import audio

Synthesizer = Callable[[str, str], Awaitable[bytes]]


class AudioCache:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.hits = 0
        self.misses = 0

    def path_for(self, model: str, voice_id: str, text: str) -> Path:
        digest = hashlib.sha256(f"{model}\x00{voice_id}\x00{text}".encode()).hexdigest()
        return self.root / voice_id / f"{digest[:24]}.wav"

    def get(self, model: str, voice_id: str, text: str) -> bytes | None:
        path = self.path_for(model, voice_id, text)
        if not path.exists():
            return None
        try:
            return audio.read_wav(path)
        except ValueError:
            path.unlink(missing_ok=True)  # corrupt or partial file: synthesize again
            return None

    def put(self, model: str, voice_id: str, text: str, data: bytes) -> None:
        path = self.path_for(model, voice_id, text)
        tmp = path.with_suffix(".tmp")
        audio.write_wav(tmp, data)
        tmp.replace(path)  # atomic, so a crash never leaves a half-written entry

    async def fetch(self, model: str, voice_id: str, text: str, synth: Synthesizer) -> bytes:
        cached = self.get(model, voice_id, text)
        if cached is not None:
            self.hits += 1
            return cached
        self.misses += 1
        data = await synth(text, voice_id)
        self.put(model, voice_id, text, data)
        return data
