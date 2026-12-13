"""A fake Vobiz voice agent: the server side of the media stream, on localhost.

It behaves like vobiz-ai/Vobiz-Gradium-Voice-Agent at the protocol level: greets on ``start``,
detects the end of the caller's turn from silence, replies with ``playAudio`` frames and a
``checkpoint``, and on barge-in sends ``clearAudio``. Knobs make it misbehave on purpose.
"""

from __future__ import annotations

import asyncio
import base64
import json
import time
from collections.abc import Callable
from dataclasses import dataclass, field

from websockets.asyncio.server import Server, ServerConnection, serve

from callprobe import audio
from tests.fakes.gradium import FakeGradium
from tests.fakes.sound import speech_for


@dataclass
class FakeAgent:
    greeting: str | None = "Hello, how can I help you today?"
    reply: Callable[[int], str] = lambda turn: f"This is my answer to question {turn + 1}."
    reply_delay_ms: int = 200
    end_of_turn_ms: int = 300
    honors_barge_in: bool = True
    sends_checkpoints: bool = True
    leading_silence_ms: int = 0
    secret: str = "secret"
    gradium: FakeGradium | None = None  # register speech so fake STT can transcribe it
    received: list[str] = field(default_factory=list)
    server: Server | None = None

    @property
    def url(self) -> str:
        assert self.server is not None
        port = next(iter(self.server.sockets)).getsockname()[1]
        return f"ws://127.0.0.1:{port}/media/{self.secret}"

    def _speech(self, text: str) -> bytes:
        data = audio.silence(self.leading_silence_ms) + speech_for(text)
        if self.gradium is not None:
            self.gradium.remember(data, text)
        return data

    async def _handler(self, ws: ServerConnection) -> None:
        assert ws.request is not None
        if ws.request.path != f"/media/{self.secret}":
            await ws.close(code=1008)
            return
        state = {"playing_until": 0.0, "turn": 0, "speech": 0, "quiet": 0, "reply": None}
        lock = asyncio.Lock()

        async def say(text: str, name: str) -> None:
            data = self._speech(text)
            async with lock:
                for frame in audio.frames(data):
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
                if self.sends_checkpoints:
                    await ws.send(json.dumps({"event": "checkpoint", "name": name}))
            state["playing_until"] = time.monotonic() + audio.duration_s(data)

        async def answer(turn: int) -> None:
            await asyncio.sleep(self.reply_delay_ms / 1000)
            await say(self.reply(turn), f"turn-{turn + 1}")

        async for raw in ws:
            msg = json.loads(raw)
            event = msg.get("event")
            self.received.append(event)
            if event == "start" and self.greeting:
                await say(self.greeting, "turn-0")
            elif event == "media":
                frame = base64.b64decode(msg["media"]["payload"])
                talking = audio.level_dbfs(frame) > audio.SPEECH_DBFS
                if talking:
                    state["speech"] += 1
                    state["quiet"] = 0
                    if (
                        self.honors_barge_in
                        and state["speech"] == 3
                        and time.monotonic() < state["playing_until"]
                    ):
                        reply = state["reply"]
                        if isinstance(reply, asyncio.Task):
                            reply.cancel()
                        state["playing_until"] = 0.0
                        await ws.send(json.dumps({"event": "clearAudio", "streamId": "s"}))
                elif state["speech"]:
                    state["quiet"] += 1
                    if state["quiet"] * audio.FRAME_MS >= self.end_of_turn_ms:
                        state["speech"] = state["quiet"] = 0
                        state["reply"] = asyncio.create_task(answer(state["turn"]))
                        state["turn"] += 1

    async def start(self) -> FakeAgent:
        self.server = await serve(self._handler, "127.0.0.1", 0, max_size=None)
        return self

    async def stop(self) -> None:
        if self.server is not None:
            self.server.close()
            await self.server.wait_closed()
