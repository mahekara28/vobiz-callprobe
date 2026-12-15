import asyncio

import pytest

from callprobe.gradium import GradiumError
from callprobe.gradium.client import GradiumConfig
from callprobe.gradium.stt import CHUNK_BYTES, Heard, HeardEnd, Listener, Pause


def step(*probs: float) -> dict:
    horizons = (0.5, 1.0, 2.0, 3.0)
    return {
        "type": "step",
        "vad": [
            {"horizon_s": h, "inactivity_prob": p}
            for h, p in zip(horizons[: len(probs)], probs, strict=True)
        ],
    }


async def test_listener_streams_words_and_pauses(fake_gradium):
    def live(chunk: int) -> list[dict]:
        if chunk == 1:
            return [step(0.01, 0.02, 0.03, 0.04), {"type": "text", "text": "hello", "start_s": 0.1}]
        if chunk == 2:
            return [{"type": "end_text", "stop_s": 0.4}, step(0.97, 0.5, 0.2, 0.1)]
        return []

    fake_gradium.live = live
    async with Listener(fake_gradium.config, "hi") as listener:
        await listener.send(b"\xff" * (CHUNK_BYTES * 2 + 100))  # the extra 100 bytes wait
        events = []

        async def collect():
            async for event in listener.events():
                events.append(event)
                if len(events) == 4:
                    return

        await asyncio.wait_for(collect(), 2)

    assert events == [Pause(0.01), Heard("hello", 0.1), HeardEnd(0.4), Pause(0.97)]


async def test_listener_sends_the_language_and_mulaw_setup(fake_gradium):
    fake_gradium.live = lambda chunk: []
    async with Listener(fake_gradium.config, "ja") as listener:
        await listener.send(b"\xff" * CHUNK_BYTES)
    await asyncio.sleep(0.05)
    (request,) = fake_gradium.stt_requests
    assert request["type"] == "setup"
    assert request["input_format"] == "ulaw_8000"
    assert request["json_config"] == {"language": "ja"}


async def test_listener_ignores_steps_without_vad(fake_gradium):
    fake_gradium.live = lambda chunk: [{"type": "step", "vad": []}, step(0.5)]
    async with Listener(fake_gradium.config, "en") as listener:
        await listener.send(b"\xff" * CHUNK_BYTES)
        first = await asyncio.wait_for(anext(aiter(listener.events())), 2)
    assert first == Pause(0.5)


async def test_listener_reports_a_bad_key(fake_gradium):
    config = GradiumConfig("wrong", fake_gradium.config.host, secure=False, timeout_s=2)
    with pytest.raises(GradiumError, match="HTTP 401"):
        async with Listener(config, "en"):
            pass
