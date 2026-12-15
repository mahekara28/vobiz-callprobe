import json

import httpx
import pytest

from callprobe.vobiz import VobizConfig, VobizError, normalize_number, place_call, stream_document

CONFIG = VobizConfig("MA_TEST", "secret-token", "+918000000000")


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("+91 98765 43210", "+919876543210"),
        ("+1 (415) 555-0100", "+14155550100"),
        ("0044 20 7946 0958", "+442079460958"),
        ("919876543210", "+919876543210"),
    ],
)
def test_normalize_number_accepts_common_formats(raw, expected):
    assert normalize_number(raw) == expected


@pytest.mark.parametrize("raw", ["", "12345", "+0 123 456 789", "call me", "+91 98765 4321O"])
def test_normalize_number_rejects_non_numbers(raw):
    with pytest.raises(VobizError, match="country code"):
        normalize_number(raw)


async def test_place_call_sends_the_documented_request():
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(201, json={"message": "call fired", "request_uuid": "req-1"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        request_id = await place_call(
            CONFIG,
            "+91 98765 43210",
            "https://example.test/vobiz/answer/abc",
            "https://example.test/vobiz/hangup/abc",
            client=client,
        )

    assert request_id == "req-1"
    (request,) = seen
    assert str(request.url) == "https://api.vobiz.ai/api/v1/Account/MA_TEST/Call/"
    assert request.headers["X-Auth-ID"] == "MA_TEST"
    assert request.headers["X-Auth-Token"] == "secret-token"
    assert json.loads(request.content) == {
        "from": "+918000000000",
        "to": "+919876543210",
        "answer_url": "https://example.test/vobiz/answer/abc",
        "answer_method": "POST",
        "hangup_url": "https://example.test/vobiz/hangup/abc",
        "hangup_method": "POST",
    }


@pytest.mark.parametrize(
    ("status", "hint"), [(401, "VOBIZ_AUTH_TOKEN"), (402, "balance"), (500, "HTTP 500")]
)
async def test_place_call_explains_refusals(status, hint):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(status, json={"error": "nope"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(VobizError, match=hint) as info:
            await place_call(CONFIG, "+919876543210", "https://a", "https://h", client=client)
    assert "secret-token" not in str(info.value)


def test_stream_document_points_vobiz_at_the_socket():
    xml = stream_document("wss://abc.trycloudflare.com/vobiz/media/x?a=1&b=2")
    assert 'bidirectional="true"' in xml
    assert 'keepCallAlive="true"' in xml
    assert "audio/x-mulaw;rate=8000" in xml
    assert "wss://abc.trycloudflare.com/vobiz/media/x?a=1&amp;b=2</Stream>" in xml


def test_config_from_env_needs_all_three(monkeypatch):
    for name in ("VOBIZ_AUTH_ID", "VOBIZ_AUTH_TOKEN", "VOBIZ_FROM_NUMBER"):
        monkeypatch.delenv(name, raising=False)
    assert VobizConfig.from_env() is None
    monkeypatch.setenv("VOBIZ_AUTH_ID", "MA_X")
    monkeypatch.setenv("VOBIZ_AUTH_TOKEN", "tok")
    assert VobizConfig.from_env() is None
    monkeypatch.setenv("VOBIZ_FROM_NUMBER", "+91 80000 00000")
    config = VobizConfig.from_env()
    assert config is not None
    assert config.from_number == "+918000000000"
    assert "tok" not in repr(config)
