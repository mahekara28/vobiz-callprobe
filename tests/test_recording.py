import pytest

from callprobe import audio
from callprobe.recording import CallerTurnRecord, CallRecording, Playback
from tests.fakes.sound import tone


def build(chunks, caller_turns, clears=()):
    playback = Playback()
    rec = CallRecording(stream_url="ws://x", caller_turns=caller_turns)
    for at, data in chunks:
        while clears and clears[0] <= at:
            playback.clear(clears[0])
            rec.clears.append(clears[0])
            clears = clears[1:]
        rec.chunks.append(playback.queue(at, data))
    rec.clears.extend(clears)
    return rec


def test_playback_queues_back_to_back():
    p = Playback()
    a = p.queue(0.0, audio.silence(1000))
    b = p.queue(0.1, audio.silence(500))  # arrives while a is still playing
    c = p.queue(5.0, audio.silence(100))  # arrives after the line went quiet
    assert (a.play_start, a.play_end) == (0.0, 1.0)
    assert (b.play_start, b.play_end) == (1.0, 1.5)
    assert c.play_start == 5.0
    assert p.playing(5.05) and not p.playing(5.2)


def test_clear_cuts_playback():
    p = Playback()
    p.queue(0.0, audio.silence(2000))
    p.clear(0.5)
    assert not p.playing(0.6)
    assert p.generation == 1


def test_turn_segmentation_greeting_and_replies():
    turns = [
        CallerTurnRecord(0, "first", start=2.0, end=3.0),
        CallerTurnRecord(1, "second", start=6.0, end=7.0),
    ]
    rec = build([(0.1, tone(500)), (3.8, tone(400)), (4.0, tone(400)), (7.5, tone(300))], turns)
    agent = rec.agent_turns()
    assert [t.index for t in agent] == [-1, 0, 1]
    assert [len(t.chunks) for t in agent] == [1, 2, 1]
    assert agent[1].first_audio_at == 3.8
    assert agent[1].after == 3.0
    assert rec.agent_turn(1).first_audio_at == 7.5
    assert rec.agent_turn(5) is None


def test_interrupting_turn_owns_audio_from_its_start():
    turns = [
        CallerTurnRecord(0, "ask", start=1.0, end=2.0),
        CallerTurnRecord(1, "cut in", start=4.0, end=5.0, interrupts=True),
    ]
    rec = build([(2.5, tone(3000)), (4.3, tone(200))], turns)
    assert len(rec.agent_turn(0).chunks) == 1
    assert len(rec.agent_turn(1).chunks) == 1


def test_first_speech_skips_leading_silence():
    turns = [CallerTurnRecord(0, "q", start=0.0, end=1.0)]
    rec = build([(1.2, audio.silence(300) + tone(200))], turns)
    assert rec.agent_turn(0).first_speech_at == pytest.approx(1.5)


def test_audible_until_respects_clear():
    rec = build([(0.0, tone(3000))], [], clears=(1.2,))
    assert rec.audible_until(1.0) == pytest.approx(1.2)
    rec_no_clear = build([(0.0, tone(3000))], [])
    assert rec_no_clear.audible_until(1.0) == pytest.approx(3.0)
