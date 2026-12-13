"""The Vobiz bidirectional ``<Stream>`` protocol, from the side of Vobiz.

callprobe stands in for Vobiz, so it sends what Vobiz sends and parses what an agent sends back.

Vobiz to agent (JSON text frames on the media WebSocket):

``start``
    ``{"event": "start", "start": {"streamId", "callId", "mediaFormat"}}``, once.
``media``
    ``{"event": "media", "media": {"payload": <base64 mu-law>}}``, every 20 ms.
``playedStream``
    ``{"event": "playedStream", "name": <checkpoint name>}``, when audio up to a checkpoint has
    played to the caller.
``clearedAudio``
    ``{"event": "clearedAudio"}``, after a ``clearAudio`` has dropped queued audio.

Agent to Vobiz:

``playAudio``
    ``{"event": "playAudio", "media": {"contentType", "sampleRate", "payload"}}``.
``checkpoint``
    ``{"event": "checkpoint", "streamId", "name"}``: tell me when audio so far has played.
``clearAudio``
    ``{"event": "clearAudio", "streamId"}``: drop everything not yet played (barge-in).

Vobiz ends a call by closing the socket; there is no inbound ``stop`` event.
"""

from __future__ import annotations

import base64
import json
from dataclasses import dataclass
from typing import Any

MULAW_CONTENT_TYPE = "audio/x-mulaw"


class ProtocolError(ValueError):
    """The agent sent something that is not a valid stream message."""


# ---- messages callprobe sends (as Vobiz) ---------------------------------------------------


def start_event(stream_id: str, call_id: str) -> str:
    return json.dumps(
        {
            "event": "start",
            "start": {
                "streamId": stream_id,
                "callId": call_id,
                "mediaFormat": {"encoding": MULAW_CONTENT_TYPE, "sampleRate": 8000},
            },
        }
    )


def media_event(frame: bytes) -> str:
    return json.dumps({"event": "media", "media": {"payload": base64.b64encode(frame).decode()}})


def played_stream_event(name: str) -> str:
    return json.dumps({"event": "playedStream", "name": name})


def cleared_audio_event() -> str:
    return json.dumps({"event": "clearedAudio"})


# ---- messages an agent sends ---------------------------------------------------------------


@dataclass(frozen=True)
class PlayAudio:
    audio: bytes


@dataclass(frozen=True)
class Checkpoint:
    name: str


@dataclass(frozen=True)
class ClearAudio:
    pass


@dataclass(frozen=True)
class Unknown:
    event: str
    raw: dict[str, Any]


AgentEvent = PlayAudio | Checkpoint | ClearAudio | Unknown


def parse_agent_event(raw: str | bytes) -> AgentEvent:
    """Parse one frame from the agent. Unknown events are returned, not rejected."""
    try:
        msg = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ProtocolError(f"agent sent non-JSON frame: {raw[:80]!r}") from exc
    if not isinstance(msg, dict) or not isinstance(msg.get("event"), str):
        raise ProtocolError(f"agent frame has no event field: {msg!r:.80}")
    event = msg["event"]
    if event == "playAudio":
        media = msg.get("media")
        if not isinstance(media, dict) or "payload" not in media:
            raise ProtocolError("playAudio without media.payload")
        content_type = media.get("contentType", MULAW_CONTENT_TYPE)
        if content_type != MULAW_CONTENT_TYPE:
            raise ProtocolError(f"playAudio contentType {content_type!r}; only mu-law is supported")
        rate = media.get("sampleRate", 8000)
        if int(rate) != 8000:
            raise ProtocolError(f"playAudio sampleRate {rate}; only 8000 is supported")
        try:
            return PlayAudio(base64.b64decode(media["payload"], validate=True))
        except (ValueError, TypeError) as exc:
            raise ProtocolError("playAudio payload is not valid base64") from exc
    if event == "checkpoint":
        name = msg.get("name")
        if not isinstance(name, str):
            raise ProtocolError("checkpoint without a name")
        return Checkpoint(name)
    if event == "clearAudio":
        return ClearAudio()
    return Unknown(event, msg)
