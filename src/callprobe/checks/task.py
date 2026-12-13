"""Task completion: did the agent actually do what the caller needed?

The other checks measure *how* the agent spoke. This one asks whether the conversation reached
the scenario's ``goal``, which needs judgement, so it is delegated to a :class:`Judge`. The
default judge is Claude (``callprobe[judge]``, ``ANTHROPIC_API_KEY``); without one the check is
skipped, never guessed.

The judge sees the caller's lines and the agent's transcribed replies, in order, and returns a
strict JSON verdict through structured outputs.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from typing import Any, Protocol

from callprobe.checks.base import CallContext, CheckResult, Status

DEFAULT_MODEL = "claude-opus-5-5"

VERDICT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "passed": {"type": "boolean"},
        "reason": {"type": "string"},
    },
    "required": ["passed", "reason"],
    "additionalProperties": False,
}

SYSTEM_PROMPT = (
    "You grade phone calls between a caller and an automated voice agent. You get the goal a "
    "correct agent should reach and the conversation, with the agent's side transcribed by "
    "speech recognition (so expect small recognition errors and judge the meaning, not the "
    "spelling). The agent has no booking system unless the conversation shows one: a clear, "
    "helpful answer that moves the caller toward the goal counts. Answer in English. Set "
    "passed to true only if the goal is met; give a one-sentence reason a developer can act on."
)


@dataclass(frozen=True)
class Verdict:
    passed: bool
    reason: str


class Judge(Protocol):
    async def judge(self, goal: str, conversation: list[tuple[str, str]]) -> Verdict: ...


def format_conversation(conversation: list[tuple[str, str]]) -> str:
    return "\n".join(f"{speaker.upper()}: {text}" for speaker, text in conversation)


class AnthropicJudge:
    """Claude as the judge, via the official ``anthropic`` SDK with structured outputs."""

    def __init__(self, model: str | None = None, client: Any = None) -> None:
        self.model = model or os.environ.get("CALLPROBE_JUDGE_MODEL", DEFAULT_MODEL)
        if client is None:
            try:
                from anthropic import AsyncAnthropic
            except ImportError as exc:  # pragma: no cover - depends on the environment
                raise RuntimeError(
                    "the task judge needs the anthropic SDK: pip install 'callprobe[judge]'"
                ) from exc
            client = AsyncAnthropic()
        self.client = client

    @classmethod
    def from_env(cls) -> AnthropicJudge | None:
        """A judge if credentials are configured, else ``None`` (the task check is skipped)."""
        if not (os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN")):
            return None
        try:
            return cls()
        except RuntimeError:
            return None

    async def judge(self, goal: str, conversation: list[tuple[str, str]]) -> Verdict:
        prompt = (
            f"<goal>\n{goal}\n</goal>\n\n<conversation>\n"
            f"{format_conversation(conversation)}\n</conversation>"
        )
        response = await self.client.beta.messages.create(
            model=self.model,
            max_tokens=2048,
            system=SYSTEM_PROMPT,
            messages=[{"role": "user", "content": prompt}],
            output_config={
                "effort": "low",
                "format": {"type": "json_schema", "schema": VERDICT_SCHEMA},
            },
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
        )
        if response.stop_reason == "refusal":
            raise RuntimeError("the judge model declined to grade this call")
        text = next((b.text for b in response.content if b.type == "text"), None)
        if text is None:
            raise RuntimeError(
                f"the judge returned no verdict (stop_reason {response.stop_reason})"
            )
        data = json.loads(text)
        return Verdict(passed=bool(data["passed"]), reason=str(data["reason"]))


class TaskCheck:
    name = "task"

    def __init__(self, judge: Judge | None) -> None:
        self.judge_impl = judge

    async def run(self, ctx: CallContext) -> CheckResult:
        if self.judge_impl is None:
            return CheckResult(
                self.name, Status.SKIP, "no judge configured (set ANTHROPIC_API_KEY)"
            )
        conversation: list[tuple[str, str]] = []
        greeting = ctx.reply_text(-1)
        if greeting:
            conversation.append(("agent", greeting))
        for caller in ctx.recording.caller_turns:
            conversation.append(("caller", caller.text))
            reply = ctx.reply_text(caller.index)
            conversation.append(("agent", reply or "(no reply)"))
        if not any(speaker == "agent" and text != "(no reply)" for speaker, text in conversation):
            return CheckResult(self.name, Status.FAIL, "the agent never said anything")
        verdict = await self.judge_impl.judge(ctx.scenario.goal, conversation)
        status = Status.PASS if verdict.passed else Status.FAIL
        return CheckResult(self.name, status, verdict.reason)
