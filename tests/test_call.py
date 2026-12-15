"""LiveCall against fake Vobiz, Gradium and Claude: no network, no phone."""

import asyncio
import base64
import json

import pytest

from callprobe.audio import FRAME_BYTES
from callprobe.brain import CALL_CONNECTED, BrainError
from callprobe.call import LiveCall
from callprobe.gradium.client import GradiumError
from callprobe.gradium.stt import Heard, HeardEnd, Pause
from callprobe.recording import Recorder


class FakeVobiz:
    """The media socket as callprobe sees it: Vobiz's messages in, the agent's out."""

    def __init__(self):
        self.inbox: asyncio.Queue = asyncio.Queue()
        self.sent: list[dict] = []
        self.closed = False

    async def receive_text(self):
        message = await self.inbox.get()
        if message is None:
            raise ConnectionError("closed")
        return message

    async def send_text(self, data):
        self.sent.append(json.loads(data))

    async def close(self, code=1000):
        self.closed = True
        await self.inbox.put(None)

    def push(self, **message):
        self.inbox.put_nowait(json.dumps(message))

    def hang_up(self):
        self.inbox.put_nowait(None)

    def events(self, name):
        return [m for m in self.sent if m["event"] == name]


class FakeEars:
    def __init__(self):
        self.queue: asyncio.Queue = asyncio.Queue()
        self.received = bytearray()

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return None

    async def send(self, ulaw):
        self.received += ulaw

    async def events(self):
        while True:
            event = await self.queue.get()
            if isinstance(event, Exception):
                raise event
            yield event

    def say(self, *events):
        for event in events:
            self.queue.put_nowait(event)


class FakeMouth:
    def __init__(self, voice):
        self.voice, self.text, self.done = voice, [], asyncio.Event()

    async def feed(self, text):
        self.text.append(text)

    async def finish(self):
        self.done.set()

    async def audio(self):
        await self.done.wait()
        spoken = "".join(self.text)
        self.voice.spoken.append(spoken)
        for _ in spoken.split():
            await asyncio.sleep(self.voice.word_s)
            yield b"\x01" * (FRAME_BYTES * 2 + 40)  # not frame-aligned on purpose

    async def close(self):
        self.voice.closed_mouths += 1


class FakeVoice:
    def __init__(self, word_s=0.0):
        self.spoken, self.closed_mouths, self.primed, self.closed = [], 0, False, False
        self.word_s = word_s

    def prime(self):
        self.primed = True

    async def take(self):
        return FakeMouth(self)

    async def close(self):
        self.closed = True


class FakeBrain:
    def __init__(self, *replies, error_on=None):
        self.replies, self.error_on, self.seen = list(replies), error_on, []

    async def reply(self, messages):
        self.seen.append([dict(m) for m in messages])
        if self.error_on == len(self.seen):
            raise BrainError("Claude declined to answer this turn")
        for word in self.replies.pop(0).split(" "):
            yield word + " "


class Harness:
    def __init__(self, brain, voice=None, settle_steps=0, recorder=None):
        self.vobiz, self.ears, self.voice = FakeVobiz(), FakeEars(), voice or FakeVoice()
        self.brain, self.emitted = brain, []
        self.call = LiveCall(
            self.vobiz,
            ears=self.ears,
            voice=self.voice,
            brain=brain,
            emit=self.emitted.append,
            settle_steps=settle_steps,
            recorder=recorder,
        )

    def of(self, kind):
        return [e for e in self.emitted if e["type"] == kind]

    async def until(self, predicate, timeout=2.0):
        async def wait():
            while not predicate():  # noqa: ASYNC110 - polling fakes is fine in tests
                await asyncio.sleep(0.005)

        await asyncio.wait_for(wait(), timeout)

    def answer(self):
        self.vobiz.push(event="start", start={"streamId": "s-1", "callId": "c-1"})
        self.vobiz.push(event="media", media={"payload": base64.b64encode(b"\xff" * 160).decode()})


async def test_greets_then_answers_a_caller_turn():
    h = Harness(FakeBrain("Hello, Saffron House here.", "Sure, for how many people?"))
    task = asyncio.create_task(h.call.run())
    h.answer()
    await h.until(lambda: len(h.of("agent")) == 1)

    greeting = h.of("agent")[0]
    assert greeting["greeting"] is True
    assert greeting["text"] == "Hello, Saffron House here."
    assert h.brain.seen[0] == [{"role": "user", "content": CALL_CONNECTED}]
    assert h.vobiz.events("checkpoint") == [
        {"event": "checkpoint", "streamId": "s-1", "name": "turn-1"}
    ]
    frames = h.vobiz.events("playAudio")
    assert all(len(base64.b64decode(f["media"]["payload"])) == FRAME_BYTES for f in frames)
    assert frames[0]["media"]["contentType"] == "audio/x-mulaw"

    h.vobiz.push(event="playedStream", name="turn-1")
    h.ears.say(Heard("I want", 0.2), Heard("a table", 0.6), HeardEnd(1.0), Pause(0.4))
    await asyncio.sleep(0.02)
    assert h.of("caller") == []  # not sure the caller is done yet
    h.ears.say(Pause(0.95))
    await h.until(lambda: len(h.of("agent")) == 2)

    assert h.of("caller") == [{"type": "caller", "text": "I want a table"}]
    assert h.brain.seen[1][-2:] == [
        {"role": "assistant", "content": "Hello, Saffron House here."},
        {"role": "user", "content": "I want a table"},
    ]
    reply = h.of("agent")[1]
    assert reply["text"] == "Sure, for how many people?"
    assert reply["interrupted"] is False
    for key in ("hear_ms", "think_ms", "speak_ms", "total_ms"):
        assert isinstance(reply[key], int) and reply[key] >= 0
    assert h.vobiz.events("clearAudio") == []

    h.vobiz.hang_up()
    await asyncio.wait_for(task, 2)
    assert h.voice.primed and h.voice.closed


async def test_caller_talking_over_the_agent_cuts_it_off():
    h = Harness(
        FakeBrain("One two three four five six seven eight.", "Okay."), voice=FakeVoice(word_s=0.03)
    )
    task = asyncio.create_task(h.call.run())
    h.answer()
    await h.until(lambda: len(h.vobiz.events("playAudio")) >= 2)

    h.ears.say(Heard("wait", 0.1))
    await h.until(lambda: len(h.of("agent")) == 1)
    assert h.of("agent")[0]["interrupted"] is True
    assert h.vobiz.events("clearAudio") == [{"event": "clearAudio", "streamId": "s-1"}]

    h.ears.say(HeardEnd(0.4), Pause(0.99))
    await h.until(lambda: len(h.of("agent")) == 2)
    assert h.of("caller")[-1]["text"] == "wait"
    h.vobiz.hang_up()
    await asyncio.wait_for(task, 2)


async def test_no_clear_audio_once_vobiz_has_played_the_reply():
    h = Harness(FakeBrain("Hi.", "Yes."))
    task = asyncio.create_task(h.call.run())
    h.answer()
    await h.until(lambda: len(h.of("agent")) == 1)
    h.vobiz.push(event="playedStream", name="turn-1")
    await asyncio.sleep(0.02)
    h.ears.say(Heard("hello", 0.1), HeardEnd(0.3), Pause(0.99))
    await h.until(lambda: len(h.of("agent")) == 2)
    assert h.vobiz.events("clearAudio") == []
    h.vobiz.hang_up()
    await asyncio.wait_for(task, 2)


async def test_a_pause_without_words_is_not_a_turn():
    h = Harness(FakeBrain("Hi."))
    task = asyncio.create_task(h.call.run())
    h.answer()
    await h.until(lambda: len(h.of("agent")) == 1)
    h.ears.say(Pause(0.99), Pause(0.99))
    await asyncio.sleep(0.05)
    assert h.of("caller") == []
    assert len(h.brain.seen) == 1
    h.vobiz.hang_up()
    await asyncio.wait_for(task, 2)


async def test_a_claude_error_is_reported_and_the_call_goes_on():
    h = Harness(FakeBrain("Hi.", "Still here.", error_on=2))
    task = asyncio.create_task(h.call.run())
    h.answer()
    await h.until(lambda: len(h.of("agent")) == 1)
    h.vobiz.push(event="playedStream", name="turn-1")
    h.ears.say(Heard("hello", 0.1), HeardEnd(0.3), Pause(0.99))
    await h.until(lambda: len(h.of("error")) == 1)
    assert "declined" in h.of("error")[0]["text"]
    h.ears.say(Heard("hello?", 1.1), HeardEnd(1.3), Pause(0.99))
    await h.until(lambda: len([e for e in h.of("agent") if e["text"]]) == 2)
    # the failed turn left no assistant message, so the two caller turns were merged
    assert h.brain.seen[2][-1] == {"role": "user", "content": "hello hello?"}
    h.vobiz.hang_up()
    await asyncio.wait_for(task, 2)


async def test_japanese_words_are_joined_without_spaces():
    h = Harness(FakeBrain("はい。", "かしこまりました。"))
    task = asyncio.create_task(h.call.run())
    h.answer()
    await h.until(lambda: len(h.of("agent")) == 1)
    h.vobiz.push(event="playedStream", name="turn-1")
    h.ears.say(Heard("予約", 0.1), Heard("し たい", 0.4), HeardEnd(0.8), Pause(0.99))
    await h.until(lambda: len(h.of("caller")) == 1)
    assert h.of("caller")[0]["text"] == "予約したい"
    h.vobiz.hang_up()
    await asyncio.wait_for(task, 2)


async def test_listener_failure_is_reported():
    h = Harness(FakeBrain("Hi."))
    task = asyncio.create_task(h.call.run())
    h.answer()
    h.ears.say(GradiumError("connection lost"))
    await h.until(lambda: len(h.of("error")) == 1)
    assert "connection lost" in h.of("error")[0]["text"]
    h.vobiz.hang_up()
    await asyncio.wait_for(task, 2)


async def test_time_limit_closes_the_call():
    vobiz, emitted = FakeVobiz(), []
    call = LiveCall(
        vobiz,
        ears=FakeEars(),
        voice=FakeVoice(),
        brain=FakeBrain(),
        emit=emitted.append,
        max_call_s=0.05,
    )
    await asyncio.wait_for(call.run(), 2)
    assert vobiz.closed
    assert emitted[-1]["type"] == "note"


@pytest.mark.parametrize("probability", [0.89, 0.5])
async def test_end_of_turn_threshold(probability):
    h = Harness(FakeBrain("Hi.", "Yes."))
    task = asyncio.create_task(h.call.run())
    h.answer()
    await h.until(lambda: len(h.of("agent")) == 1)
    h.ears.say(Heard("hello", 0.1), Pause(probability))
    await asyncio.sleep(0.03)
    assert h.of("caller") == []
    h.vobiz.hang_up()
    await asyncio.wait_for(task, 2)


async def test_late_words_drop_the_draft_quietly():
    # Seen on the live API: the "stopped" estimate passed 0.9 after "two people", and
    # "tomorrow at eight" was transcribed 0.2 to 0.8 s later.
    h = Harness(FakeBrain("Hi.", "draft one", "draft two", "Sure, eight it is."), settle_steps=3)
    task = asyncio.create_task(h.call.run())
    h.answer()
    await h.until(lambda: len(h.of("agent")) == 1)
    h.vobiz.push(event="playedStream", name="turn-1")
    played_before = len(h.vobiz.events("playAudio"))

    h.ears.say(Heard("a table for two people", 0.5), HeardEnd(1.5), Pause(0.99))
    await h.until(lambda: len(h.brain.seen) == 2)  # Claude starts on a draft right away
    h.ears.say(Heard("tomorrow", 1.6), Pause(0.99))  # still the same turn
    await h.until(lambda: len(h.brain.seen) == 3)
    h.ears.say(Heard("at eight.", 1.9), HeardEnd(2.4), Pause(0.99), Pause(0.99))
    await asyncio.sleep(0.05)
    assert h.of("caller") == []  # not settled yet: two quiet steps of three
    assert len(h.vobiz.events("playAudio")) == played_before  # drafts never play
    h.ears.say(Pause(0.99))
    await h.until(lambda: len(h.of("agent")) == 2)

    assert h.of("caller") == [
        {"type": "caller", "text": "a table for two people tomorrow at eight."}
    ]
    assert h.brain.seen[-1][-1] == {
        "role": "user",
        "content": "a table for two people tomorrow at eight.",
    }
    assert len(h.brain.seen) == 4  # greeting, then a draft after each late word
    assert h.of("agent")[1]["text"] == "Sure, eight it is."  # only the settled draft is heard
    assert h.of("agent")[1]["interrupted"] is False
    assert h.vobiz.events("clearAudio") == []
    assert [m["role"] for m in h.call.messages] == ["user", "assistant", "user", "assistant"]
    h.vobiz.hang_up()
    await asyncio.wait_for(task, 2)


async def test_a_settled_turn_with_quiet_steps_already_counted_commits_at_once():
    h = Harness(FakeBrain("Hi.", "Yes."), settle_steps=3)
    task = asyncio.create_task(h.call.run())
    h.answer()
    await h.until(lambda: len(h.of("agent")) == 1)
    h.vobiz.push(event="playedStream", name="turn-1")
    # three unsure steps, then a sure one: the words are long settled
    h.ears.say(Heard("hello", 0.1), Pause(0.3), Pause(0.4), Pause(0.5), Pause(0.99))
    await h.until(lambda: len(h.of("agent")) == 2)
    assert h.of("caller") == [{"type": "caller", "text": "hello"}]
    h.vobiz.hang_up()
    await asyncio.wait_for(task, 2)


async def test_hanging_up_mid_reply_still_reports_the_turn():
    h = Harness(FakeBrain("One two three four five six seven eight."), voice=FakeVoice(word_s=0.03))
    task = asyncio.create_task(h.call.run())
    h.answer()
    await h.until(lambda: len(h.vobiz.events("playAudio")) >= 2)
    h.vobiz.hang_up()
    await asyncio.wait_for(task, 2)
    (turn,) = h.of("agent")
    assert turn["text"] == "One two three four five six seven eight."
    assert turn["interrupted"] is False  # the call ended; nobody talked over the agent


class SlowEars(FakeEars):
    async def __aenter__(self):
        await asyncio.sleep(0.3)  # Gradium's STT socket takes a while to open
        return self


async def test_the_greeting_does_not_wait_for_the_stt_socket():
    vobiz, ears, emitted = FakeVobiz(), SlowEars(), []
    call = LiveCall(
        vobiz, ears=ears, voice=FakeVoice(), brain=FakeBrain("Hi."), emit=emitted.append
    )
    task = asyncio.create_task(call.run())
    vobiz.push(event="start", start={"streamId": "s-1"})
    vobiz.push(event="media", media={"payload": base64.b64encode(b"\x01" * 160).decode()})
    await asyncio.sleep(0.1)
    assert [e["type"] for e in emitted][:2] == ["answered", "agent"]
    assert len(ears.received) == 0  # STT still connecting
    await asyncio.sleep(0.35)
    assert bytes(ears.received) == b"\x01" * 160  # caught up on the queued audio
    vobiz.hang_up()
    await asyncio.wait_for(task, 2)


async def test_a_late_burst_of_audio_does_not_skew_the_clock():
    now = [1.0]
    vobiz = FakeVobiz()
    call = LiveCall(
        vobiz,
        ears=FakeEars(),
        voice=FakeVoice(),
        brain=FakeBrain("Hi."),
        emit=lambda e: None,
        clock=lambda: now[0],
    )
    task = asyncio.create_task(call.run())
    frame = base64.b64encode(b"\xff" * 160).decode()
    for _ in range(50):  # one second of audio, all read at t = 1.0
        vobiz.push(event="media", media={"payload": frame})
    await asyncio.sleep(0.05)
    assert call.audio_t0 == pytest.approx(0.02)  # not 1.0: the stream began a second earlier
    now[0] = 1.02  # then frames arrive in real time
    vobiz.push(event="media", media={"payload": frame})
    await asyncio.sleep(0.02)
    assert call.audio_t0 == pytest.approx(0.02)
    vobiz.hang_up()
    await asyncio.wait_for(task, 2)


class SlowVoice(FakeVoice):
    async def take(self):
        await asyncio.sleep(0.3)  # a TTS socket that was not ready in advance
        return FakeMouth(self)


async def test_the_model_starts_while_the_voice_socket_opens():
    h = Harness(FakeBrain("Hello there, Saffron House."), voice=SlowVoice())
    task = asyncio.create_task(h.call.run())
    h.answer()
    await h.until(lambda: len(h.of("agent")) == 1)
    greeting = h.of("agent")[0]
    assert greeting["text"] == "Hello there, Saffron House."
    assert greeting["think_ms"] < 150  # the model did not wait for the socket
    assert greeting["speak_ms"] >= 250  # the socket wait shows up as speaking time
    h.vobiz.hang_up()
    await asyncio.wait_for(task, 2)


async def test_the_recorder_gets_both_sides_of_the_call():
    recorder = Recorder()
    h = Harness(FakeBrain("Hello there."), recorder=recorder)
    task = asyncio.create_task(h.call.run())
    h.answer()
    await h.until(lambda: len(h.of("agent")) == 1)
    played = b"".join(base64.b64decode(f["media"]["payload"]) for f in h.vobiz.events("playAudio"))
    assert bytes(recorder.caller) == b"\xff" * 160
    assert b"".join(frame for _, frame in recorder.agent) == played
    h.vobiz.hang_up()
    await asyncio.wait_for(task, 2)


async def test_talking_over_the_agent_cuts_the_recording_too():
    recorder = Recorder()
    h = Harness(
        FakeBrain("One two three four five six seven eight.", "Okay."),
        voice=FakeVoice(word_s=0.03),
        recorder=recorder,
    )
    task = asyncio.create_task(h.call.run())
    h.answer()
    await h.until(lambda: len(h.vobiz.events("playAudio")) >= 2)
    h.ears.say(Heard("wait", 0.1))
    await h.until(lambda: len(h.vobiz.events("clearAudio")) == 1)
    # the reply was queued to start after the caller's one frame, and no more caller audio came
    # before the barge-in, so none of it had played: the recording drops all of it
    assert recorder.playhead == len(recorder.caller) == 160
    assert recorder.agent == []
    h.vobiz.hang_up()
    await asyncio.wait_for(task, 2)
