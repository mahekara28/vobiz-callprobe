"""A fake Gradium speech server that speaks the real WebSocket protocol on localhost."""

from __future__ import annotations

import base64
import hashlib
import json
from collections.abc import Callable
from dataclasses import dataclass, field
from http import HTTPStatus
from typing import Any

from websockets.asyncio.server import Server, ServerConnection, serve
from websockets.http11 import Request, Response

from callprobe.gradium import GradiumConfig

API_KEY = "test-key"
CHUNK = 640  # 80 ms of mu-law 8 kHz, like Gradium's telephony chunks


def speech_for(text: str) -> bytes:
    """Deterministic stand-in audio for ``text``: longer text, more audio."""
    seed = hashlib.sha256(text.encode()).digest()
    return (seed * (len(text) * 4 // len(seed) + 1))[: max(320, len(text) * 40)]


@dataclass
class FakeGradium:
    """Records every request. TTS returns ``speech_for(text)``; live STT replies come from
    ``live``, called after each 80 ms audio chunk with the number of chunks received."""

    tts_requests: list[dict[str, Any]] = field(default_factory=list)
    stt_requests: list[dict[str, Any]] = field(default_factory=list)
    fail_voices: set[str] = field(default_factory=set)
    live: Callable[[int], list[dict[str, Any]]] | None = None
    server: Server | None = None

    @property
    def config(self) -> GradiumConfig:
        assert self.server is not None
        port = next(iter(self.server.sockets)).getsockname()[1]
        return GradiumConfig(api_key=API_KEY, host=f"127.0.0.1:{port}", secure=False, timeout_s=5)

    def _check_key(self, connection: ServerConnection, request: Request) -> Response | None:
        if request.headers.get("x-api-key") != API_KEY:
            return connection.respond(HTTPStatus.UNAUTHORIZED, "bad key\n")
        return None

    async def _handler(self, ws: ServerConnection) -> None:
        assert ws.request is not None
        setup = json.loads(await ws.recv())
        if setup.get("type") != "setup":
            await ws.send(json.dumps({"type": "error", "message": "setup first", "code": 1002}))
            return
        if ws.request.path == "/api/speech/tts":
            await self._tts(ws, setup)
        elif ws.request.path == "/api/speech/asr":
            await self._stt(ws, setup)

    async def _tts(self, ws: ServerConnection, setup: dict[str, Any]) -> None:
        if setup.get("voice_id") in self.fail_voices:
            await ws.send(json.dumps({"type": "error", "message": "unknown voice", "code": 1008}))
            return
        await ws.send(json.dumps({"type": "ready", "request_id": "r1", "sample_rate": 8000}))
        texts: list[str] = []
        async for raw in ws:
            msg = json.loads(raw)
            if msg["type"] == "text":
                texts.append(msg["text"])
            elif msg["type"] == "end_of_stream":
                break
        text = " ".join(texts)
        self.tts_requests.append({**setup, "text": text})
        audio = speech_for(text)
        for i in range(0, len(audio), CHUNK):
            chunk = base64.b64encode(audio[i : i + CHUNK]).decode()
            await ws.send(json.dumps({"type": "audio", "audio": chunk}))
        await ws.send(json.dumps({"type": "end_of_stream"}))

    async def _stt(self, ws: ServerConnection, setup: dict[str, Any]) -> None:
        self.stt_requests.append(setup)
        await ws.send(json.dumps({"type": "ready", "request_id": "r2", "sample_rate": 24000}))
        chunks = 0
        async for raw in ws:
            msg = json.loads(raw)
            if msg["type"] == "end_of_stream":
                break
            if msg["type"] == "audio":
                chunks += 1
                for reply in self.live(chunks) if self.live else []:
                    await ws.send(json.dumps(reply))
        await ws.send(json.dumps({"type": "end_of_stream"}))

    async def start(self) -> FakeGradium:
        self.server = await serve(
            self._handler, "127.0.0.1", 0, process_request=self._check_key, max_size=None
        )
        return self

    async def stop(self) -> None:
        if self.server is not None:
            self.server.close()
            await self.server.wait_closed()
