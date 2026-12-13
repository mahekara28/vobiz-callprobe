import math

import pytest

from callprobe import audio


def tone(ms: int, amplitude: int = 8000, hz: int = 440) -> bytes:
    n = audio.SAMPLE_RATE * ms // 1000
    samples = [
        int(amplitude * math.sin(2 * math.pi * hz * i / audio.SAMPLE_RATE)) for i in range(n)
    ]
    return audio.pcm16_to_ulaw(samples)


def test_ulaw_roundtrip_is_close():
    samples = [0, 1000, -1000, 12000, -12000, 32000, -32000]
    decoded = audio.ulaw_to_pcm16(audio.pcm16_to_ulaw(samples))
    for original, back in zip(samples, decoded, strict=True):
        assert abs(original - back) <= max(16, abs(original) // 16)


def test_every_code_decodes_and_reencodes_to_itself():
    for code in range(256):
        sample = audio.ULAW_TO_PCM[code]
        # 0x7F and 0xFF both mean zero; everything else must round-trip exactly.
        if sample == 0:
            continue
        assert audio.pcm16_to_ulaw([sample])[0] == code


def test_silence_decodes_to_zero():
    assert set(audio.ulaw_to_pcm16(audio.silence(20))) == {0}
    assert len(audio.silence(20)) == audio.FRAME_BYTES


def test_frames_pad_last_frame_with_silence():
    data = b"\x10" * (audio.FRAME_BYTES + 10)
    chunks = list(audio.frames(data))
    assert [len(c) for c in chunks] == [audio.FRAME_BYTES, audio.FRAME_BYTES]
    assert chunks[1][10:] == bytes([audio.ULAW_SILENCE]) * (audio.FRAME_BYTES - 10)


def test_duration():
    assert audio.duration_s(audio.silence(1500)) == pytest.approx(1.5)


def test_wav_roundtrip(tmp_path):
    data = tone(300)
    path = tmp_path / "nested" / "a.wav"
    audio.write_wav(path, data)
    assert audio.read_wav(path) == data


def test_read_wav_rejects_other_formats(tmp_path):
    bad = tmp_path / "x.wav"
    bad.write_bytes(b"not a wav at all")
    with pytest.raises(ValueError, match="not a WAV"):
        audio.read_wav(bad)
