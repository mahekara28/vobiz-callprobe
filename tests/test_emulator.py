import pytest

from callprobe.emulator import CallerTurn, Timing, run_call
from tests.fakes.agent import FakeAgent
from tests.fakes.sound import speech_for

FAST = Timing(greeting_timeout_s=2, reply_timeout_s=3, quiet_s=0.6)


def turn(text: str, **kw) -> CallerTurn:
    return CallerTurn(text=text, audio=speech_for(text), pause_ms=kw.pop("pause_ms", 100), **kw)


async def started(agent: FakeAgent) -> FakeAgent:
    return await agent.start()


async def test_two_turn_call_records_greeting_and_replies():
    agent = await started(FakeAgent(reply_delay_ms=200))
    try:
        rec = await run_call(agent.url, [turn("What time do you open?"), turn("Thanks!")], FAST)
    finally:
        await agent.stop()
    assert rec.error is None
    assert agent.received[0] == "start"
    assert "playedStream" in agent.received  # checkpoints were acknowledged after playback
    turns = rec.agent_turns()
    assert [t.index for t in turns] == [-1, 0, 1]
    assert all(t.chunks for t in turns), "greeting and both replies should have audio"
    for caller in rec.caller_turns:
        assert caller.start is not None and caller.end is not None
        assert caller.end > caller.start
    # the agent waits end_of_turn_ms of silence + reply_delay_ms before it answers
    reply = rec.agent_turn(0)
    latency = reply.first_audio_at - rec.caller_turns[0].end
    assert 0.4 < latency < 1.5
    # caller turn 1 only starts after reply 0 finished playing
    assert rec.caller_turns[1].start >= reply.play_end


async def test_agent_without_greeting_or_checkpoints():
    agent = await started(FakeAgent(greeting=None, sends_checkpoints=False))
    try:
        rec = await run_call(agent.url, [turn("Hello?")], FAST)
    finally:
        await agent.stop()
    assert rec.error is None
    assert rec.agent_turn(-1).chunks == []
    assert rec.agent_turn(0).chunks
    assert rec.checkpoints == []


async def test_silent_agent_times_out_without_hanging():
    agent = await started(FakeAgent(greeting=None, reply=lambda t: "", reply_delay_ms=10_000))
    timing = Timing(greeting_timeout_s=0.5, reply_timeout_s=0.8, quiet_s=0.3)
    try:
        rec = await run_call(agent.url, [turn("Anyone there?")], timing)
    finally:
        await agent.stop()
    assert rec.agent_audio == b""
    assert rec.ended_at < 5


@pytest.mark.parametrize("path", ["/media/wrong"])
async def test_rejected_socket_is_recorded_as_error(path):
    agent = await started(FakeAgent())
    try:
        url = agent.url.replace("/media/secret", path)
        rec = await run_call(url, [turn("Hi")], FAST)
    finally:
        await agent.stop()
    assert rec.error is not None
