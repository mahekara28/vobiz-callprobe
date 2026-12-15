"""callprobe's server: the page, the "call me" API, and the three URLs Vobiz calls back.

Routes for the page (local only)
    GET   /                         the page (plain HTML, CSS and JS; no build step)
    GET   /api/setup                languages, agents, and what is still missing to make calls
    POST  /api/calls                ring a phone: {to, language, agent, instructions}
    GET   /api/calls/{id}/events    the call as it happens (server-sent events)
    GET   /api/recordings           recent calls recorded on this computer, newest first
    GET   /api/recordings/{id}      one recording's details and transcript
    GET   /api/recordings/{id}/audio  its WAV file
    DELETE /api/recordings/{id}     delete it

Routes for Vobiz (public, through the tunnel)
    POST  /vobiz/answer/{id}        the phone was picked up: reply with a <Stream> document
    WS    /vobiz/media/{id}         the call's audio, both ways
    POST  /vobiz/hangup/{id}        the call ended, with Vobiz's hangup cause

The tunnel makes this server reachable from the internet, and the page can place billed calls.
So any request that arrived through a proxy (it carries ``cf-ray`` or ``x-forwarded-for``) may
reach only ``/vobiz/*``. The call id in those URLs is a random 128-bit token. Recordings are
served only to this computer, like the rest of the page's API.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass, field
from datetime import datetime
from importlib import resources
from typing import Any, Protocol
from urllib.parse import parse_qsl

from fastapi import FastAPI, HTTPException, Request, WebSocket
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from callprobe import __version__, brain, languages
from callprobe.agents import AGENTS, CUSTOM, AgentError, instructions_for, system_prompt
from callprobe.call import LiveCall
from callprobe.gradium import voices
from callprobe.gradium.client import GradiumError
from callprobe.gradium.stt import Listener
from callprobe.gradium.tts import SpeechPool
from callprobe.recording import Recorder, RecordingStore
from callprobe.settings import Settings
from callprobe.tunnel import TunnelError, TunnelKeeper, TunnelRateLimited, is_public
from callprobe.vobiz import VobizConfig, VobizError, normalize_number, place_call, stream_document

PROXY_HEADERS = ("cf-ray", "cf-connecting-ip", "x-forwarded-for", "forwarded")
KEEPALIVE_S = 15.0
TUNNEL_CHECK_S = 45.0  # how often an idle server checks that its tunnel still has a name

Dial = Callable[[VobizConfig, str, str, str], Awaitable[str]]


class Runnable(Protocol):
    async def run(self) -> None: ...


@dataclass
class Room:
    """One call: what was asked for, and everything that has happened on it so far."""

    id: str
    language: languages.Language
    voice_id: str
    system: str
    agent: str = ""
    to_tail: str = ""  # last four digits only: recordings never store the full number
    started: datetime = field(default_factory=datetime.now)
    recorder: Recorder = field(default_factory=Recorder)
    events: list[dict[str, Any]] = field(default_factory=list)
    listeners: set[asyncio.Queue[dict[str, Any]]] = field(default_factory=set)
    streamed: bool = False
    ended: bool = False

    @property
    def recording_id(self) -> str:
        return f"{self.started:%Y%m%d-%H%M%S}-{self.id[:8]}"

    def summary(self) -> dict[str, Any]:
        """What a recording keeps besides the audio: the call's setup and its transcript."""
        transcript: list[dict[str, Any]] = []
        for e in self.events:
            if e["type"] == "caller":
                transcript.append({"who": "caller", "text": e["text"]})
            elif e["type"] == "agent" and e.get("text"):
                timing = {k: e.get(k) for k in ("hear_ms", "think_ms", "speak_ms", "total_ms")}
                transcript.append(
                    {"who": "agent", "text": e["text"], "greeting": e["greeting"], **timing}
                )
        replies = [
            t["total_ms"]
            for t in transcript
            if t["who"] == "agent" and not t["greeting"] and t["total_ms"] is not None
        ]
        return {
            "started": self.started.isoformat(timespec="seconds"),
            "language": self.language.code,
            "language_name": self.language.native,
            "agent": self.agent,
            "to": f"…{self.to_tail}" if self.to_tail else "",
            "avg_ms": round(sum(replies) / len(replies)) if replies else None,
            "transcript": transcript,
        }

    def publish(self, event: dict[str, Any]) -> None:
        if self.ended:
            return
        self.events.append(event)
        for q in self.listeners:
            q.put_nowait(event)

    def end(self, cause: str, duration_s: int | None = None) -> None:
        self.publish({"type": "ended", "cause": cause, "duration_s": duration_s})
        self.ended = True


class CallRequest(BaseModel):
    to: str
    language: str
    agent: str
    instructions: str = ""


CallFactory = Callable[[Room, WebSocket, Settings], Runnable]


def live_call(room: Room, websocket: WebSocket, settings: Settings) -> Runnable:
    assert settings.gradium is not None
    return LiveCall(
        websocket,
        ears=Listener(settings.gradium, room.language.code),
        voice=SpeechPool(settings.gradium, room.voice_id),
        brain=brain.make(settings.brain, room.system),
        emit=room.publish,
        recorder=room.recorder,
    )


def _sse(event: dict[str, Any]) -> str:
    return f"data: {json.dumps(event, ensure_ascii=False)}\n\n"


def create_app(
    settings: Settings,
    *,
    dial: Dial = place_call,
    make_call: CallFactory = live_call,
    voice_for: Callable[[str], Awaitable[voices.Voice]] | None = None,
    public_check: Callable[[str], Awaitable[bool]] = is_public,
    recordings: RecordingStore | None = None,
    tunnel: TunnelKeeper | None = None,
) -> FastAPI:
    rooms: dict[str, Room] = {}
    public = {"base": tunnel.url if tunnel is not None else settings.public_url}

    def busy() -> bool:
        return any(not room.ended for room in rooms.values())

    @contextlib.asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        # Quick tunnels can lose their name at any time: check while idle and reopen, so the
        # next "Call me" does not have to wait for a new tunnel.
        async def watch() -> None:
            assert tunnel is not None
            while True:
                await asyncio.sleep(TUNNEL_CHECK_S)
                if not busy():
                    with contextlib.suppress(TunnelError):
                        public["base"] = await tunnel.ensure()

        task = asyncio.create_task(watch()) if tunnel is not None else None
        try:
            yield
        finally:
            if task is not None:
                task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await task

    app = FastAPI(
        title="vobiz-callprobe",
        version=__version__,
        docs_url=None,
        redoc_url=None,
        lifespan=lifespan,
    )
    voice_cache: dict[str, voices.Voice] = {}

    async def resolve_voice(code: str) -> voices.Voice:
        if voice_for is not None:
            return await voice_for(code)
        if code not in voice_cache:
            assert settings.gradium is not None
            voice_cache[code] = await voices.pick(code, settings.gradium)
        return voice_cache[code]

    @app.middleware("http")
    async def local_only(request: Request, call_next: Any) -> Any:
        proxied = any(h in request.headers for h in PROXY_HEADERS)
        if proxied and not request.url.path.startswith("/vobiz/"):
            return JSONResponse({"detail": "not found"}, status_code=404)
        return await call_next(request)

    static = resources.files("callprobe.web") / "static"

    @app.get("/", response_class=HTMLResponse)
    def index() -> str:
        return (static / "index.html").read_text(encoding="utf-8").replace("__V__", __version__)

    app.mount("/static", StaticFiles(directory=str(static)), name="static")

    @app.get("/api/setup")
    def setup() -> dict[str, Any]:
        return {
            "ready": settings.ready,
            "missing": [{"name": m.name, "how": m.how} for m in settings.problems],
            "languages": [
                {"code": lang.code, "name": lang.name, "native": lang.native}
                for lang in languages.LANGUAGES.values()
            ],
            "agents": [{"id": a.id, "title": a.title, "blurb": a.blurb} for a in AGENTS],
            "custom": CUSTOM,
            "brain": settings.brain,
            "version": __version__,
        }

    @app.post("/api/calls")
    async def start_call(body: CallRequest) -> dict[str, str]:
        if not settings.ready or settings.vobiz is None:
            names = ", ".join(m.name for m in settings.problems)
            raise HTTPException(503, f"finish setup first: {names}")
        if busy():
            raise HTTPException(409, "a call is already in progress; hang up first")
        try:
            to = normalize_number(body.to)
            language = languages.get(body.language)
            instructions = instructions_for(body.agent, body.instructions)
        except (VobizError, AgentError, languages.UnknownLanguageError) as exc:
            raise HTTPException(400, str(exc)) from exc
        if tunnel is not None:
            try:
                public["base"] = await tunnel.ensure()  # reopens a dropped tunnel
            except TunnelRateLimited as exc:
                raise HTTPException(503, f"The tunnel to this computer dropped. {exc}") from exc
            except TunnelError as exc:
                raise HTTPException(
                    503,
                    "The tunnel to this computer dropped and a new one could not be opened. "
                    "Check your internet connection and press Call me again.",
                ) from exc
        elif not await public_check(public["base"]):
            raise HTTPException(
                503,
                "The tunnel to this computer is down, so Vobiz cannot reach it. Stop callprobe "
                "(Ctrl+C) and start it again with --tunnel.",
            )
        try:
            voice = await resolve_voice(language.code)
        except GradiumError as exc:
            raise HTTPException(502, f"Gradium: {exc}") from exc

        system = system_prompt(instructions, language, voice.gender)
        title = next((a.title for a in AGENTS if a.id == body.agent), "Your own")
        room = Room(uuid.uuid4().hex, language, voice.uid, system, title, to[-4:])
        rooms[room.id] = room
        room.publish({"type": "dialing", "language": language.code})
        base = public["base"]
        try:
            await dial(
                settings.vobiz,
                to,
                f"{base}/vobiz/answer/{room.id}",
                f"{base}/vobiz/hangup/{room.id}",
            )
        except VobizError as exc:
            room.end("failed")
            raise HTTPException(502, str(exc)) from exc
        return {"id": room.id}

    @app.get("/api/calls/{call_id}/events")
    async def call_events(call_id: str) -> StreamingResponse:
        room = rooms.get(call_id)
        if room is None:
            raise HTTPException(404, "no such call")

        async def stream() -> AsyncIterator[str]:
            q: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
            backlog = list(room.events)
            room.listeners.add(q)
            try:
                for event in backlog:
                    yield _sse(event)
                if room.ended:
                    return
                while True:
                    try:
                        event = await asyncio.wait_for(q.get(), KEEPALIVE_S)
                    except asyncio.TimeoutError:
                        yield ": keepalive\n\n"
                        continue
                    yield _sse(event)
                    if event["type"] == "ended":
                        return
            finally:
                room.listeners.discard(q)

        return StreamingResponse(
            stream(), media_type="text/event-stream", headers={"Cache-Control": "no-cache"}
        )

    # ---- recordings (local only, like everything outside /vobiz/) ----------------------------

    @app.get("/api/recordings")
    def list_recordings() -> dict[str, Any]:
        if recordings is None:
            return {"enabled": False, "folder": "", "recordings": []}
        return {
            "enabled": True,
            "folder": str(recordings.folder.resolve()),
            "recordings": recordings.list(),
        }

    def _store() -> RecordingStore:
        if recordings is None:
            raise HTTPException(404, "recording is turned off")
        return recordings

    @app.get("/api/recordings/{rec_id}")
    def get_recording(rec_id: str) -> dict[str, Any]:
        try:
            return _store().get(rec_id)
        except KeyError as exc:
            raise HTTPException(404, "no such recording") from exc

    @app.get("/api/recordings/{rec_id}/audio")
    def recording_audio(rec_id: str) -> FileResponse:
        try:
            path = _store().audio(rec_id)
        except KeyError as exc:
            raise HTTPException(404, "no such recording") from exc
        return FileResponse(path, media_type="audio/wav", filename=f"callprobe-{rec_id}.wav")

    @app.delete("/api/recordings/{rec_id}", status_code=204)
    def delete_recording(rec_id: str) -> Response:
        try:
            _store().delete(rec_id)
        except KeyError as exc:
            raise HTTPException(404, "no such recording") from exc
        return Response(status_code=204)

    # ---- Vobiz callbacks ---------------------------------------------------------------------

    @app.api_route("/vobiz/answer/{call_id}", methods=["GET", "POST"])
    def answer(call_id: str) -> Response:
        room = rooms.get(call_id)
        if room is None or room.ended:
            xml = '<?xml version="1.0" encoding="UTF-8"?>\n<Response><Hangup/></Response>\n'
            return Response(xml, media_type="text/xml")
        ws_base = public["base"].replace("https://", "wss://", 1).replace("http://", "ws://", 1)
        return Response(stream_document(f"{ws_base}/vobiz/media/{room.id}"), media_type="text/xml")

    @app.websocket("/vobiz/media/{call_id}")
    async def media(websocket: WebSocket, call_id: str) -> None:
        room = rooms.get(call_id)
        if room is None or room.ended or room.streamed:
            await websocket.close(code=1008)
            return
        room.streamed = True
        await websocket.accept()
        try:
            await make_call(room, websocket, settings).run()
        finally:
            if not room.ended:
                room.end("completed")
            if recordings is not None and room.recorder.samples:
                # mixing a few minutes of audio takes a moment: keep it off the event loop
                await asyncio.to_thread(
                    recordings.save, room.recording_id, room.recorder, room.summary()
                )

    @app.post("/vobiz/hangup/{call_id}")
    async def hangup(call_id: str, request: Request) -> Response:
        room = rooms.get(call_id)
        if room is not None and not room.ended:
            form = dict(parse_qsl((await request.body()).decode()))
            duration = form.get("Duration", "")
            room.end(
                form.get("HangupCause", "completed"), int(duration) if duration.isdigit() else None
            )
        return Response(status_code=204)

    return app
