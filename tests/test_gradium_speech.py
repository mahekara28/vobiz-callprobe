import asyncio

from callprobe.gradium.tts import SpeechPool, SpeechStream
from tests.fakes.gradium import speech_for

VOICE = "voice-1"


async def speak(stream: SpeechStream, *pieces: str) -> bytes:
    for piece in pieces:
        await stream.feed(piece)
    await stream.finish()
    audio = b"".join([chunk async for chunk in stream.audio()])
    await stream.close()
    return audio


async def test_text_is_sent_in_whole_words(fake_gradium):
    stream = await SpeechStream(fake_gradium.config, VOICE).open()
    audio = await speak(stream, "Your tab", "le for t", "wo is boo", "ked.")
    (request,) = fake_gradium.tts_requests
    assert request["text"] == "Your table for two is booked."
    assert request["output_format"] == "ulaw_8000"
    assert request["voice_id"] == VOICE
    assert audio == speech_for("Your table for two is booked.")


async def test_pool_hands_over_a_ready_socket_and_opens_the_next(fake_gradium):
    pool = SpeechPool(fake_gradium.config, VOICE)
    pool.prime()
    first = await pool.take()
    assert first.is_open
    second = await pool.take()
    assert second is not first
    await speak(first, "One.")
    await speak(second, "Two.")
    await pool.close()
    assert [r["text"] for r in fake_gradium.tts_requests] == ["One.", "Two."]


async def test_pool_replaces_a_stale_spare(fake_gradium):
    pool = SpeechPool(fake_gradium.config, VOICE, max_idle_s=0.0)
    pool.prime()
    await asyncio.sleep(0.05)
    stale = pool._spare
    stream = await pool.take()
    assert stale is not None
    assert stream is not stale.result()
    assert not stale.result().is_open
    await stream.close()
    await pool.close()


async def test_pool_recovers_when_the_spare_failed(fake_gradium):
    fake_gradium.fail_voices.add(VOICE)
    pool = SpeechPool(fake_gradium.config, VOICE)
    pool.prime()
    await asyncio.sleep(0.05)
    fake_gradium.fail_voices.clear()
    stream = await pool.take()
    assert stream.is_open
    await stream.close()
    await pool.close()
