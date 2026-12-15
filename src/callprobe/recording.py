"""Call recordings: both sides of a Vobiz call, kept as a WAV file on this computer.

Vobiz streams the caller to callprobe in real time, 8000 mu-law samples a second, so the number
of caller samples received is the call's clock. The agent's audio is sent to Vobiz faster than
it plays, and Vobiz queues it: each agent frame is placed at whichever is later, the end of the
agent audio already queued or the caller's clock now. When the caller talks over the agent,
callprobe sends ``clearAudio`` and Vobiz drops what it has not played; ``clear`` drops the same
audio from the recording, so the file sounds like the call did.

A recording is a mono 16-bit 8 kHz WAV (both voices mixed) plus a JSON file with the call's
language, job and transcript. Files live in one folder, ``recordings/`` by default; set
``CALLPROBE_RECORDINGS`` to move it or ``CALLPROBE_RECORD=0`` to record nothing.
"""

from __future__ import annotations

import json
import os
import re
import sys
import wave
from array import array
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from callprobe.audio import SAMPLE_RATE

ID_PATTERN = re.compile(r"^\d{8}-\d{6}-[0-9a-f]{8}$")


def _ulaw_to_linear(code: int) -> int:
    """G.711 mu-law to a 16-bit sample."""
    code = ~code & 0xFF
    sign, exponent, mantissa = code & 0x80, (code >> 4) & 0x07, code & 0x0F
    sample = (((mantissa << 3) + 0x84) << exponent) - 0x84
    return -sample if sign else sample


ULAW_TO_LINEAR = tuple(_ulaw_to_linear(c) for c in range(256))


@dataclass
class Recorder:
    """Both sides of one call, on the caller's clock (one mu-law byte is one sample)."""

    caller: bytearray = field(default_factory=bytearray)
    agent: list[tuple[int, bytes]] = field(default_factory=list)  # (start sample, mu-law)
    playhead: int = 0  # where the next agent frame would start playing

    def hear(self, frame: bytes) -> None:
        self.caller += frame

    def speak(self, frame: bytes) -> None:
        start = max(self.playhead, len(self.caller))
        self.agent.append((start, frame))
        self.playhead = start + len(frame)

    def clear(self) -> None:
        """Vobiz dropped the agent audio it had not played yet: drop it here too."""
        now = len(self.caller)
        kept: list[tuple[int, bytes]] = []
        for start, frame in self.agent:
            if start < now:
                kept.append((start, frame[: now - start]))
        self.agent = kept
        self.playhead = now

    @property
    def samples(self) -> int:
        return max(len(self.caller), self.playhead)

    @property
    def duration_s(self) -> float:
        return self.samples / SAMPLE_RATE

    def pcm(self) -> bytes:
        """Both voices mixed into 16-bit little-endian mono."""
        mix = array("i", [0]) * self.samples
        table = ULAW_TO_LINEAR
        for i, code in enumerate(self.caller):
            mix[i] = table[code]
        for start, frame in self.agent:
            for i, code in enumerate(frame, start):
                mix[i] += table[code]
        out = array("h", (max(-32768, min(32767, s)) for s in mix))
        if sys.byteorder == "big":
            out.byteswap()  # WAV is little-endian
        return out.tobytes()

    def write_wav(self, path: Path) -> None:
        with wave.open(str(path), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(SAMPLE_RATE)
            w.writeframes(self.pcm())


@dataclass
class RecordingStore:
    """A folder of recordings: ``<id>.wav`` and ``<id>.json`` per call."""

    folder: Path

    @classmethod
    def from_env(cls, env: dict[str, str] | None = None) -> RecordingStore | None:
        env = dict(os.environ) if env is None else env
        if env.get("CALLPROBE_RECORD", "1").strip().lower() in ("0", "false", "no", "off"):
            return None
        return cls(Path(env.get("CALLPROBE_RECORDINGS") or "recordings"))

    def _path(self, rec_id: str, suffix: str) -> Path:
        if not ID_PATTERN.fullmatch(rec_id):
            raise KeyError(rec_id)
        return self.folder / f"{rec_id}{suffix}"

    def save(self, rec_id: str, recorder: Recorder, meta: dict[str, Any]) -> None:
        self.folder.mkdir(parents=True, exist_ok=True)
        recorder.write_wav(self._path(rec_id, ".wav"))
        info = {"id": rec_id, **meta, "duration_s": round(recorder.duration_s, 1)}
        self._path(rec_id, ".json").write_text(
            json.dumps(info, ensure_ascii=False, indent=2), encoding="utf-8"
        )

    def list(self, limit: int = 20) -> list[dict[str, Any]]:
        """Newest first, without the transcripts."""
        if not self.folder.is_dir():
            return []
        found = []
        for p in sorted(self.folder.glob("*.json"), reverse=True):
            if not ID_PATTERN.fullmatch(p.stem) or not p.with_suffix(".wav").is_file():
                continue
            try:
                info = json.loads(p.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            found.append({k: v for k, v in info.items() if k != "transcript"})
            if len(found) >= limit:
                break
        return found

    def get(self, rec_id: str) -> dict[str, Any]:
        path = self._path(rec_id, ".json")
        if not path.is_file():
            raise KeyError(rec_id)
        info: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
        return info

    def audio(self, rec_id: str) -> Path:
        path = self._path(rec_id, ".wav")
        if not path.is_file():
            raise KeyError(rec_id)
        return path

    def delete(self, rec_id: str) -> None:
        wav, meta = self._path(rec_id, ".wav"), self._path(rec_id, ".json")
        if not wav.is_file() and not meta.is_file():
            raise KeyError(rec_id)
        for p in (wav, meta):
            p.unlink(missing_ok=True)
