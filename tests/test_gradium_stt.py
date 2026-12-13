import pytest

from callprobe.gradium import GradiumError, synthesize
from callprobe.gradium.stt import Transcript, transcribe


async def test_transcribe_sends_ulaw_and_auto_language(fake_gradium):
    spoken = await synthesize("Your order is four eight two", "v", fake_gradium.config)
    transcript = await transcribe(spoken, fake_gradium.config)
    assert transcript.text == "Your order is four eight two"
    assert transcript.words[1].start_s == pytest.approx(0.3)
    assert transcript.words[1].stop_s == pytest.approx(0.55)
    (request,) = fake_gradium.stt_requests
    assert request["input_format"] == "ulaw_8000"
    assert request["json_config"] == {"language": "any"}
    assert request["bytes"] == len(spoken)


async def test_transcribe_language_and_keywords(fake_gradium):
    fake_gradium.transcribe = lambda audio, language: f"lang {language}"
    transcript = await transcribe(
        b"\x10" * 1000, fake_gradium.config, language="hi", keywords=["48213"]
    )
    assert transcript.text == "lang hi"
    config = fake_gradium.stt_requests[0]["json_config"]
    assert config == {"language": "hi", "keywords": {"words": ["48213"], "boost": 3}}


async def test_transcribe_empty_audio_skips_gradium(fake_gradium):
    assert await transcribe(b"", fake_gradium.config) == Transcript()
    assert fake_gradium.stt_requests == []


async def test_transcribe_silence_is_empty(fake_gradium):
    transcript = await transcribe(b"\xff" * 1600, fake_gradium.config)
    assert transcript.empty


async def test_transcribe_surfaces_errors(fake_gradium):
    def boom(audio: bytes, language: str) -> str:
        raise RuntimeError("server bug")

    fake_gradium.transcribe = boom
    with pytest.raises(GradiumError):
        await transcribe(b"\x10" * 640, fake_gradium.config)
