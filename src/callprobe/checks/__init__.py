"""Checks that score one finished call. See ``docs/checks.md``."""

from __future__ import annotations

from callprobe.checks.base import (
    CallContext,
    Check,
    CheckResult,
    Status,
    Thresholds,
    run_checks,
)
from callprobe.checks.language import LanguageCheck
from callprobe.checks.latency import LatencyCheck
from callprobe.checks.readback import ReadbackCheck
from callprobe.checks.task import AnthropicJudge, Judge, TaskCheck, Verdict
from callprobe.checks.timing import BargeInCheck, GapsCheck

CHECK_NAMES = ("language", "latency", "gaps", "barge_in", "readback", "task")


def default_checks(judge: Judge | None = None) -> list[Check]:
    """Every check, in report order. ``task`` is skipped unless a judge is given."""
    return [
        LanguageCheck(),
        LatencyCheck(),
        GapsCheck(),
        BargeInCheck(),
        ReadbackCheck(),
        TaskCheck(judge),
    ]


__all__ = [
    "CHECK_NAMES",
    "AnthropicJudge",
    "BargeInCheck",
    "CallContext",
    "Check",
    "CheckResult",
    "GapsCheck",
    "Judge",
    "LanguageCheck",
    "LatencyCheck",
    "ReadbackCheck",
    "Status",
    "TaskCheck",
    "Thresholds",
    "Verdict",
    "default_checks",
    "run_checks",
]
