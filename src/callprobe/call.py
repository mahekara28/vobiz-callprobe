"""One live phone call: Vobiz streams the caller in, the agent's voice goes back out.

    phone ──── Vobiz ──media (mu-law)──▶ LiveCall ──▶ Gradium STT   words + "caller stopped"
                     ◀──playAudio─────── LiveCall ◀── Gradium TTS ◀── Claude, streamed

Turn taking
    Gradium STT reports words, and every 80 ms the probability that the caller has stopped
    talking. When there are words and that probability passes ``end_of_turn``, the caller's
    turn is over and the agent replies. Claude's reply is streamed into a TTS socket that is
    already open, and Gradium's audio is relayed to Vobiz in 20 ms frames as it arrives.

Barge-in
    If the caller speaks while the agent is writing or talking, the reply is cancelled and a
    ``clearAudio`` drops whatever Vobiz has not played yet. Vobiz confirms played audio with
    ``playedStream`` for the checkpoint sent after each reply.

Timing, per agent turn (what the page shows)
    hear   caller's last word ended  ->  callprobe decided the turn was over
    think  turn over                 ->  Claude's first words
    speak  Claude's first words      ->  first audio sent to Vobiz
The caller's last word is placed on the wall clock from STT's word timestamps and the moment
the first audio frame arrived, because Vobiz sends audio in real time.
"""

from __future__ import annotations

import asyncio
import base64
import json
import time
from collections.abc import AsyncIterator, Callable, Coroutine
from contextlib import suppress
from types import TracebackType
from typing import Any, Protocol

from callprobe.audio import FRAME_BYTES, ULAW_SILENCE
from callprobe.brain import CALL_CONNECTED, Brain, BrainError, Message
from callprobe.gradium.client import GradiumError
from callprobe.gradium.stt import Heard, HeardEnd, ListenEvent, Pause, close_unspaced_gaps

END_OF_TURN = 0.9  # Gradium's inactivity probability that ends the caller's turn
MAX_CALL_S = 300.0  # calls are demos; a forgotten one should not run up a bill

Emit = Callable[[dict[str, Any]], None]


class Socket(Protocol):
    """The Vobiz media WebSocket (FastAPI's ``WebSocket`` fits)."""

    async def receive_text(self) -> str: ...
    async def send_text(self, data: str) -> None: ...
    async def close(self, code: int = 1000) -> None: ...


class Ears(Protocol):
    async def __aenter__(self) -> Ears: ...
    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None: ...
    async def send(self, ulaw: bytes) -> None: ...
    def events(self) -> AsyncIterator[ListenEvent]: ...


class Mouth(Protocol):
    async def feed(self, text: str) -> None: ...
    async def finish(self) -> None: ...
    def audio(self) -> AsyncIterator[bytes]: ...
    async def close(self) -> None: ...


class Voice(Protocol):
    def prime(self) -> None: ...
    async def take(self) -> Mouth: ...
    async def close(self) -> None: ...


def _ms(start: float | None, end: float | None) -> int | None:
    if start is None or end is None:
        return None
    return max(0, round((end - start) * 1000))


class LiveCall:
    def __init__(
        self,
        socket: Socket,
        *,
        ears: Ears,
        voice: Voice,
        brain: Brain,
        emit: Emit,
        clock: Callable[[], float] = time.monotonic,
        end_of_turn: float = END_OF_TURN,
        max_call_s: float = MAX_CALL_S,
    ) -> None:
        self.socket, self.ears, self.voice, self.brain = socket, ears, voice, brain
        self.emit, self.clock = emit, clock
        self.end_of_turn, self.max_call_s = end_of_turn, max_call_s
        self.messages: list[Message] = []
        self.stream_id = ""
        self.audio_t0: float | None = None  # wall time of the first caller audio frame
        self.words: list[str] = []  # the caller's current turn, as heard so far
        self.last_word_end_s: float | None = None
        self.turn = 0
        self.reply: asyncio.Task[None] | None = None
        self.speaking = False  # audio sent to Vobiz and not yet played or cleared
        self.checkpoint = ""
        self._tasks: set[asyncio.Task[None]] = set()
        self._send_lock = asyncio.Lock()

    # ---- lifecycle ---------------------------------------------------------------------------

    async def run(self) -> None:
        """Serve the call until Vobiz closes the socket or the time limit is reached."""
        try:
            async with self.ears:
                self.voice.prime()
                self._spawn(self._listen())
                try:
                    await asyncio.wait_for(self._receive(), self.max_call_s)
                except asyncio.TimeoutError:
                    self.emit({"type": "note", "text": f"Time limit of {self.max_call_s:.0f} s"})
                    with suppress(Exception):
                        await self.socket.close()
        except GradiumError as exc:
            self.emit({"type": "error", "text": f"Gradium: {exc}"})
            with suppress(Exception):
                await self.socket.close()
        finally:
            for task in list(self._tasks):
                task.cancel()
            for task in list(self._tasks):
                with suppress(asyncio.CancelledError, Exception):
                    await task
            await self.voice.close()

    def _spawn(self, coro: Coroutine[Any, Any, None]) -> asyncio.Task[None]:
        task = asyncio.create_task(coro)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return task

    async def _send(self, message: dict[str, Any]) -> None:
        async with self._send_lock:
            await self.socket.send_text(json.dumps(message))

    # ---- Vobiz side --------------------------------------------------------------------------

    async def _receive(self) -> None:
        while True:
            try:
                raw = await self.socket.receive_text()
            except Exception:  # Vobiz ends a call by closing the socket
                return
            msg = json.loads(raw)
            event = msg.get("event")
            if event == "start":
                self.stream_id = str(msg.get("start", {}).get("streamId", ""))
                self.emit({"type": "answered"})
                now = self.clock()
                self.reply = self._spawn(self._respond(CALL_CONNECTED, now, now, greeting=True))
            elif event == "media":
                if self.audio_t0 is None:
                    self.audio_t0 = self.clock()
                await self.ears.send(base64.b64decode(msg["media"]["payload"]))
            elif event == "clearedAudio" or (
                event == "playedStream" and msg.get("name") == self.checkpoint
            ):
                self.speaking = False

    # ---- hearing -----------------------------------------------------------------------------

    async def _listen(self) -> None:
        try:
            async for event in self.ears.events():
                if isinstance(event, Heard):
                    self.words.append(event.text)
                    self.emit({"type": "hearing", "text": self._heard_text()})
                    if self._agent_busy():
                        await self._barge_in()
                elif isinstance(event, HeardEnd):
                    self.last_word_end_s = event.stop_s
                elif (
                    isinstance(event, Pause) and self.words and event.inactivity >= self.end_of_turn
                ):
                    self._end_turn()
        except GradiumError as exc:
            self.emit({"type": "error", "text": f"Gradium stopped listening: {exc}"})

    def _heard_text(self) -> str:
        return close_unspaced_gaps(" ".join(self.words)).strip()

    def _end_turn(self) -> None:
        text, self.words = self._heard_text(), []
        detected = self.clock()
        stopped = detected
        if self.audio_t0 is not None and self.last_word_end_s is not None:
            stopped = min(detected, self.audio_t0 + self.last_word_end_s)
        self.emit({"type": "caller", "text": text})
        self.reply = self._spawn(self._respond(text, stopped, detected))

    def _agent_busy(self) -> bool:
        return self.speaking or (self.reply is not None and not self.reply.done())

    async def _barge_in(self) -> None:
        reply, self.reply = self.reply, None
        if reply is not None and not reply.done():
            reply.cancel()
            with suppress(asyncio.CancelledError):
                await reply
        if self.speaking:
            self.speaking = False
            await self._send({"event": "clearAudio", "streamId": self.stream_id})

    # ---- speaking ----------------------------------------------------------------------------

    def _add_user(self, text: str) -> None:
        if self.messages and self.messages[-1]["role"] == "user":
            # the agent was cut off before it said anything: one turn, not two
            self.messages[-1]["content"] += " " + text
        else:
            self.messages.append({"role": "user", "content": text})

    async def _respond(
        self, heard: str, stopped: float, detected: float, *, greeting: bool = False
    ) -> None:
        self.turn += 1
        turn = self.turn
        self._add_user(heard)
        pieces: list[str] = []
        first_text: float | None = None
        first_audio: float | None = None
        interrupted = False
        mouth: Mouth | None = None
        writer: asyncio.Task[None] | None = None

        async def write(mouth: Mouth) -> None:
            nonlocal first_text
            try:
                async for piece in self.brain.reply(list(self.messages)):
                    if first_text is None:
                        first_text = self.clock()
                    pieces.append(piece)
                    self.emit({"type": "agent_partial", "turn": turn, "text": "".join(pieces)})
                    await mouth.feed(piece)
            finally:
                with suppress(Exception):
                    await mouth.finish()

        try:
            mouth = await self.voice.take()
            writer = asyncio.create_task(write(mouth))
            pending = b""
            async for chunk in mouth.audio():
                pending += chunk
                while len(pending) >= FRAME_BYTES:
                    frame, pending = pending[:FRAME_BYTES], pending[FRAME_BYTES:]
                    if first_audio is None:
                        first_audio = self.clock()
                    await self._play(frame)
            if pending:
                await self._play(pending + bytes([ULAW_SILENCE]) * (FRAME_BYTES - len(pending)))
            await writer  # surfaces a Claude error
            self.checkpoint = f"turn-{turn}"
            await self._send(
                {"event": "checkpoint", "streamId": self.stream_id, "name": self.checkpoint}
            )
        except asyncio.CancelledError:
            interrupted = True
            raise
        except (BrainError, GradiumError) as exc:
            self.emit({"type": "error", "text": str(exc)})
        finally:
            if writer is not None:
                writer.cancel()
                with suppress(asyncio.CancelledError, Exception):
                    await writer
            if mouth is not None:
                with suppress(Exception):
                    await mouth.close()
            text = "".join(pieces).strip()
            if text:
                self.messages.append({"role": "assistant", "content": text})
            self.emit(
                {
                    "type": "agent",
                    "turn": turn,
                    "text": text,
                    "greeting": greeting,
                    "interrupted": interrupted,
                    "hear_ms": _ms(stopped, detected),
                    "think_ms": _ms(detected, first_text),
                    "speak_ms": _ms(first_text, first_audio),
                    "total_ms": _ms(stopped, first_audio),
                }
            )

    async def _play(self, frame: bytes) -> None:
        self.speaking = True
        await self._send(
            {
                "event": "playAudio",
                "media": {
                    "contentType": "audio/x-mulaw",
                    "sampleRate": 8000,
                    "payload": base64.b64encode(frame).decode(),
                },
            }
        )
