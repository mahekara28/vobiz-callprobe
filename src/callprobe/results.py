"""The saved outcome of a run: ``results.json`` plus the call audio, one folder per run.

A run directory looks like::

    callprobe-results/2026-12-13T19-30-05/
      results.json                       # everything below, machine-readable
      order-readback/hi/caller-1.wav     # what the agent heard
      order-readback/hi/agent.wav        # everything the agent said, as played
      report.md, report.html             # written by callprobe.report

``results.json`` holds no credentials. It is the single input for the markdown, HTML and web
reports, so a run can be re-rendered or shared without re-running any calls.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from callprobe.checks.base import CheckResult, Status

SCHEMA_VERSION = 1


@dataclass
class TurnSummary:
    speaker: str  # "caller" or "agent"
    index: int  # caller turn index, or the turn an agent reply answers (-1 is the greeting)
    text: str
    start_s: float | None = None
    end_s: float | None = None
    interrupts: bool = False


@dataclass
class CaseResult:
    scenario: str
    language: str
    voice: str
    status: Status  # worst of the checks: error > fail > pass > skip
    checks: list[CheckResult] = field(default_factory=list)
    turns: list[TurnSummary] = field(default_factory=list)
    duration_s: float = 0.0
    audio: dict[str, str] = field(default_factory=dict)  # name -> path relative to the run dir
    marks: list[dict[str, Any]] = field(default_factory=list)  # timeline events, e.g. clearAudio
    error: str | None = None

    @property
    def key(self) -> str:
        return f"{self.scenario}/{self.language}"

    def check(self, name: str) -> CheckResult | None:
        return next((c for c in self.checks if c.check == name), None)


@dataclass
class RunResult:
    id: str
    started_at: str
    target: str
    cases: list[CaseResult] = field(default_factory=list)
    finished_at: str | None = None
    demo: bool = False
    schema_version: int = SCHEMA_VERSION

    @property
    def languages(self) -> list[str]:
        return list(dict.fromkeys(c.language for c in self.cases))

    @property
    def scenarios(self) -> list[str]:
        return list(dict.fromkeys(c.scenario for c in self.cases))

    def summary(self) -> dict[str, int]:
        counts = {s.value: 0 for s in Status}
        for case in self.cases:
            counts[case.status.value] += 1
        return counts

    def case(self, scenario: str, language: str) -> CaseResult | None:
        return next(
            (c for c in self.cases if c.scenario == scenario and c.language == language), None
        )


_SEVERITY = {Status.ERROR: 3, Status.FAIL: 2, Status.PASS: 1, Status.SKIP: 0}


def overall(checks: list[CheckResult], error: str | None = None) -> Status:
    if error:
        return Status.ERROR
    if not checks:
        return Status.SKIP
    return max((c.status for c in checks), key=lambda s: _SEVERITY[s])


def to_dict(run: RunResult) -> dict[str, Any]:
    data: dict[str, Any] = json.loads(json.dumps(asdict(run), default=_encode))
    return data


def _encode(value: object) -> object:
    if isinstance(value, Status):
        return value.value
    raise TypeError(f"cannot serialise {type(value).__name__}")


def save(run: RunResult, run_dir: Path) -> Path:
    run_dir.mkdir(parents=True, exist_ok=True)
    path = run_dir / "results.json"
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(to_dict(run), ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)
    return path


def from_dict(data: dict[str, Any]) -> RunResult:
    if data.get("schema_version") != SCHEMA_VERSION:
        raise ValueError(f"unsupported results schema {data.get('schema_version')!r}")
    cases = []
    for raw in data["cases"]:
        checks = [CheckResult(**{**c, "status": Status(c["status"])}) for c in raw["checks"]]
        turns = [TurnSummary(**t) for t in raw["turns"]]
        cases.append(
            CaseResult(**{**raw, "status": Status(raw["status"]), "checks": checks, "turns": turns})
        )
    return RunResult(**{**data, "cases": cases})


def load(path: Path) -> RunResult:
    if path.is_dir():
        path = path / "results.json"
    return from_dict(json.loads(path.read_text(encoding="utf-8")))
