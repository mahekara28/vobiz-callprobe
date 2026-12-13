import base64
import json

import pytest

from callprobe import protocol


def test_start_event_shape_matches_vobiz():
    msg = json.loads(protocol.start_event("s-1", "c-1"))
    assert msg["event"] == "start"
    assert msg["start"]["streamId"] == "s-1"
    assert msg["start"]["callId"] == "c-1"
    assert msg["start"]["mediaFormat"] == {"encoding": "audio/x-mulaw", "sampleRate": 8000}


def test_media_event_encodes_payload():
    msg = json.loads(protocol.media_event(b"\x01\x02"))
    assert base64.b64decode(msg["media"]["payload"]) == b"\x01\x02"


def test_ack_events():
    assert json.loads(protocol.played_stream_event("turn-1")) == {
        "event": "playedStream",
        "name": "turn-1",
    }
    assert json.loads(protocol.cleared_audio_event()) == {"event": "clearedAudio"}


def play(payload: bytes, **media):
    return json.dumps(
        {
            "event": "playAudio",
            "media": {"payload": base64.b64encode(payload).decode(), **media},
        }
    )


def test_parse_play_audio():
    event = protocol.parse_agent_event(play(b"abc", contentType="audio/x-mulaw", sampleRate=8000))
    assert event == protocol.PlayAudio(b"abc")


def test_parse_play_audio_defaults_to_mulaw():
    assert protocol.parse_agent_event(play(b"x")) == protocol.PlayAudio(b"x")


@pytest.mark.parametrize(
    "media",
    [{"contentType": "audio/l16"}, {"sampleRate": 16000}],
)
def test_parse_play_audio_rejects_other_formats(media):
    with pytest.raises(protocol.ProtocolError):
        protocol.parse_agent_event(play(b"x", **media))


def test_parse_checkpoint_and_clear():
    raw = json.dumps({"event": "checkpoint", "streamId": "s", "name": "turn-2"})
    assert protocol.parse_agent_event(raw) == protocol.Checkpoint("turn-2")
    raw = json.dumps({"event": "clearAudio", "streamId": "s"})
    assert protocol.parse_agent_event(raw) == protocol.ClearAudio()


def test_unknown_events_are_kept():
    event = protocol.parse_agent_event(json.dumps({"event": "mark", "x": 1}))
    assert isinstance(event, protocol.Unknown)
    assert event.event == "mark"


@pytest.mark.parametrize(
    "raw",
    [
        "not json",
        json.dumps([1, 2]),
        json.dumps({"no": "event"}),
        json.dumps({"event": "playAudio"}),
        json.dumps({"event": "playAudio", "media": {"payload": "%%%"}}),
        json.dumps({"event": "checkpoint"}),
    ],
)
def test_malformed_frames_raise(raw):
    with pytest.raises(protocol.ProtocolError):
        protocol.parse_agent_event(raw)
