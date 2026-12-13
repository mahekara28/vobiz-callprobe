from callprobe import audio
from callprobe.checks.base import Status
from callprobe.checks.timing import BargeInCheck, GapsCheck
from tests.checks_helpers import SPEECH, context, recording
from tests.fakes.sound import tone

CHUNK = tone(200)


async def test_gaps_pass_when_audio_streams_ahead_of_playback():
    # five 200 ms chunks arriving every 100 ms: always ahead of the line
    rec = recording([(1.0, 2.0, False)], [(2.5 + i * 0.1, CHUNK) for i in range(5)])
    result = await GapsCheck().run(context(rec))
    assert result.status is Status.PASS
    assert result.detail == "no audible gaps"


async def test_gaps_fail_when_a_chunk_arrives_late():
    rec = recording([(1.0, 2.0, False)], [(2.5, CHUNK), (3.2, CHUNK)])  # 500 ms of dead air
    result = await GapsCheck().run(context(rec))
    assert result.status is Status.FAIL
    assert result.value == 500
    assert result.data == {"turn 1": 500}


async def test_gaps_skip_without_audio():
    rec = recording([(1.0, 2.0, False)], [])
    assert (await GapsCheck().run(context(rec))).status is Status.SKIP


async def test_barge_in_pass_with_quick_clear():
    long_reply = tone(3000)
    rec = recording(
        [(1.0, 2.0, False), (3.0, 3.8, True)], [(2.5, long_reply), (4.2, SPEECH)], clears=[3.15]
    )
    result = await BargeInCheck().run(context(rec))
    assert result.status is Status.PASS
    assert result.value == 150
    assert "sent clearAudio" in result.detail


async def test_barge_in_fail_when_agent_talks_over_caller():
    rec = recording([(1.0, 2.0, False), (3.0, 3.8, True)], [(2.5, tone(3000))])
    result = await BargeInCheck().run(context(rec))
    assert result.status is Status.FAIL
    assert result.value == 2500
    assert "never sent clearAudio" in result.detail


async def test_barge_in_skips_without_interruption_or_overlap():
    rec = recording([(1.0, 2.0, False)], [(2.5, SPEECH)])
    assert (await BargeInCheck().run(context(rec))).status is Status.SKIP
    # caller "cut in" after the short reply had already finished
    rec = recording([(1.0, 2.0, False), (4.0, 4.5, True)], [(2.5, audio.silence(100))])
    result = await BargeInCheck().run(context(rec))
    assert result.status is Status.SKIP
    assert "already" in result.detail or "finished" in result.detail
