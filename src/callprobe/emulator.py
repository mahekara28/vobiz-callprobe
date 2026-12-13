"""Stand in for Vobiz on one call.

The emulator opens the agent's media WebSocket exactly as Vobiz does (a ``start`` event, then a
``media`` frame every 20 ms), speaks each caller turn in real time, and simulates the phone line
on the way back: agent audio "plays" in real time, ``playedStream`` is sent when audio up to a
``checkpoint`` has played, and ``clearAudio`` is acknowledged with ``clearedAudio``.

Everything is timestamped against the moment the socket opened and kept in a
:class:`~callprobe.recording.CallRecording`; the emulator itself does no scoring.
"""

from __future__ import annotations

import asyncio
import contextlib
import time
import uuid
from collections import deque
from collections.abc import Callable, Coroutine
from dataclasses import dataclass
from typing import Any

from websockets.asyncio.client import ClientConnection, connect
from websockets.exceptions import ConnectionClosed

from callprobe import audio, protocol
from callprobe.recording import CallerTurnRecord, CallRecording, Playback


@dataclass(frozen=True)
class CallerTurn:
    text: str
    audio: bytes  # mu-law 8 kHz
    pause_ms: int = 600
    interrupt_after_ms: int | None = None


@dataclass(frozen=True)
class Timing:
    greeting_timeout_s: float = 8.0  # how long to wait for the agent to start a greeting
    reply_timeout_s: float = 15.0  # how long to wait for the agent to start any reply
    quiet_s: float = 1.2  # silence after the last audio that ends a reply with no checkpoint
    connect_timeout_s: float = 10.0


class _Outgoing:
    """Caller frames waiting to go out, tagged with the turn they belong to."""

    def __init__(self) -> None:
        self.frames: deque[tuple[int, bytes, bool, bool]] = deque()

    def speak(self, turn: int, data: bytes) -> None:
        chunks = list(audio.frames(data))
        for i, frame in enumerate(chunks):
            self.frames.append((turn, frame, i == 0, i == len(chunks) - 1))


class Emulator:
    def __init__(
        self,
        stream_url: str,
        turns: list[CallerTurn],
        timing: Timing | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.stream_url = stream_url
        self.turns = turns
        self.timing = timing or Timing()
        self._clock = clock
        self._t0 = 0.0
        self.rec = CallRecording(stream_url=stream_url)
        self.rec.caller_turns = [
            CallerTurnRecord(i, t.text, interrupts=t.interrupt_after_ms is not None)
            for i, t in enumerate(turns)
        ]
        self._out = _Outgoing()
        self._playback = Playback()
        self._ws: ClientConnection | None = None
        self._send_lock = asyncio.Lock()
        self._audio_event = asyncio.Event()  # set on every playAudio
        self._spoken = [asyncio.Event() for _ in turns]  # caller finished speaking turn i
        self._last_audio_at = 0.0
        self._last_checkpoint_at = -1.0
        self._tasks: set[asyncio.Task[None]] = set()

    def now(self) -> float:
        return self._clock() - self._t0

    # ---- wire ----------------------------------------------------------------------------

    async def _send(self, message: str) -> None:
        assert self._ws is not None
        async with self._send_lock:
            await self._ws.send(message)

    async def _sender(self) -> None:
        """Send one 20 ms frame per tick on an absolute schedule, so timing never drifts."""
        silence = audio.silence(audio.FRAME_MS)
        tick = audio.FRAME_MS / 1000
        n = 0
        while True:
            if self._out.frames:
                turn, frame, first, last = self._out.frames.popleft()
                record = self.rec.caller_turns[turn]
                if first:
                    record.start = self.now()
                await self._send(protocol.media_event(frame))
                if last:
                    record.end = self.now() + tick  # the frame takes 20 ms to play
                    self._spoken[turn].set()
            else:
                await self._send(protocol.media_event(silence))
            n += 1
            delay = self._t0 + n * tick - self._clock()
            await asyncio.sleep(max(0.0, delay))

    async def _receiver(self) -> None:
        assert self._ws is not None
        async for raw in self._ws:
            event = protocol.parse_agent_event(raw)
            now = self.now()
            if isinstance(event, protocol.PlayAudio):
                self.rec.chunks.append(self._playback.queue(now, event.audio))
                self._last_audio_at = now
                self._audio_event.set()
            elif isinstance(event, protocol.Checkpoint):
                self.rec.checkpoints.append((now, event.name))
                self._last_checkpoint_at = now
                self._spawn(self._ack_checkpoint(event.name, self._playback.generation))
            elif isinstance(event, protocol.ClearAudio):
                self.rec.clears.append(now)
                self._playback.clear(now)
                await self._send(protocol.cleared_audio_event())
            else:
                self.rec.unknown_events.append(event.event)

    async def _ack_checkpoint(self, name: str, generation: int) -> None:
        await asyncio.sleep(max(0.0, self._playback.until - self.now()))
        if generation == self._playback.generation:  # not cleared in the meantime
            await self._send(protocol.played_stream_event(name))

    def _spawn(self, coro: Coroutine[Any, Any, None]) -> None:
        task = asyncio.create_task(coro)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    # ---- turn-taking ---------------------------------------------------------------------

    async def _wait_for_audio_after(self, t: float, timeout_s: float) -> bool:
        """Wait until agent audio arrives after time ``t``. False on timeout."""
        deadline = self.now() + timeout_s
        while self._last_audio_at <= t or not self.rec.chunks:
            remaining = deadline - self.now()
            if remaining <= 0:
                return False
            self._audio_event.clear()
            with contextlib.suppress(asyncio.TimeoutError):
                await asyncio.wait_for(self._audio_event.wait(), remaining)
        return True

    async def _wait_until_agent_done(self) -> None:
        """Wait for the line to go quiet: playback drained and the reply over.

        A reply is over once a checkpoint arrived after its last audio, or once no audio has
        arrived for ``quiet_s``.
        """
        while True:
            now = self.now()
            drained = not self._playback.playing(now)
            checkpointed = self._last_checkpoint_at >= self._last_audio_at
            quiet = now - self._last_audio_at >= self.timing.quiet_s
            if drained and (checkpointed or quiet):
                return
            await asyncio.sleep(audio.FRAME_MS / 1000)

    def _first_audio_after(self, t: float) -> float | None:
        return next((c.at for c in self.rec.chunks if c.at > t), None)

    async def _drive(self) -> None:
        """Play the caller's side of the conversation.

        A normal turn waits for the agent's previous reply to finish, pauses, then speaks.
        An interrupting turn (``interrupt_after_ms``) speaks that long after the agent's reply
        *started*, while it is still talking, which is how the barge-in check gets its data.
        If the agent never replies, the caller carries on after ``reply_timeout_s``.
        """
        reply_started: float | None = None
        if await self._wait_for_audio_after(-1.0, self.timing.greeting_timeout_s):
            reply_started = self._first_audio_after(-1.0)
        for i, turn in enumerate(self.turns):
            if turn.interrupt_after_ms is not None and reply_started is not None:
                cut_in_at = reply_started + turn.interrupt_after_ms / 1000
                await asyncio.sleep(max(0.0, cut_in_at - self.now()))
            else:
                await self._wait_until_agent_done()
                await asyncio.sleep(turn.pause_ms / 1000)
            self._out.speak(i, turn.audio)
            await self._spoken[i].wait()
            end = self.rec.caller_turns[i].end or self.now()
            reply_started = None
            if await self._wait_for_audio_after(end, self.timing.reply_timeout_s):
                reply_started = self._first_audio_after(end)
        if reply_started is not None:
            await self._wait_until_agent_done()

    async def run(self) -> CallRecording:
        self._t0 = self._clock()
        sender = receiver = None
        try:
            async with connect(
                self.stream_url, open_timeout=self.timing.connect_timeout_s, max_size=None
            ) as ws:
                self._ws = ws
                call_id = f"callprobe-{uuid.uuid4().hex[:12]}"
                await self._send(protocol.start_event(f"stream-{call_id}", call_id))
                sender = asyncio.create_task(self._sender())
                receiver = asyncio.create_task(self._receiver())
                drive = asyncio.create_task(self._drive())
                done, _ = await asyncio.wait({drive, receiver}, return_when=asyncio.FIRST_COMPLETED)
                if receiver in done and drive not in done:
                    drive.cancel()
                    receiver.result()  # re-raise a protocol error
                    self.rec.error = "agent closed the media socket before the call finished"
        except ConnectionClosed:
            self.rec.error = "agent closed the media socket before the call finished"
        finally:
            for task in (sender, receiver, *self._tasks):
                if task is not None:
                    task.cancel()
            self.rec.ended_at = self.now()
        return self.rec


async def run_call(
    stream_url: str, turns: list[CallerTurn], timing: Timing | None = None
) -> CallRecording:
    return await Emulator(stream_url, turns, timing).run()
