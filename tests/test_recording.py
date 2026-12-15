"""Call recordings: the mu-law decoder, both sides on one clock, and the folder they live in."""

import wave
from array import array

import pytest

from callprobe.recording import ULAW_TO_LINEAR, Recorder, RecordingStore

SILENCE, LOUD = 0xFF, 0x80  # mu-law codes for 0 and for the loudest positive sample


def samples(recorder: Recorder) -> list[int]:
    return list(array("h", recorder.pcm()))


def test_mu_law_decodes_to_the_g711_table():
    assert ULAW_TO_LINEAR[0xFF] == 0 and ULAW_TO_LINEAR[0x7F] == 0
    assert ULAW_TO_LINEAR[0x80] == 32124 and ULAW_TO_LINEAR[0x00] == -32124
    assert ULAW_TO_LINEAR[0xFE] == 8 and ULAW_TO_LINEAR[0x7E] == -8
    assert len(set(ULAW_TO_LINEAR)) == 255  # two codes for zero, every other value distinct


def test_agent_audio_queues_behind_itself_and_starts_no_earlier_than_now():
    r = Recorder()
    r.hear(bytes([SILENCE]) * 100)
    r.speak(bytes([LOUD]) * 10)  # sent at caller sample 100: plays from 100
    r.speak(bytes([LOUD]) * 10)  # sent at once: queued behind the first, plays from 110
    assert [start for start, _ in r.agent] == [100, 110]
    r.hear(bytes([SILENCE]) * 200)  # 200 more samples of call pass
    r.speak(bytes([LOUD]) * 10)  # the queue drained long ago: plays from now, 300
    assert r.agent[-1][0] == 300
    out = samples(r)
    assert len(out) == 310
    assert out[99] == 0 and out[100] == 32124 and out[119] == 32124 and out[120] == 0


def test_clear_drops_what_vobiz_had_not_played_yet():
    r = Recorder()
    r.hear(bytes([SILENCE]) * 50)
    r.speak(bytes([LOUD]) * 100)  # would play 50..150
    r.hear(bytes([SILENCE]) * 30)  # the caller talks over it at 80
    r.clear()
    assert r.agent == [(50, bytes([LOUD]) * 30)]
    assert r.playhead == 80 and r.samples == 80
    r.speak(bytes([LOUD]) * 10)
    assert r.agent[-1][0] == 80  # the next reply starts where the cut happened


def test_both_voices_mix_and_clip():
    r = Recorder()
    r.hear(bytes([LOUD]) * 4)
    r.speak(bytes([LOUD]) * 4)  # starts after the caller's 4 samples
    r2 = Recorder()
    r2.speak(bytes([LOUD]) * 4)
    r2.hear(bytes([LOUD]) * 4)  # same instant as the agent: mixed, and clipped to 16 bits
    assert samples(r2) == [32767] * 4
    assert samples(r) == [32124] * 8


def test_wav_is_16_bit_mono_8_khz(tmp_path):
    r = Recorder()
    r.hear(bytes([SILENCE]) * 8000)
    path = tmp_path / "call.wav"
    r.write_wav(path)
    with wave.open(str(path)) as w:
        assert (w.getnchannels(), w.getsampwidth(), w.getframerate(), w.getnframes()) == (
            1,
            2,
            8000,
            8000,
        )


def test_store_saves_lists_newest_first_and_deletes(tmp_path):
    store = RecordingStore(tmp_path / "recordings")
    assert store.list() == []
    r = Recorder()
    r.hear(bytes([SILENCE]) * 16000)
    for rec_id in ("20261215-150937-d0eda68a", "20261215-155411-0a1b2c3d"):
        store.save(rec_id, r, {"language": "hi", "transcript": [{"who": "agent", "text": "नमस्ते"}]})
    listed = store.list()
    assert [x["id"] for x in listed] == ["20261215-155411-0a1b2c3d", "20261215-150937-d0eda68a"]
    assert listed[0]["duration_s"] == 2.0 and "transcript" not in listed[0]
    assert store.get("20261215-150937-d0eda68a")["transcript"][0]["text"] == "नमस्ते"
    assert store.audio("20261215-150937-d0eda68a").suffix == ".wav"
    store.delete("20261215-150937-d0eda68a")
    assert [x["id"] for x in store.list()] == ["20261215-155411-0a1b2c3d"]
    with pytest.raises(KeyError):
        store.delete("20261215-150937-d0eda68a")


@pytest.mark.parametrize(
    "bad", ["../../.env", "x", "20261215-150937-D0EDA68A", "20261215-150937-d0eda68a.wav"]
)
def test_store_refuses_ids_that_are_not_recordings(tmp_path, bad):
    store = RecordingStore(tmp_path)
    for call in (store.get, store.audio, store.delete):
        with pytest.raises(KeyError):
            call(bad)


def test_recording_can_be_turned_off_or_moved():
    assert RecordingStore.from_env({}).folder.name == "recordings"
    assert (
        str(RecordingStore.from_env({"CALLPROBE_RECORDINGS": "/tmp/calls"}).folder) == "/tmp/calls"
    )
    for off in ("0", "false", "OFF", "no"):
        assert RecordingStore.from_env({"CALLPROBE_RECORD": off}) is None
