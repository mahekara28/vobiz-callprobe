from callprobe.checks import CheckResult, LatencyCheck, Status, run_checks
from tests.checks_helpers import SILENCE, SPEECH, context, recording


async def test_latency_passes_and_reports_per_turn():
    rec = recording([(1.0, 2.0, False), (5.0, 6.0, False)], [(2.6, SPEECH), (6.9, SPEECH)])
    result = await LatencyCheck().run(context(rec))
    assert result.status is Status.PASS
    assert result.data == {"turn 1": 600, "turn 2": 900}
    assert result.value == 900
    assert result.unit == "ms"


async def test_latency_ignores_leading_silence():
    rec = recording([(1.0, 2.0, False)], [(2.1, SILENCE + SPEECH)])
    result = await LatencyCheck().run(context(rec))
    assert result.data == {"turn 1": 400}


async def test_latency_fails_over_threshold():
    rec = recording([(1.0, 2.0, False)], [(4.0, SPEECH)])
    result = await LatencyCheck().run(context(rec))
    assert result.status is Status.FAIL
    assert "limit 1500 ms" in result.detail


async def test_latency_fails_when_agent_never_replies():
    rec = recording([(1.0, 2.0, False), (5.0, 6.0, False)], [(2.5, SPEECH)])
    result = await LatencyCheck().run(context(rec))
    assert result.status is Status.FAIL
    assert result.detail == "no reply to caller turn 2"


async def test_latency_skips_interrupting_turns():
    rec = recording([(1.0, 2.0, False), (3.0, 3.5, True)], [(2.5, SPEECH), (3.9, SPEECH)])
    result = await LatencyCheck().run(context(rec))
    assert list(result.data) == ["turn 1"]


async def test_run_checks_turns_exceptions_into_errors():
    class Broken:
        name = "broken"

        async def run(self, ctx) -> CheckResult:
            raise RuntimeError("oops")

    rec = recording([(1.0, 2.0, False)], [(2.5, SPEECH)])
    results = await run_checks(context(rec), [Broken(), LatencyCheck()])
    assert [r.status for r in results] == [Status.ERROR, Status.PASS]
    assert results[0].detail == "RuntimeError: oops"
    assert not results[0].passed and results[1].passed
