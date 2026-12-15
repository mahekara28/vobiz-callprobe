"""One live phone call: Vobiz streams the caller in, the agent's voice goes back out.

    phone ──── Vobiz ──media (mu-law)──▶ LiveCall ──▶ Gradium STT   words + "caller stopped"
                     ◀──playAudio─────── LiveCall ◀── Gradium TTS ◀── Claude, streamed

Turn taking
    Gradium STT reports words, and every 80 ms the probability that the caller has stopped.
    Its words run about 0.8 s behind the audio, while the "stopped" estimate does not, so on a
    real call the estimate can pass ``end_of_turn`` before the last words are transcribed.
    LiveCall therefore drafts a reply as soon as the caller seems done (Claude starts writing,
    Gradium starts speaking into a buffer) but plays nothing until ``settle_steps`` steps have
    passed with no new word. A word in that window drops the draft quietly and the turn goes
    on. Claude takes about as long to start as the window lasts, so the wait is nearly free.

Barge-in
    If the caller speaks while a reply is playing, the reply is cancelled and ``clearAudio``
    drops whatever Vobiz has not played yet. Vobiz confirms played audio with ``playedStream``
    for the checkpoint sent after each reply.

Timing, per agent turn (what the page shows)
    hear   caller's last word ended  ->  callprobe judged the caller done
    think  judged done               ->  Claude's first words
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
from dataclasses import dataclass, field
from types import TracebackType
from typing import Any, Protocol

from callprobe.audio import FRAME_BYTES, SAMPLE_RATE, ULAW_SILENCE
from callprobe.brain import CALL_CONNECTED, Brain, BrainError, Message
from callprobe.gradium.client import GradiumError
from callprobe.gradium.stt import Heard, HeardEnd, ListenEvent, Pause, close_unspaced_gaps
from callprobe.recording import Recorder

END_OF_TURN = 0.9  # Gradium's inactivity probability that ends the caller's turn
SETTLE_STEPS = 10  # 80 ms steps with no new word before a reply may play (Gradium's text delay)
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


@dataclass
class Reply:
    """One agent turn in progress. Until ``go`` is set it is a draft and may be dropped."""

    heard: str
    stopped: float  # wall time the caller's last word ended
    detected: float  # wall time the caller was judged done
    greeting: bool = False
    interrupted: bool = False  # the caller talked over it
    go: asyncio.Event = field(default_factory=asyncio.Event)
    task: asyncio.Task[None] | None = None

    @property
    def running(self) -> bool:
        return self.task is not None and not self.task.done()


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
        settle_steps: int = SETTLE_STEPS,
        max_call_s: float = MAX_CALL_S,
        recorder: Recorder | None = None,
    ) -> None:
        self.socket, self.ears, self.voice, self.brain = socket, ears, voice, brain
        self.emit, self.clock = emit, clock
        self.end_of_turn, self.settle_steps, self.max_call_s = end_of_turn, settle_steps, max_call_s
        self.recorder = recorder
        self.messages: list[Message] = []
        self.stream_id = ""
        # Wall time at which the caller's audio stream began. Each frame arrives no earlier than
        # it was spoken, so the earliest of (arrival - position in the stream) is the best
        # estimate, and a burst of frames read late cannot skew it.
        self.audio_t0: float | None = None
        self.audio_bytes = 0
        self.audio: asyncio.Queue[bytes] = asyncio.Queue()
        self.words: list[str] = []  # the caller's current turn, as heard so far
        self.last_word_end_s: float | None = None
        self.steps_since_word = 0
        self.turn = 0
        self.reply: Reply | None = None
        self.speaking = False  # audio sent to Vobiz and not yet played or cleared
        self.checkpoint = ""
        self._tasks: set[asyncio.Task[None]] = set()
        self._send_lock = asyncio.Lock()

    # ---- lifecycle ---------------------------------------------------------------------------

    async def run(self) -> None:
        """Serve the call until Vobiz closes the socket or the time limit is reached."""
        # Read the call from the first moment: the greeting must not wait for the STT socket,
        # which opens alongside and catches up on the audio queued meanwhile.
        try:
            self.voice.prime()
            self._spawn(self._hear())
            try:
                await asyncio.wait_for(self._receive(), self.max_call_s)
            except asyncio.TimeoutError:
                self.emit({"type": "note", "text": f"Time limit of {self.max_call_s:.0f} s"})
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
                self._start(Reply(CALL_CONNECTED, now, now, greeting=True), commit=True)
            elif event == "media":
                frame = base64.b64decode(msg["media"]["payload"])
                origin = self.clock() - self.audio_bytes / SAMPLE_RATE
                self.audio_t0 = origin if self.audio_t0 is None else min(self.audio_t0, origin)
                self.audio_bytes += len(frame)
                self.audio.put_nowait(frame)
                if self.recorder is not None:
                    self.recorder.hear(frame)
            elif event == "clearedAudio" or (
                event == "playedStream" and msg.get("name") == self.checkpoint
            ):
                self.speaking = False

    # ---- hearing -----------------------------------------------------------------------------

    async def _hear(self) -> None:
        try:
            async with self.ears:
                self._spawn(self._feed())
                await self._listen()
        except GradiumError as exc:
            self.emit({"type": "error", "text": f"Gradium: {exc}"})
            with suppress(Exception):
                await self.socket.close()

    async def _feed(self) -> None:
        while True:
            await self.ears.send(await self.audio.get())

    async def _listen(self) -> None:
        try:
            async for event in self.ears.events():
                if isinstance(event, Heard):
                    await self._on_word(event.text)
                elif isinstance(event, HeardEnd):
                    self.last_word_end_s = event.stop_s
                elif isinstance(event, Pause):
                    self._on_pause(event.inactivity)
        except GradiumError as exc:
            self.emit({"type": "error", "text": f"Gradium stopped listening: {exc}"})

    def _heard_text(self) -> str:
        return close_unspaced_gaps(" ".join(self.words)).strip()

    async def _on_word(self, text: str) -> None:
        self.words.append(text)
        self.steps_since_word = 0
        self.emit({"type": "hearing", "text": self._heard_text()})
        reply = self.reply
        if reply is not None and reply.running and not reply.go.is_set():
            await self._drop(reply)  # a draft: the caller was not done after all
        elif self.speaking or (reply is not None and reply.running):
            await self._barge_in()

    def _on_pause(self, inactivity: float) -> None:
        self.steps_since_word += 1
        if not self.words or inactivity < self.end_of_turn:
            return
        draft = self.reply if self.reply is not None and not self.reply.go.is_set() else None
        if draft is None or not draft.running:
            self._draft()
        elif self.steps_since_word >= self.settle_steps:
            self._commit(draft)

    def _draft(self) -> None:
        detected = self.clock()
        stopped = detected
        if self.audio_t0 is not None and self.last_word_end_s is not None:
            stopped = min(detected, self.audio_t0 + self.last_word_end_s)
        self._start(Reply(self._heard_text(), stopped, detected), commit=False)
        if self.steps_since_word >= self.settle_steps:
            assert self.reply is not None
            self._commit(self.reply)

    def _commit(self, reply: Reply) -> None:
        self.words = []
        self.emit({"type": "caller", "text": reply.heard})
        reply.go.set()

    def _start(self, reply: Reply, *, commit: bool) -> None:
        self.reply = reply
        if commit:
            reply.go.set()
        reply.task = self._spawn(self._respond(reply))

    async def _drop(self, reply: Reply) -> None:
        assert reply.task is not None
        reply.task.cancel()
        with suppress(asyncio.CancelledError):
            await reply.task
        if self.reply is reply:
            self.reply = None

    async def _barge_in(self) -> None:
        reply, self.reply = self.reply, None
        if reply is not None and reply.running:
            reply.interrupted = True
            await self._drop(reply)
        if self.speaking:
            self.speaking = False
            if self.recorder is not None:
                self.recorder.clear()
            await self._send({"event": "clearAudio", "streamId": self.stream_id})

    # ---- speaking ----------------------------------------------------------------------------

    def _history_with(self, heard: str) -> list[Message]:
        history = [dict(m) for m in self.messages]
        if history and history[-1]["role"] == "user":
            # the agent was cut off before it said anything: one turn, not two
            history[-1]["content"] += " " + heard
        else:
            history.append({"role": "user", "content": heard})
        return history

    async def _respond(self, reply: Reply) -> None:
        history = self._history_with(reply.heard)
        pieces: list[str] = []
        first_text: float | None = None
        first_audio: float | None = None
        committed = False
        turn = 0
        mouth: Mouth | None = None
        mouth_task: asyncio.Task[Mouth] | None = None
        writer: asyncio.Task[None] | None = None

        async def write(mouth_task: asyncio.Task[Mouth]) -> None:
            # The model starts at once; its first words wait here if the TTS socket is not
            # ready yet, so neither waits for the other to start.
            nonlocal first_text
            fed = 0
            try:
                async for piece in self.brain.reply(history):
                    if first_text is None:
                        first_text = self.clock()
                    pieces.append(piece)
                    if committed:
                        self.emit({"type": "agent_partial", "turn": turn, "text": "".join(pieces)})
                    if mouth_task.done():
                        ready = mouth_task.result()
                        while fed < len(pieces):
                            await ready.feed(pieces[fed])
                            fed += 1
                ready = await mouth_task
                while fed < len(pieces):
                    await ready.feed(pieces[fed])
                    fed += 1
            finally:
                with suppress(Exception):
                    await (await mouth_task).finish()

        async def commit() -> None:
            nonlocal committed, turn
            await reply.go.wait()
            committed = True
            self.messages[:] = history
            self.turn += 1
            turn = self.turn

        try:
            mouth_task = asyncio.create_task(self.voice.take())
            writer = asyncio.create_task(write(mouth_task))
            mouth = await mouth_task
            pending = b""
            async for chunk in mouth.audio():
                if not committed:
                    await commit()
                pending += chunk
                while len(pending) >= FRAME_BYTES:
                    frame, pending = pending[:FRAME_BYTES], pending[FRAME_BYTES:]
                    if first_audio is None:
                        first_audio = self.clock()
                    await self._play(frame)
            if pending:
                await self._play(pending + bytes([ULAW_SILENCE]) * (FRAME_BYTES - len(pending)))
            await writer  # surfaces a model error
            if not committed:
                await commit()
            self.checkpoint = f"turn-{turn}"
            await self._send(
                {"event": "checkpoint", "streamId": self.stream_id, "name": self.checkpoint}
            )
        except (BrainError, GradiumError) as exc:
            if not committed:
                await commit()  # report it only if the caller really was done
            self.emit({"type": "error", "text": str(exc)})
        finally:
            if writer is not None:
                writer.cancel()
            if mouth_task is not None and not mouth_task.done():
                mouth_task.cancel()
            # report the turn before any await: teardown may cancel this task again
            if committed:
                self._finish(reply, turn, "".join(pieces).strip(), first_text, first_audio)
            if writer is not None:
                await asyncio.gather(writer, return_exceptions=True)
            if mouth is not None:
                with suppress(Exception):
                    await mouth.close()

    def _finish(
        self,
        reply: Reply,
        turn: int,
        text: str,
        first_text: float | None,
        first_audio: float | None,
    ) -> None:
        if text:
            self.messages.append({"role": "assistant", "content": text})
        self.emit(
            {
                "type": "agent",
                "turn": turn,
                "text": text,
                "greeting": reply.greeting,
                "interrupted": reply.interrupted,
                "hear_ms": _ms(reply.stopped, reply.detected),
                "think_ms": _ms(reply.detected, first_text),
                "speak_ms": _ms(first_text, first_audio),
                "total_ms": _ms(reply.stopped, first_audio),
            }
        )

    async def _play(self, frame: bytes) -> None:
        self.speaking = True
        if self.recorder is not None:
            self.recorder.speak(frame)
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
