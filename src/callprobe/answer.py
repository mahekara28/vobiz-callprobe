"""Find an agent's media socket the way Vobiz does: by calling its answer URL.

When a call comes in, Vobiz POSTs to the number's answer URL and executes the VobizXML it gets
back. A streaming agent answers with a ``<Stream>`` element whose text is the WebSocket URL::

    <Response>
      <Stream bidirectional="true" audioTrack="inbound" keepCallAlive="true"
              contentType="audio/x-mulaw;rate=8000">wss://agent.example.com/media/secret</Stream>
    </Response>
"""

from __future__ import annotations

import uuid
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from urllib.parse import urlsplit, urlunsplit

import httpx


class AnswerError(RuntimeError):
    """The answer URL did not return a usable bidirectional ``<Stream>``."""


@dataclass(frozen=True)
class StreamSpec:
    url: str
    bidirectional: bool
    content_type: str


def parse_answer_xml(xml: str) -> StreamSpec:
    try:
        root = ET.fromstring(xml.strip())
    except ET.ParseError as exc:
        raise AnswerError(f"answer URL did not return XML: {exc}") from exc
    if root.tag != "Response":
        raise AnswerError(f"expected <Response>, got <{root.tag}>")
    stream = root.find("Stream")
    if stream is None:
        found = ", ".join(f"<{child.tag}>" for child in root) or "nothing"
        raise AnswerError(f"answer has no <Stream> element (found {found})")
    url = (stream.text or "").strip()
    if not url.startswith(("ws://", "wss://")):
        raise AnswerError(f"<Stream> URL must be ws:// or wss://, got {url!r}")
    bidirectional = stream.get("bidirectional", "false").lower() == "true"
    if not bidirectional:
        raise AnswerError('<Stream> is not bidirectional="true", so the agent cannot speak')
    content_type = stream.get("contentType", "audio/x-mulaw;rate=8000")
    if not content_type.startswith("audio/x-mulaw"):
        raise AnswerError(f"<Stream> contentType {content_type!r}; callprobe speaks mu-law 8 kHz")
    return StreamSpec(url=url, bidirectional=bidirectional, content_type=content_type)


def route_to_answer_host(stream_url: str, answer_url: str) -> str:
    """Point the stream URL at the host that served the answer.

    Agents advertise their public (tunnel) hostname in ``<Stream>``. When callprobe runs next to
    the agent it is quicker and cheaper to skip the tunnel: keep the path, use the answer host.
    """
    answer = urlsplit(answer_url)
    stream = urlsplit(stream_url)
    scheme = "wss" if answer.scheme == "https" else "ws"
    return urlunsplit((scheme, answer.netloc, stream.path, stream.query, ""))


async def resolve_stream(
    answer_url: str,
    *,
    caller: str = "+910000000000",
    callee: str = "+910000000001",
    via_answer_host: bool = False,
    client: httpx.AsyncClient | None = None,
    timeout_s: float = 10.0,
) -> StreamSpec:
    """POST to the answer URL with Vobiz-style form fields and return its ``<Stream>``."""
    form = {
        "CallUUID": str(uuid.uuid4()),
        "From": caller,
        "To": callee,
        "Direction": "inbound",
        "CallStatus": "in-progress",
    }
    owns_client = client is None
    http = client or httpx.AsyncClient(timeout=timeout_s)
    try:
        response = await http.post(answer_url, data=form)
    except httpx.HTTPError as exc:
        raise AnswerError(f"could not reach answer URL {answer_url}: {exc}") from exc
    finally:
        if owns_client:
            await http.aclose()
    if response.status_code != 200:
        raise AnswerError(f"answer URL returned HTTP {response.status_code}")
    spec = parse_answer_xml(response.text)
    if via_answer_host:
        spec = StreamSpec(
            url=route_to_answer_host(spec.url, answer_url),
            bidirectional=spec.bidirectional,
            content_type=spec.content_type,
        )
    return spec
