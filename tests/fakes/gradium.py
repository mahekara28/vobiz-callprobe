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
from tests.fakes.sound import speech_for

API_KEY = "test-key"
CHUNK = 640  # 80 ms of mu-law 8 kHz, like Gradium's telephony chunks


@dataclass
class FakeGradium:
    """Records every request; TTS returns deterministic audio, STT returns what you tell it."""

    tts_requests: list[dict[str, Any]] = field(default_factory=list)
    stt_requests: list[dict[str, Any]] = field(default_factory=list)
    spoken: dict[str, str] = field(default_factory=dict)  # sha of audio -> text it encodes
    transcribe: Callable[[bytes, str], str] | None = None
    fail_voices: set[str] = field(default_factory=set)
    # live STT: called after each 80 ms audio chunk with the chunk count; returns replies to send
    live: Callable[[int], list[dict[str, Any]]] | None = None
    server: Server | None = None

    @property
    def config(self) -> GradiumConfig:
        assert self.server is not None
        port = next(iter(self.server.sockets)).getsockname()[1]
        return GradiumConfig(api_key=API_KEY, host=f"127.0.0.1:{port}", secure=False, timeout_s=5)

    def remember(self, audio: bytes, text: str) -> None:
        self.spoken[hashlib.sha256(audio).hexdigest()] = text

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
        pcm = speech_for(text)
        self.remember(pcm, text)
        for i in range(0, len(pcm), CHUNK):
            chunk = base64.b64encode(pcm[i : i + CHUNK]).decode()
            await ws.send(json.dumps({"type": "audio", "audio": chunk}))
        await ws.send(json.dumps({"type": "end_of_stream"}))

    async def _stt(self, ws: ServerConnection, setup: dict[str, Any]) -> None:
        await ws.send(json.dumps({"type": "ready", "request_id": "r2", "sample_rate": 24000}))
        received = bytearray()
        chunks = 0
        async for raw in ws:
            msg = json.loads(raw)
            if msg["type"] == "audio":
                received += base64.b64decode(msg["audio"])
                chunks += 1
                if self.live is not None:
                    for reply in self.live(chunks):
                        await ws.send(json.dumps(reply))
            elif msg["type"] == "end_of_stream":
                break
        self.stt_requests.append({**setup, "bytes": len(received)})
        language = setup.get("json_config", {}).get("language", "any")
        if self.transcribe is not None:
            text = self.transcribe(bytes(received), language)
        else:
            text = self.spoken.get(hashlib.sha256(bytes(received)).hexdigest(), "")
        for i, word in enumerate(text.split()):
            await ws.send(json.dumps({"type": "text", "text": word, "start_s": i * 0.3}))
            await ws.send(json.dumps({"type": "end_text", "stop_s": i * 0.3 + 0.25}))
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
