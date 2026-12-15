"""Gradium speech-to-text: the agent's reply audio in, words with timestamps out.

Endpoint ``wss://api.gradium.ai/api/speech/asr``. The agent's audio is recorded straight off the
Vobiz stream as mu-law 8 kHz, and Gradium accepts ``input_format: "ulaw_8000"``, so it is sent
as-is in 80 ms chunks. ``json_config.language`` is one of the 15 codes, or ``"any"`` to let
Gradium detect it (which is what the language check wants: it must not hint the answer).
"""

from __future__ import annotations

import base64
import unicodedata
from collections.abc import AsyncIterator
from dataclasses import dataclass, field

from callprobe.gradium.client import GradiumConfig, Session

STT_PATH = "/api/speech/asr"
CHUNK_BYTES = 640  # 80 ms of mu-law 8 kHz, Gradium's frame size


def _unspaced(ch: str) -> bool:
    """Characters of scripts that do not separate words with spaces (kana, kanji, CJK marks)."""
    return unicodedata.east_asian_width(ch) in ("W", "F")


def close_unspaced_gaps(text: str) -> str:
    """Drop whitespace that sits between two characters of an unspaced script."""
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
class Word:
    text: str
    start_s: float
    stop_s: float | None = None


@dataclass(frozen=True)
class Transcript:
    words: tuple[Word, ...] = field(default_factory=tuple)

    @property
    def text(self) -> str:
        """The words as text. Gradium separates Japanese characters with spaces, within and
        between its words (seen on the live API); those spaces are removed, as Japanese and
        Chinese are written without them. Spaces next to other scripts are kept."""
        return close_unspaced_gaps(" ".join(w.text for w in self.words))

    @property
    def empty(self) -> bool:
        return not self.words


async def transcribe(
    ulaw: bytes,
    config: GradiumConfig,
    *,
    language: str = "any",
    model: str = "default",
    keywords: list[str] | None = None,
) -> Transcript:
    """Transcribe mu-law 8 kHz audio. ``keywords`` boosts words such as names or numbers."""
    if not ulaw:
        return Transcript()
    json_config: dict[str, object] = {"language": language}
    if keywords:
        json_config["keywords"] = {"words": keywords, "boost": 3}
    setup = {"model_name": model, "input_format": "ulaw_8000", "json_config": json_config}
    words: list[Word] = []
    open_streams: dict[object, int] = {}  # stream_id -> index of its word awaiting end_text
    async with Session(config, STT_PATH, setup) as session:
        for i in range(0, len(ulaw), CHUNK_BYTES):
            chunk = base64.b64encode(ulaw[i : i + CHUNK_BYTES]).decode()
            await session.send({"type": "audio", "audio": chunk})
        await session.send({"type": "end_of_stream"})
        async for msg in session.messages():
            kind = msg.get("type")
            if kind == "text" and str(msg.get("text", "")).strip():
                open_streams[msg.get("stream_id")] = len(words)
                words.append(Word(str(msg["text"]).strip(), float(msg.get("start_s", 0.0))))
            elif kind == "end_text":
                index = open_streams.pop(msg.get("stream_id"), None)
                if index is not None and msg.get("stop_s") is not None:
                    word = words[index]
                    words[index] = Word(word.text, word.start_s, float(msg["stop_s"]))
    return Transcript(tuple(words))


# ---- live listening -------------------------------------------------------------------------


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

VAD_HORIZON_S = 0.5  # of the horizons Gradium reports (0.5, 1, 2, 3 s), the quickest to react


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
    (``Heard``, ``HeardEnd``) and for ``Pause``, Gradium's estimate that the caller has finished
    speaking. On the live API words arrive about a second behind the audio, and the pause
    estimate passes 0.99 about 0.8 s after the caller goes quiet.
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
