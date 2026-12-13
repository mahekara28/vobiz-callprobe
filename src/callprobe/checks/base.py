"""The contract every check follows.

A check looks at one finished call and returns a :class:`CheckResult`. It never raises for a bad
call: an agent that did not answer is a ``fail`` with a reason, not an exception. Exceptions
inside a check are turned into ``error`` by :func:`run_checks`, so one broken check cannot hide
the others.
"""

from __future__ import annotations

import enum
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Protocol

from callprobe.gradium.stt import Transcript
from callprobe.recording import CallRecording
from callprobe.scenarios import Scenario


class Status(str, enum.Enum):
    PASS = "pass"
    FAIL = "fail"
    SKIP = "skip"
    ERROR = "error"


@dataclass(frozen=True)
class CheckResult:
    check: str
    status: Status
    detail: str
    value: float | None = None  # the headline number, in ``unit``
    unit: str = ""
    data: Mapping[str, object] = field(default_factory=dict)  # per-turn numbers for reports

    @property
    def passed(self) -> bool:
        return self.status is Status.PASS


@dataclass(frozen=True)
class Thresholds:
    latency_ms: float = 1500.0  # caller stops talking -> agent's first audible word
    gap_ms: float = 250.0  # longest silence inside a reply caused by late audio
    barge_in_ms: float = 800.0  # caller cuts in -> agent's audio stops


@dataclass
class CallContext:
    scenario: Scenario
    language: str
    recording: CallRecording
    transcripts: dict[int, Transcript] = field(default_factory=dict)  # agent turn -> text
    thresholds: Thresholds = field(default_factory=Thresholds)

    def reply_text(self, turn: int) -> str:
        transcript = self.transcripts.get(turn)
        return transcript.text if transcript else ""


class Check(Protocol):
    name: str

    async def run(self, ctx: CallContext) -> CheckResult: ...


async def run_checks(ctx: CallContext, checks: Sequence[Check]) -> list[CheckResult]:
    results = []
    for check in checks:
        try:
            results.append(await check.run(ctx))
        except Exception as exc:  # a broken check must not take down the run
            results.append(CheckResult(check.name, Status.ERROR, f"{type(exc).__name__}: {exc}"))
    return results
