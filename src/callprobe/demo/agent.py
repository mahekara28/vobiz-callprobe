"""The demo agent: a Vobiz media-stream server that answers the built-in scenarios.

It speaks the same protocol as a real streaming agent such as vobiz-ai/Vobiz-Gradium-Voice-Agent:
greets on ``start``, detects the end of the caller's turn from 300 ms of silence, replies with
``playAudio`` frames and a ``checkpoint``, and answers barge-in with ``clearAudio``. It "hears"
the caller through the shared :class:`SimulatedSpeech`, looks the line up in the scenarios, and
replies from :mod:`callprobe.demo.script`, quirks included.
"""

from __future__ import annotations

import asyncio
import base64
import json
import time
from dataclasses import dataclass, field

from websockets.asyncio.server import Server, ServerConnection, serve
from websockets.exceptions import ConnectionClosed

from callprobe import audio, scenarios
from callprobe.demo import script
from callprobe.demo.speech import SimulatedSpeech

AGENT_VOICE = "demo-agent"
END_OF_TURN_MS = 300
BARGE_IN_FRAMES = 3  # 60 ms of caller speech over the agent stops it
HEARD_LIMIT = audio.SAMPLE_RATE * 15  # caller audio kept for recognition: the last 15 s


def _caller_index(items: list[scenarios.Scenario]) -> dict[str, tuple[str, str, int]]:
    """Caller line -> (scenario id, language, turn index)."""
    index = {}
    for scenario in items:
        for code, locale in scenario.locales.items():
            for i, turn in enumerate(locale.turns):
                index[turn.say] = (scenario.id, code, i)
    return index


@dataclass
class _Call:
    heard: bytearray = field(default_factory=bytearray)
    speech_frames: int = 0
    quiet_frames: int = 0
    playing_until: float = 0.0
    reply: asyncio.Task[None] | None = None
    context: tuple[str, str] | None = None  # (scenario, language) once recognised
    turn: int = 0


class DemoAgent:
    def __init__(self, speech: SimulatedSpeech, items: list[scenarios.Scenario] | None = None):
        self.speech = speech
        self.index = _caller_index(items if items is not None else scenarios.builtin())
        self.server: Server | None = None

    @property
    def url(self) -> str:
        assert self.server is not None, "agent not started"
        port = next(iter(self.server.sockets)).getsockname()[1]
        return f"ws://127.0.0.1:{port}/media/demo"

    async def start(self, host: str = "127.0.0.1", port: int = 0) -> DemoAgent:
        self.server = await serve(self._handle, host, port, max_size=None)
        return self

    async def stop(self) -> None:
        if self.server is not None:
            self.server.close()
            await self.server.wait_closed()

    async def _play(self, ws: ServerConnection, call: _Call, data: bytes, name: str) -> None:
        stall = 0
        if call.context:
            stall = script.quirks_for(*call.context).stall_ms
        frames = list(audio.frames(data))
        half = len(frames) // 2 if stall else len(frames)
        started = time.monotonic()
        for i, frame in enumerate(frames):
            if i == half and stall:
                # the first half plays out, then the line goes quiet while "generation" stalls
                await asyncio.sleep(
                    max(0.0, started + half * 0.02 - time.monotonic()) + stall / 1000
                )
            payload = base64.b64encode(frame).decode()
            await ws.send(
                json.dumps(
                    {
                        "event": "playAudio",
                        "media": {
                            "contentType": "audio/x-mulaw",
                            "sampleRate": 8000,
                            "payload": payload,
                        },
                    }
                )
            )
        await ws.send(json.dumps({"event": "checkpoint", "streamId": "demo", "name": name}))
        call.playing_until = max(call.playing_until, time.monotonic()) + audio.duration_s(data)

    async def _answer(self, ws: ServerConnection, call: _Call, said: str) -> None:
        found = self.index.get(said)
        if found is not None:
            scenario_id, language, turn = found
            call.context = (scenario_id, language)
            text = script.reply_for(scenario_id, language, turn)
        else:
            text = script.FALLBACK
        quirks = script.quirks_for(*call.context) if call.context else script.Quirks()
        # Render the reply off the event loop and count that time against the reply delay, so
        # the demo's latency is the latency it means to have, however busy the machine is.
        started = time.monotonic()
        clip = await asyncio.to_thread(self.speech.speak, text, AGENT_VOICE)
        elapsed = time.monotonic() - started
        await asyncio.sleep(max(0.0, quirks.reply_delay_ms / 1000 - elapsed))
        await self._play(ws, call, clip, f"turn-{call.turn}")

    async def _handle(self, ws: ServerConnection) -> None:
        call = _Call()
        try:
            async for raw in ws:
                msg = json.loads(raw)
                event = msg.get("event")
                if event == "start":
                    greeting = self.speech.speak(script.GREETING, AGENT_VOICE)
                    await self._play(ws, call, greeting, "turn-0")
                elif event == "media":
                    await self._on_media(ws, call, base64.b64decode(msg["media"]["payload"]))
        except ConnectionClosed:
            pass
        finally:
            if call.reply is not None:
                call.reply.cancel()

    async def _on_media(self, ws: ServerConnection, call: _Call, frame: bytes) -> None:
        call.heard += frame  # keep everything: a clip's first frame can be quiet
        if len(call.heard) > HEARD_LIMIT:
            del call.heard[: len(call.heard) - HEARD_LIMIT]
        talking = audio.level_dbfs(frame) > audio.SPEECH_DBFS
        if talking:
            call.speech_frames += 1
            call.quiet_frames = 0
            playing = time.monotonic() < call.playing_until
            ignores = call.context is not None and script.quirks_for(*call.context).ignores_barge_in
            if call.speech_frames == BARGE_IN_FRAMES and playing and not ignores:
                if call.reply is not None:
                    call.reply.cancel()
                call.playing_until = 0.0
                await ws.send(json.dumps({"event": "clearAudio", "streamId": "demo"}))
            return
        if not call.speech_frames:
            return
        call.quiet_frames += 1
        if call.quiet_frames * audio.FRAME_MS < END_OF_TURN_MS:
            return
        heard = self.speech.hear(bytes(call.heard))
        said = heard[-1][1] if heard else ""
        call.heard.clear()
        call.speech_frames = call.quiet_frames = 0
        call.turn += 1
        call.reply = asyncio.create_task(self._answer(ws, call, said))
