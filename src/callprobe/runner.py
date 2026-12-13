"""Run the scenario x language matrix against one agent.

For each case the runner:

1. synthesizes the caller's lines in that language (Gradium TTS, cached on disk),
2. asks the agent's answer URL for its media socket, as Vobiz would on an inbound call,
3. places the call through the emulator,
4. transcribes every agent reply (Gradium STT, ``language: "any"``),
5. scores the call with the checks, and saves audio and ``results.json``.

Speech is behind the small :class:`Speech` protocol so the same runner drives the real Gradium
API or the offline demo. Progress is reported as plain dict events, which the CLI prints and the
web UI streams to the browser.
"""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Protocol

from websockets.exceptions import WebSocketException

from callprobe import audio, results
from callprobe.answer import AnswerError, resolve_stream
from callprobe.checks import (
    CallContext,
    Judge,
    Status,
    Thresholds,
    default_checks,
    run_checks,
)
from callprobe.emulator import CallerTurn, Emulator, Timing
from callprobe.gradium import GradiumConfig, GradiumError, Transcript, synthesize, transcribe
from callprobe.gradium import voices as gradium_voices
from callprobe.gradium.cache import AudioCache
from callprobe.protocol import ProtocolError
from callprobe.recording import CallRecording
from callprobe.results import CaseResult, RunResult, TurnSummary
from callprobe.scenarios import Scenario

Event = dict[str, Any]
EventSink = Callable[[Event], None]


class Speech(Protocol):
    """Text-to-speech, speech-to-text and voice choice for the runner."""

    async def synthesize(self, text: str, voice: str) -> bytes: ...

    async def transcribe(self, ulaw: bytes) -> Transcript: ...

    async def voices_for(
        self, codes: list[str], overrides: Mapping[str, str]
    ) -> dict[str, str]: ...


class GradiumSpeech:
    """The real thing: Gradium's hosted TTS and STT."""

    def __init__(self, config: GradiumConfig, model: str = "default") -> None:
        self.config = config
        self.model = model

    async def synthesize(self, text: str, voice: str) -> bytes:
        return await synthesize(text, voice, self.config, model=self.model)

    async def transcribe(self, ulaw: bytes) -> Transcript:
        return await transcribe(ulaw, self.config, language="any")

    async def voices_for(self, codes: list[str], overrides: Mapping[str, str]) -> dict[str, str]:
        return await gradium_voices.resolve(codes, self.config, overrides)


@dataclass
class RunConfig:
    target: str  # the agent's answer URL (http/https) or its media socket (ws/wss)
    scenarios: list[Scenario]
    languages: list[str]
    out_dir: Path = Path("callprobe-results")
    cache_dir: Path | None = Path(".callprobe-cache")  # None: synthesize every time
    voices: dict[str, str] = field(default_factory=dict)
    concurrency: int = 1
    via_answer_host: bool = False
    timing: Timing = field(default_factory=Timing)
    thresholds: Thresholds = field(default_factory=Thresholds)
    tts_model: str = "default"
    demo: bool = False


def new_run_id() -> str:
    return datetime.now().strftime("%Y%m%d-%H%M%S")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


async def _stream_url(config: RunConfig) -> str:
    if config.target.startswith(("ws://", "wss://")):
        return config.target
    spec = await resolve_stream(config.target, via_answer_host=config.via_answer_host)
    return spec.url


def _turns(rec: CallRecording, transcripts: dict[int, Transcript]) -> list[TurnSummary]:
    out: list[TurnSummary] = []
    for agent_turn in rec.agent_turns():
        text = transcripts[agent_turn.index].text if agent_turn.index in transcripts else ""
        if agent_turn.chunks:
            out.append(
                TurnSummary(
                    "agent",
                    agent_turn.index,
                    text,
                    round(agent_turn.chunks[0].play_start, 3),
                    round(agent_turn.play_end or 0.0, 3),
                )
            )
    for caller in rec.caller_turns:
        out.append(
            TurnSummary(
                "caller",
                caller.index,
                caller.text,
                None if caller.start is None else round(caller.start, 3),
                None if caller.end is None else round(caller.end, 3),
                caller.interrupts,
            )
        )
    out.sort(key=lambda t: t.start_s if t.start_s is not None else float("inf"))
    return out


class Runner:
    def __init__(
        self,
        config: RunConfig,
        speech: Speech,
        judge: Judge | None = None,
        on_event: EventSink | None = None,
        run_id: str | None = None,
    ) -> None:
        self.config = config
        self.speech = speech
        self.checks = default_checks(judge)
        self.emit: EventSink = on_event or (lambda event: None)
        self.cache = AudioCache(config.cache_dir) if config.cache_dir else None
        self.run = RunResult(
            id=run_id or new_run_id(), started_at=_now(), target=config.target, demo=config.demo
        )
        self.run_dir = config.out_dir / self.run.id
        self._save_lock = asyncio.Lock()

    async def _caller_audio(
        self, scenario: Scenario, language: str, voice: str
    ) -> list[CallerTurn]:
        locale = scenario.locales[language]
        turns = []
        for turn in locale.turns:
            if self.cache is None:
                data = await self.speech.synthesize(turn.say, voice)
            else:
                data = await self.cache.fetch(
                    self.config.tts_model, voice, turn.say, self.speech.synthesize
                )
            turns.append(CallerTurn(turn.say, data, turn.pause_ms, turn.interrupt_after_ms))
        return turns

    def _save_audio(self, case_dir: Path, name: str, data: bytes, case: CaseResult) -> None:
        if not data:
            return
        path = case_dir / f"{name}.wav"
        audio.write_wav(path, data)
        case.audio[name] = str(path.relative_to(self.run_dir))

    async def _case(self, scenario: Scenario, language: str, voice: str) -> CaseResult:
        case = CaseResult(scenario.id, language, voice, Status.SKIP)
        emit = self.emit
        key = {"scenario": scenario.id, "language": language}
        try:
            emit({"type": "case_phase", **key, "phase": "synthesizing"})
            caller_turns = await self._caller_audio(scenario, language, voice)
            emit({"type": "case_phase", **key, "phase": "dialing"})
            stream_url = await _stream_url(self.config)
            emit({"type": "case_phase", **key, "phase": "on call"})
            rec = await Emulator(stream_url, caller_turns, self.config.timing).run()
            case.duration_s = round(rec.ended_at, 2)
            emit({"type": "case_phase", **key, "phase": "transcribing"})
            transcripts: dict[int, Transcript] = {}
            for agent_turn in rec.agent_turns():
                if agent_turn.chunks:
                    transcripts[agent_turn.index] = await self.speech.transcribe(agent_turn.audio)
            emit({"type": "case_phase", **key, "phase": "scoring"})
            ctx = CallContext(scenario, language, rec, transcripts, self.config.thresholds)
            case.checks = await run_checks(ctx, self.checks)
            case.turns = _turns(rec, transcripts)
            case.error = rec.error
            case.marks = [{"t": round(t, 3), "kind": "clearAudio"} for t in rec.clears]
            case_dir = self.run_dir / scenario.id / language
            for i, turn in enumerate(caller_turns):
                self._save_audio(case_dir, f"caller-{i + 1}", turn.audio, case)
            for agent_turn in rec.agent_turns():
                name = "agent-greeting" if agent_turn.index < 0 else f"agent-{agent_turn.index + 1}"
                self._save_audio(case_dir, name, agent_turn.audio, case)
        except (
            AnswerError,
            GradiumError,
            ProtocolError,
            WebSocketException,
            OSError,
            asyncio.TimeoutError,
        ) as exc:
            case.error = str(exc) or type(exc).__name__
        case.status = results.overall(case.checks, case.error)
        return case

    async def _save(self) -> None:
        async with self._save_lock:
            results.save(self.run, self.run_dir)

    async def execute(self) -> RunResult:
        config = self.config
        cases = [
            (s, lang)
            for s in config.scenarios
            for lang in config.languages
            if s.locale(lang) is not None
        ]
        self.emit(
            {
                "type": "run_started",
                "run_id": self.run.id,
                "target": config.target,
                "demo": config.demo,
                "cases": [{"scenario": s.id, "language": lang} for s, lang in cases],
            }
        )
        used = list(dict.fromkeys(lang for _, lang in cases))
        voices = await self.speech.voices_for(used, config.voices) if used else {}
        semaphore = asyncio.Semaphore(max(1, config.concurrency))

        async def one(scenario: Scenario, language: str) -> None:
            async with semaphore:
                self.emit({"type": "case_started", "scenario": scenario.id, "language": language})
                case = await self._case(scenario, language, voices[language])
                self.run.cases.append(case)
                await self._save()
                self.emit({"type": "case_finished", "case": results.to_dict(self.run)["cases"][-1]})

        await asyncio.gather(*(one(s, lang) for s, lang in cases))
        order = {(s.id, lang): i for i, (s, lang) in enumerate(cases)}
        self.run.cases.sort(key=lambda c: order[(c.scenario, c.language)])
        self.run.finished_at = _now()
        await self._save()
        self.emit({"type": "run_finished", "run_id": self.run.id, "summary": self.run.summary()})
        return self.run


async def run_matrix(
    config: RunConfig,
    speech: Speech,
    judge: Judge | None = None,
    on_event: EventSink | None = None,
) -> RunResult:
    return await Runner(config, speech, judge, on_event).execute()


def print_event(event: Event) -> None:
    """A compact console view of runner events."""
    kind = event["type"]
    with contextlib.suppress(KeyError):
        if kind == "run_started":
            print(
                f"callprobe run {event['run_id']}: {len(event['cases'])} calls -> {event['target']}"
            )
        elif kind == "case_finished":
            case = event["case"]
            marks = " ".join(f"{c['check']}:{c['status']}" for c in case["checks"])
            line = f"  {case['status'].upper():5} {case['scenario']}/{case['language']}  {marks}"
            if case.get("error"):
                line += f"  ({case['error']})"
            print(line)
        elif kind == "run_finished":
            summary = ", ".join(f"{n} {s}" for s, n in event["summary"].items() if n)
            print(f"done: {summary}")
