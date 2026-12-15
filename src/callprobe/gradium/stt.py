"""Gradium speech-to-text, live: the caller's audio in, words and "they stopped" out.

Endpoint ``wss://api.gradium.ai/api/speech/asr``. Vobiz delivers the caller as mu-law 8 kHz and
Gradium accepts ``input_format: "ulaw_8000"``, so audio goes through untouched in 80 ms chunks.
``json_config.language`` is the call's language code.

Gradium replies with ``text`` (a word and its ``start_s``), ``end_text`` (its ``stop_s``) and,
every 80 ms, a ``step`` whose ``vad`` lists the probability that the speaker has stopped, over
horizons of 0.5, 1, 2 and 3 seconds.
"""

from __future__ import annotations

import base64
import unicodedata
from collections.abc import AsyncIterator
from dataclasses import dataclass

from callprobe.gradium.client import GradiumConfig, Session

STT_PATH = "/api/speech/asr"
CHUNK_BYTES = 640  # 80 ms of mu-law 8 kHz, Gradium's frame size
VAD_HORIZON_S = 0.5  # of the horizons Gradium reports, the quickest to react


def _unspaced(ch: str) -> bool:
    """Characters of scripts that do not separate words with spaces (kana, kanji, CJK marks)."""
    return unicodedata.east_asian_width(ch) in ("W", "F")


def close_unspaced_gaps(text: str) -> str:
    """Drop whitespace between two characters of an unspaced script.

    Gradium returns Japanese one character per word and puts spaces inside its words
    (``"し こ ま"``, seen on the live API). Japanese is written without spaces, so those go;
    spaces next to other scripts stay.
    """
    out: list[str] = []
    i = 0
    while i < len(text):
        if not text[i].isspace():
            out.append(text[i])
            i += 1
            continue
        j = i
        while j < len(text) and text[j].isspace():
            j += 1
        between_unspaced = out and j < len(text) and _unspaced(out[-1]) and _unspaced(text[j])
        if not between_unspaced:
            out.append(" ")
        i = j
    return "".join(out)


@dataclass(frozen=True)
class Heard:
    """A word (or a few) the caller said, ``start_s`` seconds into the audio sent so far."""

    text: str
    start_s: float


@dataclass(frozen=True)
class HeardEnd:
    """The last word ended ``stop_s`` seconds into the audio sent so far."""

    stop_s: float


@dataclass(frozen=True)
class Pause:
    """Gradium's voice-activity estimate, every 80 ms: how likely the speaker has stopped."""

    inactivity: float


ListenEvent = Heard | HeardEnd | Pause


def _inactivity(vad: object) -> float | None:
    if not isinstance(vad, list):
        return None
    entries = [v for v in vad if isinstance(v, dict) and "inactivity_prob" in v]
    if not entries:
        return None
    best = min(entries, key=lambda v: abs(float(v.get("horizon_s", 0.0)) - VAD_HORIZON_S))
    return float(best["inactivity_prob"])


class Listener:
    """One STT session that stays open for a whole phone call.

    Feed it the caller's mu-law audio as it arrives with ``send``; read ``events`` for words
    (``Heard``, ``HeardEnd``) and for ``Pause``. On the live API words arrive about a second
    behind the audio, and the pause estimate passes 0.99 about 0.8 s after the caller goes quiet.
    """

    def __init__(self, config: GradiumConfig, language: str, *, model: str = "default") -> None:
        setup = {
            "model_name": model,
            "input_format": "ulaw_8000",
            "json_config": {"language": language},
        }
        self._session = Session(config, STT_PATH, setup)
        self._pending = bytearray()

    async def __aenter__(self) -> Listener:
        await self._session.__aenter__()
        return self

    async def __aexit__(self, *exc: object) -> None:
        await self._session.close()

    async def send(self, ulaw: bytes) -> None:
        self._pending += ulaw
        while len(self._pending) >= CHUNK_BYTES:
            chunk = bytes(self._pending[:CHUNK_BYTES])
            del self._pending[:CHUNK_BYTES]
            await self._session.send({"type": "audio", "audio": base64.b64encode(chunk).decode()})

    async def events(self) -> AsyncIterator[ListenEvent]:
        async for msg in self._session.stream():
            kind = msg.get("type")
            if kind == "text" and str(msg.get("text", "")).strip():
                yield Heard(str(msg["text"]).strip(), float(msg.get("start_s", 0.0)))
            elif kind == "end_text" and msg.get("stop_s") is not None:
                yield HeardEnd(float(msg["stop_s"]))
            elif kind == "step":
                inactivity = _inactivity(msg.get("vad"))
                if inactivity is not None:
                    yield Pause(inactivity)
