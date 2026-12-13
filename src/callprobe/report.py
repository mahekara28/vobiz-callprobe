"""Render a run as a markdown report card (``report.md``).

The card is built for pull requests and CI summaries: one matrix of scenario x language with a
mark per check, then the reason for every failure. It is rendered from ``results.json`` only,
so ``callprobe report <run dir>`` can re-render an old run.
"""

from __future__ import annotations

from pathlib import Path

from callprobe import languages
from callprobe.checks import CHECK_NAMES, Status
from callprobe.results import CaseResult, RunResult

MARK = {Status.PASS: "✅", Status.FAIL: "❌", Status.SKIP: "➖", Status.ERROR: "⚠️"}
LABEL = {
    "language": "Lang. match",
    "latency": "Latency",
    "gaps": "Gaps",
    "barge_in": "Barge-in",
    "readback": "Read-back",
    "task": "Task",
}


def _language(code: str) -> str:
    try:
        lang = languages.get(code)
    except languages.UnknownLanguageError:
        return code
    return f"{lang.name} ({code})"


def _cell(case: CaseResult, check: str) -> str:
    result = case.check(check)
    if result is None:
        return MARK[Status.ERROR] if case.error else "·"
    mark = MARK[result.status]
    if result.value is not None and result.unit == "ms":
        return f"{mark} {result.value:.0f} ms"
    return mark


def to_markdown(run: RunResult) -> str:
    summary = run.summary()
    total = len(run.cases)
    lines = [
        "# callprobe report card",
        "",
        f"**Target** `{run.target}` · **Run** `{run.id}` · **Calls** {total}"
        + (" · **Demo mode** (simulated agent and speech)" if run.demo else ""),
        "",
        " · ".join(f"{MARK[Status(s)]} {n} {s}" for s, n in summary.items() if n) or "No calls.",
        "",
    ]
    if not run.cases:
        return "\n".join(lines) + "\n"
    header = ["Scenario", "Language", *(LABEL[c] for c in CHECK_NAMES), "Result"]
    lines += ["| " + " | ".join(header) + " |", "|" + "---|" * len(header)]
    for case in run.cases:
        row = [
            f"`{case.scenario}`",
            _language(case.language),
            *(_cell(case, c) for c in CHECK_NAMES),
            f"{MARK[case.status]} **{case.status.value}**",
        ]
        lines.append("| " + " | ".join(row) + " |")

    problems = [c for c in run.cases if c.status in (Status.FAIL, Status.ERROR)]
    if problems:
        lines += ["", "## What went wrong", ""]
        for case in problems:
            lines.append(f"### `{case.scenario}` · {_language(case.language)}")
            lines.append("")
            if case.error:
                lines.append(f"- ⚠️ **call**: {case.error}")
            for result in case.checks:
                if result.status in (Status.FAIL, Status.ERROR):
                    lines.append(f"- {MARK[result.status]} **{result.check}**: {result.detail}")
            agent_lines = [t for t in case.turns if t.speaker == "agent" and t.text]
            if agent_lines:
                lines += ["", "<details><summary>Transcript</summary>", ""]
                for turn in case.turns:
                    if turn.text:
                        who = "📞 caller" if turn.speaker == "caller" else "🤖 agent"
                        lines.append(f"> **{who}**: {turn.text}  ")
                lines += ["", "</details>"]
            lines.append("")
    lines += [
        "",
        "Legend: ✅ pass · ❌ fail · ➖ skipped (not applicable) · ⚠️ error. "
        "Latency is the worst turn; barge-in is time the agent kept talking after being cut off.",
    ]
    return "\n".join(lines).rstrip() + "\n"


def write(run: RunResult, run_dir: Path) -> Path:
    path = run_dir / "report.md"
    path.write_text(to_markdown(run), encoding="utf-8")
    return path
