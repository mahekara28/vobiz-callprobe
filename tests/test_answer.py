import httpx
import pytest

from callprobe.answer import AnswerError, parse_answer_xml, resolve_stream, route_to_answer_host

# Exactly what vobiz-ai/Vobiz-Gradium-Voice-Agent returns from /answer.
# ruff: noqa: E501
REFERENCE_XML = """<?xml version="1.0" encoding="UTF-8"?>
<Response>
  <Stream bidirectional="true" audioTrack="inbound" keepCallAlive="true" contentType="audio/x-mulaw;rate=8000">
    wss://agent.example.com/media/abc123
  </Stream>
</Response>
"""


def test_parses_reference_agent_answer():
    spec = parse_answer_xml(REFERENCE_XML)
    assert spec.url == "wss://agent.example.com/media/abc123"
    assert spec.bidirectional is True
    assert spec.content_type == "audio/x-mulaw;rate=8000"


@pytest.mark.parametrize(
    ("xml", "message"),
    [
        ("not xml", "did not return XML"),
        ("<Other/>", "expected <Response>"),
        ("<Response><Speak>Hi</Speak></Response>", "found <Speak>"),
        ('<Response><Stream bidirectional="true">https://x</Stream></Response>', "ws://"),
        ("<Response><Stream>wss://x/media</Stream></Response>", "not bidirectional"),
        (
            '<Response><Stream bidirectional="true" contentType="audio/x-l16;rate=16000">'
            "wss://x/m</Stream></Response>",
            "mu-law",
        ),
    ],
)
def test_rejects_unusable_answers(xml, message):
    with pytest.raises(AnswerError, match=message):
        parse_answer_xml(xml)


def test_route_to_answer_host():
    assert (
        route_to_answer_host(
            "wss://abc.trycloudflare.com/media/s?x=1", "http://127.0.0.1:5050/answer"
        )
        == "ws://127.0.0.1:5050/media/s?x=1"
    )
    assert (
        route_to_answer_host("ws://a/media/s", "https://b.example/answer")
        == "wss://b.example/media/s"
    )


async def test_resolve_stream_posts_vobiz_form():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["method"] = request.method
        seen["body"] = request.content.decode()
        return httpx.Response(200, text=REFERENCE_XML)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        spec = await resolve_stream(
            "http://127.0.0.1:5050/answer", client=client, via_answer_host=True
        )
    assert seen["method"] == "POST"
    assert "CallUUID=" in seen["body"] and "Direction=inbound" in seen["body"]
    assert spec.url == "ws://127.0.0.1:5050/media/abc123"


async def test_resolve_stream_reports_http_errors():
    transport = httpx.MockTransport(lambda request: httpx.Response(500))
    async with httpx.AsyncClient(transport=transport) as client:
        with pytest.raises(AnswerError, match="HTTP 500"):
            await resolve_stream("http://x/answer", client=client)


async def test_resolve_stream_reports_connection_errors():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused")

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(AnswerError, match="could not reach"):
            await resolve_stream("http://x/answer", client=client)
