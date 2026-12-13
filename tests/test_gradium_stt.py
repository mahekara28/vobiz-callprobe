import pytest

from callprobe.gradium import GradiumError, synthesize
from callprobe.gradium.stt import Transcript, Word, transcribe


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


def test_text_joins_japanese_characters_without_spaces():
    # Gradium returns Japanese one character per word (seen against the live API).
    chars = "もしもし、注文番号は四八二一三です。"
    transcript = Transcript(tuple(Word(ch, i * 0.1) for i, ch in enumerate(chars)))
    assert transcript.text == chars


def test_text_removes_spaces_gradium_puts_inside_japanese_words():
    # The exact tokens the live API returned for a Japanese read-back.
    tokens = ["か", "し こ ま", "り ま", "し た 。", "ご", "注", "文", "四", "八", "で す 。"]
    transcript = Transcript(tuple(Word(t, 0.0) for t in tokens))
    assert transcript.text == "かしこまりました。ご注文四八です。"


def test_text_keeps_spaces_between_spaced_words_and_mixed_scripts():
    words = ("Order", "48213", "です", "OK")
    transcript = Transcript(tuple(Word(w, 0.0) for w in words))
    assert transcript.text == "Order 48213 です OK"
