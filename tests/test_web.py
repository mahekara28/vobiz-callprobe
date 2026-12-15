import json

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from callprobe import __version__
from callprobe.gradium.client import GradiumConfig
from callprobe.gradium.voices import Voice
from callprobe.settings import Missing, Settings
from callprobe.vobiz import VobizConfig, VobizError
from callprobe.web.server import create_app

READY = Settings(
    gradium=GradiumConfig("g-key"),
    vobiz=VobizConfig("MA_X", "tok", "+918000000000"),
    brain="gemini",
    public_url="https://pub.example",
)
BODY = {"to": "+91 98765 43210", "language": "hi", "agent": "restaurant"}


class FakeCall:
    def __init__(self, room):
        self.room = room

    async def run(self):
        self.room.publish({"type": "answered"})
        self.room.publish({"type": "agent", "turn": 1, "text": "नमस्ते", "total_ms": 900})


@pytest.fixture
def dialed():
    return []


@pytest.fixture
def client(dialed):
    async def dial(config, to, answer_url, hangup_url):
        dialed.append((to, answer_url, hangup_url))
        return "req-1"

    async def voice_for(code):
        return Voice(f"voice-{code}", "Brittany", code, ("gender=female",))

    app = create_app(
        READY, dial=dial, make_call=lambda room, ws, s: FakeCall(room), voice_for=voice_for
    )
    return TestClient(app)


def events(client, call_id):
    with client.stream("GET", f"/api/calls/{call_id}/events") as response:
        body = "".join(response.iter_text())
    return [json.loads(line[6:]) for line in body.splitlines() if line.startswith("data: ")]


def test_page_and_assets_are_served(client):
    page = client.get("/")
    assert page.status_code == 200
    assert f"/static/app.js?v={__version__}" in page.text
    assert client.get("/static/app.css").status_code == 200


def test_setup_lists_languages_and_agents(client):
    setup = client.get("/api/setup").json()
    assert setup["ready"] is True
    assert setup["missing"] == []
    assert len(setup["languages"]) == 15
    assert {"code": "hi", "name": "Hindi", "native": "हिन्दी"} in setup["languages"]
    assert [a["id"] for a in setup["agents"]] == ["restaurant", "clinic", "delivery"]
    assert setup["brain"] == "gemini"


def test_not_ready_explains_what_is_missing():
    settings = Settings(problems=(Missing("PUBLIC_URL", "run with --tunnel"),))
    client = TestClient(create_app(settings))
    setup = client.get("/api/setup").json()
    assert setup["ready"] is False
    assert setup["missing"] == [{"name": "PUBLIC_URL", "how": "run with --tunnel"}]
    response = client.post("/api/calls", json=BODY)
    assert response.status_code == 503
    assert "PUBLIC_URL" in response.json()["detail"]


def test_a_whole_call(client, dialed):
    call_id = client.post("/api/calls", json=BODY).json()["id"]
    assert dialed == [
        (
            "+919876543210",
            f"https://pub.example/vobiz/answer/{call_id}",
            f"https://pub.example/vobiz/hangup/{call_id}",
        )
    ]

    xml = client.post(f"/vobiz/answer/{call_id}").text
    assert f"wss://pub.example/vobiz/media/{call_id}</Stream>" in xml

    with client.websocket_connect(f"/vobiz/media/{call_id}"):
        pass  # FakeCall runs and returns, as when the caller hangs up

    client.post(f"/vobiz/hangup/{call_id}", content="Duration=42&HangupCause=NORMAL_CLEARING")
    seen = events(client, call_id)
    assert [e["type"] for e in seen] == ["dialing", "answered", "agent", "ended"]
    assert seen[0]["language"] == "hi"
    assert seen[-1]["cause"] == "completed"  # the stream ended first; the hangup came after


def test_hangup_before_answer_reports_the_cause(client):
    call_id = client.post("/api/calls", json=BODY).json()["id"]
    client.post(f"/vobiz/hangup/{call_id}", content="Duration=0&HangupCause=USER_BUSY")
    assert events(client, call_id)[-1] == {"type": "ended", "cause": "USER_BUSY", "duration_s": 0}
    # the line is free again
    assert client.post("/api/calls", json=BODY).status_code == 200


def test_one_call_at_a_time(client):
    assert client.post("/api/calls", json=BODY).status_code == 200
    second = client.post("/api/calls", json=BODY)
    assert second.status_code == 409


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"to": "hello"}, "country code"),
        ({"language": "ta"}, "Gradium supports"),
        ({"agent": "pizza"}, "unknown agent"),
        ({"agent": "custom", "instructions": " "}, "write what"),
    ],
)
def test_bad_requests_say_what_to_fix(client, change, message):
    response = client.post("/api/calls", json={**BODY, **change})
    assert response.status_code == 400
    assert message in response.json()["detail"]


def test_vobiz_refusal_is_shown_and_frees_the_line():
    async def dial(*args):
        raise VobizError("Vobiz refused the call (HTTP 402): low balance")

    async def voice_for(code):
        return Voice("v", "", code)

    client = TestClient(create_app(READY, dial=dial, voice_for=voice_for))
    response = client.post("/api/calls", json=BODY)
    assert response.status_code == 502
    assert "402" in response.json()["detail"]
    assert client.post("/api/calls", json=BODY).status_code == 502  # not 409


def test_unknown_call_hangs_up_and_refuses_the_stream(client):
    assert "<Hangup/>" in client.post("/vobiz/answer/nope").text
    with pytest.raises(WebSocketDisconnect), client.websocket_connect("/vobiz/media/nope"):
        pass


def test_a_stream_can_be_opened_only_once(client):
    call_id = client.post("/api/calls", json=BODY).json()["id"]
    with client.websocket_connect(f"/vobiz/media/{call_id}"):
        pass
    with pytest.raises(WebSocketDisconnect), client.websocket_connect(f"/vobiz/media/{call_id}"):
        pass


def test_through_the_tunnel_only_vobiz_paths_answer(client):
    proxied = {"cf-ray": "abc", "x-forwarded-for": "1.2.3.4"}
    assert client.get("/", headers=proxied).status_code == 404
    assert client.get("/api/setup", headers=proxied).status_code == 404
    assert client.post("/api/calls", json=BODY, headers=proxied).status_code == 404
    assert client.post("/vobiz/answer/nope", headers=proxied).status_code == 200


def test_a_dropped_tunnel_is_reported_before_dialing(dialed):
    async def down(url):
        return False

    async def dial(*args):
        dialed.append(args)
        return "req"

    client = TestClient(create_app(READY, dial=dial, public_check=down))
    response = client.post("/api/calls", json=BODY)
    assert response.status_code == 503
    assert "tunnel" in response.json()["detail"]
    assert dialed == []


def test_the_call_prompt_follows_the_voice_gender():
    rooms = []

    class Capture(FakeCall):
        def __init__(self, room):
            super().__init__(room)
            rooms.append(room)

    async def dial(*args):
        return "req"

    async def voice_for(code):
        return Voice("v-hi", "Brittany", code, ("gender=female",))

    app = create_app(
        READY, dial=dial, make_call=lambda room, ws, s: Capture(room), voice_for=voice_for
    )
    local = TestClient(app)
    call_id = local.post("/api/calls", json=BODY).json()["id"]
    with local.websocket_connect(f"/vobiz/media/{call_id}"):
        pass
    (room,) = rooms
    assert room.voice_id == "v-hi"
    assert "मैं कर सकती हूँ" in room.system
