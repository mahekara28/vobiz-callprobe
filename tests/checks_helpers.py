"""Build recorded calls by hand so checks can be tested without running one."""

from __future__ import annotations

from callprobe import audio, scenarios
from callprobe.checks.base import CallContext
from callprobe.gradium.stt import Transcript, Word
from callprobe.recording import CallerTurnRecord, CallRecording, Playback
from tests.fakes.sound import tone

SCENARIO = scenarios.parse(
    {
        "id": "t",
        "title": "T",
        "goal": "The agent reads back 48213.",
        "expect": {"digits": ["48213"]},
        "locales": {"en": {"turns": ["one", "two"]}},
    }
)


def recording(
    caller: list[tuple[float, float, bool]],
    chunks: list[tuple[float, bytes]],
    clears: list[float] | None = None,
) -> CallRecording:
    rec = CallRecording(stream_url="ws://test")
    rec.caller_turns = [
        CallerTurnRecord(i, f"turn {i}", start=s, end=e, interrupts=intr)
        for i, (s, e, intr) in enumerate(caller)
    ]
    playback = Playback()
    pending = sorted(clears or [])
    for at, data in chunks:
        while pending and pending[0] <= at:
            playback.clear(pending[0])
            rec.clears.append(pending.pop(0))
        rec.chunks.append(playback.queue(at, data))
    rec.clears.extend(pending)
    return rec


def transcript(text: str) -> Transcript:
    return Transcript(tuple(Word(w, i * 0.3) for i, w in enumerate(text.split())))


def context(rec: CallRecording, language: str = "en", **texts: str) -> CallContext:
    """``texts`` maps ``t0``/``t1``/``greeting`` to what the agent said in that turn."""
    keys = {"greeting": -1, **{f"t{i}": i for i in range(10)}}
    return CallContext(
        scenario=SCENARIO,
        language=language,
        recording=rec,
        transcripts={keys[k]: transcript(v) for k, v in texts.items()},
    )


SPEECH = tone(400)
SILENCE = audio.silence(300)
