"""What happened on one call, as a timeline, split into turns.

The emulator only records raw events with timestamps (seconds since the media socket opened).
Everything a check needs, such as "when did the agent start answering turn 2" or "how long did
it keep talking after the caller cut in", is derived here so every check reads the same numbers.

Playback is modelled the way a phone line behaves: audio plays in real time from when it
arrives, queued audio plays after what is already playing, and ``clearAudio`` drops whatever has
not played yet.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from callprobe import audio


@dataclass(frozen=True)
class AgentChunk:
    at: float  # arrival time
    audio: bytes
    play_start: float  # when this chunk starts playing on the simulated line
    play_end: float


@dataclass
class CallerTurnRecord:
    index: int
    text: str
    start: float | None = None  # first frame of caller speech sent
    end: float | None = None  # last frame sent
    interrupts: bool = False


@dataclass
class AgentTurn:
    """The agent's audio in reply to one caller turn (index -1 is the greeting)."""

    index: int
    after: float  # the moment the reply window opened (caller end, or call start)
    chunks: list[AgentChunk] = field(default_factory=list)

    @property
    def audio(self) -> bytes:
        return b"".join(c.audio for c in self.chunks)

    @property
    def first_audio_at(self) -> float | None:
        return self.chunks[0].at if self.chunks else None

    @property
    def first_speech_at(self) -> float | None:
        """When the first audible speech plays, skipping leading silence the agent sent."""
        for chunk in self.chunks:
            offset = audio.first_speech_s(chunk.audio)
            if offset is not None:
                return chunk.play_start + offset
        return None

    @property
    def play_end(self) -> float | None:
        return max((c.play_end for c in self.chunks), default=None)


@dataclass
class CallRecording:
    stream_url: str
    caller_turns: list[CallerTurnRecord] = field(default_factory=list)
    chunks: list[AgentChunk] = field(default_factory=list)
    clears: list[float] = field(default_factory=list)
    checkpoints: list[tuple[float, str]] = field(default_factory=list)
    unknown_events: list[str] = field(default_factory=list)
    ended_at: float = 0.0
    error: str | None = None

    def agent_turns(self) -> list[AgentTurn]:
        """Assign every chunk of agent audio to the caller turn it answers.

        A chunk belongs to the latest caller turn that had *ended* when it arrived; an
        interrupting turn owns audio from when the caller *started* talking over the agent.
        Audio before any caller speech is the greeting (index -1).
        """
        boundaries: list[tuple[float, int]] = [(0.0, -1)]
        for turn in self.caller_turns:
            opened = turn.start if turn.interrupts else turn.end
            if opened is not None:
                boundaries.append((opened, turn.index))
        turns = {index: AgentTurn(index=index, after=at) for at, index in boundaries}
        for chunk in self.chunks:
            owner = -1
            for at, index in boundaries:
                if chunk.at >= at:
                    owner = index
            turns[owner].chunks.append(chunk)
        return [turns[index] for _, index in boundaries]

    def agent_turn(self, index: int) -> AgentTurn | None:
        return next((t for t in self.agent_turns() if t.index == index), None)

    def audible_until(self, t: float) -> float:
        """When the line would fall silent, judged from audio that had arrived by ``t``.

        Accounts for ``clearAudio``: a clear at or after ``t`` cuts playback at the clear.
        """
        end = t
        for chunk in self.chunks:
            if chunk.at <= t:
                end = max(end, chunk.play_end)
        cut = next((c for c in self.clears if c >= t), None)
        return min(end, cut) if cut is not None else end

    @property
    def agent_audio(self) -> bytes:
        return b"".join(c.audio for c in self.chunks)


class Playback:
    """The simulated phone line: tracks when queued agent audio will finish playing."""

    def __init__(self) -> None:
        self.until = 0.0
        self.generation = 0  # bumps on every clear, so stale playedStream acks are dropped

    def queue(self, at: float, data: bytes) -> AgentChunk:
        start = max(at, self.until)
        self.until = start + audio.duration_s(data)
        return AgentChunk(at=at, audio=data, play_start=start, play_end=self.until)

    def clear(self, at: float) -> None:
        self.until = at
        self.generation += 1

    def playing(self, now: float) -> bool:
        return now < self.until
