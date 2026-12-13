from callprobe import audio
from callprobe.demo import SimulatedSpeech
from callprobe.demo.speech import murmur


def test_murmur_is_deterministic_audible_and_scales_with_text():
    short = murmur("Hi there", "v1")
    long = murmur("Hi there, " * 10, "v1")
    assert short == murmur("Hi there", "v1")
    assert short != murmur("Hi there", "v2")
    assert audio.duration_s(long) > audio.duration_s(short)
    assert audio.first_speech_s(short) is not None


def test_cjk_text_gets_more_time_per_character():
    assert audio.duration_s(murmur("日曜日の営業時間", "v")) > audio.duration_s(
        murmur("Sundays!", "v")
    )


def test_different_texts_never_share_a_waveform_prefix():
    # Regression: clips used to be shaped only by a few hash-derived parameters, so a short
    # clip could be identical to the start of a longer one and be "heard" inside it.
    texts = [f"Reply number {i} for the demo agent." for i in range(200)]
    heads = {murmur(t, "demo-agent")[: audio.SAMPLE_RATE // 2] for t in texts}
    assert len(heads) == len(texts)


async def test_transcribe_finds_clips_inside_a_recording():
    speech = SimulatedSpeech()
    a = await speech.synthesize("Hello there friend", "v")
    b = await speech.synthesize("Order four eight two", "v")
    recording = audio.silence(300) + a + audio.silence(200) + b
    transcript = await speech.transcribe(recording)
    assert transcript.text == "Hello there friend Order four eight two"
    assert transcript.words[0].start_s == 0.3


async def test_transcribe_matches_a_clip_cut_short():
    speech = SimulatedSpeech()
    long = await speech.synthesize("A long answer that gets interrupted " * 3, "v")
    transcript = await speech.transcribe(long[: audio.SAMPLE_RATE * 2])
    assert transcript.text.startswith("A long answer")


async def test_unknown_audio_and_voices():
    speech = SimulatedSpeech()
    assert (await speech.transcribe(audio.silence(500))).empty
    assert await speech.voices_for(["hi", "ar"], {"ar": "mine"}) == {"hi": "demo-hi", "ar": "mine"}
