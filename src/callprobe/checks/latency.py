"""Response latency: from the caller's last word to the agent's first audible word.

This is the delay a caller actually hears. It is measured from the end of the caller's audio
to the first frame of the agent's reply that is above the speech threshold, so an agent that
sends a few hundred milliseconds of silence first does not get credit for it.

Interrupting turns are left to the barge-in check. A turn with no reply at all fails the check.
"""

from __future__ import annotations

from statistics import median

from callprobe.checks.base import CallContext, CheckResult, Status


class LatencyCheck:
    name = "latency"

    async def run(self, ctx: CallContext) -> CheckResult:
        rec = ctx.recording
        limit = ctx.thresholds.latency_ms
        per_turn: dict[str, float] = {}
        silent: list[int] = []
        for caller in rec.caller_turns:
            if caller.interrupts or caller.end is None:
                continue
            reply = rec.agent_turn(caller.index)
            heard = None
            if reply is not None:
                heard = reply.first_speech_at or reply.first_audio_at
            if heard is None:
                silent.append(caller.index + 1)
                continue
            per_turn[f"turn {caller.index + 1}"] = round((heard - caller.end) * 1000)
        if silent:
            turns = ", ".join(str(t) for t in silent)
            return CheckResult(
                self.name, Status.FAIL, f"no reply to caller turn {turns}", data=per_turn
            )
        if not per_turn:
            return CheckResult(self.name, Status.SKIP, "no turns to measure")
        worst = max(per_turn.values())
        status = Status.PASS if worst <= limit else Status.FAIL
        detail = f"worst {worst:.0f} ms, median {median(per_turn.values()):.0f} ms"
        if status is Status.FAIL:
            detail += f" (limit {limit:.0f} ms)"
        return CheckResult(self.name, status, detail, worst, "ms", data=per_turn)
