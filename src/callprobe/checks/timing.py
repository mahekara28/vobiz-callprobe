"""Timing checks that need the simulated phone line: playback gaps and barge-in.

**Gaps.** An agent streams its reply while it is still being generated. If the next chunk
arrives after the previous one has finished playing, the caller hears dead air mid-sentence.
The check reports the longest such gap inside any reply.

**Barge-in.** When the caller talks over the agent, the agent should stop. The check measures
how long the agent's audio kept playing after the caller started, using ``clearAudio`` when the
agent sent one and the end of its queued audio when it did not.
"""

from __future__ import annotations

from callprobe.checks.base import CallContext, CheckResult, Status

GAP_TOLERANCE_S = 0.06  # jitter below this is not audible on a phone line


class GapsCheck:
    name = "gaps"

    async def run(self, ctx: CallContext) -> CheckResult:
        limit = ctx.thresholds.gap_ms
        per_turn: dict[str, float] = {}
        for turn in ctx.recording.agent_turns():
            longest = 0.0
            for prev, chunk in zip(turn.chunks, turn.chunks[1:], strict=False):
                silence = chunk.at - prev.play_end
                if silence > GAP_TOLERANCE_S:
                    longest = max(longest, silence)
            if turn.chunks:
                label = "greeting" if turn.index < 0 else f"turn {turn.index + 1}"
                per_turn[label] = round(longest * 1000)
        if not per_turn:
            return CheckResult(self.name, Status.SKIP, "agent sent no audio")
        worst = max(per_turn.values())
        if worst <= limit:
            detail = "no audible gaps" if worst == 0 else f"longest gap {worst:.0f} ms"
            return CheckResult(self.name, Status.PASS, detail, worst, "ms", data=per_turn)
        return CheckResult(
            self.name,
            Status.FAIL,
            f"longest gap {worst:.0f} ms (limit {limit:.0f} ms): audio arrived late",
            worst,
            "ms",
            data=per_turn,
        )


class BargeInCheck:
    name = "barge_in"

    async def run(self, ctx: CallContext) -> CheckResult:
        rec = ctx.recording
        cut_ins = [t for t in rec.caller_turns if t.interrupts and t.start is not None]
        if not cut_ins:
            return CheckResult(self.name, Status.SKIP, "scenario has no interruption")
        limit = ctx.thresholds.barge_in_ms
        per_turn: dict[str, float] = {}
        for turn in cut_ins:
            assert turn.start is not None
            stopped = rec.audible_until(turn.start)
            if stopped <= turn.start:
                continue  # the agent had already finished; nothing to stop
            per_turn[f"turn {turn.index + 1}"] = round((stopped - turn.start) * 1000)
        if not per_turn:
            return CheckResult(
                self.name, Status.SKIP, "agent had finished speaking before the caller cut in"
            )
        worst = max(per_turn.values())
        cleared = bool(rec.clears)
        how = "sent clearAudio" if cleared else "never sent clearAudio"
        status = Status.PASS if worst <= limit else Status.FAIL
        detail = f"kept talking {worst:.0f} ms after the caller cut in; {how}"
        if status is Status.FAIL:
            detail += f" (limit {limit:.0f} ms)"
        return CheckResult(self.name, status, detail, worst, "ms", data=per_turn)
