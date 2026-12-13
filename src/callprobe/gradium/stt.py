"""Gradium speech-to-text: the agent's reply audio in, words with timestamps out.

Endpoint ``wss://api.gradium.ai/api/speech/asr``. The agent's audio is recorded straight off the
Vobiz stream as mu-law 8 kHz, and Gradium accepts ``input_format: "ulaw_8000"``, so it is sent
as-is in 80 ms chunks. ``json_config.language`` is one of the 15 codes, or ``"any"`` to let
Gradium detect it (which is what the language check wants: it must not hint the answer).
"""

from __future__ import annotations

import base64
from dataclasses import dataclass, field

from callprobe.gradium.client import GradiumConfig, Session

STT_PATH = "/api/speech/asr"
CHUNK_BYTES = 640  # 80 ms of mu-law 8 kHz, Gradium's frame size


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
        return " ".join(w.text for w in self.words)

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
