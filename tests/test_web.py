import struct
import time

import pytest
from fastapi.testclient import TestClient

from callprobe import audio
from callprobe.checks.base import CheckResult, Status
from callprobe.results import CaseResult, RunResult, save
from callprobe.web.server import create_app


@pytest.fixture
def out_dir(tmp_path):
    run = RunResult(
        id="20261213-120000",
        started_at="2026-12-13T12:00:00+00:00",
        target="demo agent (simulated)",
        demo=True,
        cases=[
            CaseResult(
                "order-readback",
                "ar",
                "demo-ar",
                Status.FAIL,
                checks=[CheckResult("readback", Status.FAIL, "expected 48213; agent said 48218")],
                audio={"agent-1": "order-readback/ar/agent-1.wav"},
            )
        ],
    )
    run_dir = tmp_path / run.id
    save(run, run_dir)
    audio.write_wav(run_dir / "order-readback/ar/agent-1.wav", audio.silence(100))
    return tmp_path


@pytest.fixture
def client(out_dir):
    with TestClient(create_app(out_dir)) as c:
        yield c


def test_index_and_static(client):
    page = client.get("/")
    assert page.status_code == 200 and "callprobe" in page.text
    assert "__VERSION__" not in page.text  # asset URLs are versioned
    js = client.get("/static/app.js")
    assert js.status_code == 200 and "/api/events" in js.text
    assert "--vz-primary: #e83c00" in client.get("/static/app.css").text


def test_meta(client, monkeypatch):
    monkeypatch.delenv("GRADIUM_API_KEY", raising=False)
    meta = client.get("/api/meta").json()
    assert len(meta["languages"]) == 15
    assert {s["id"] for s in meta["scenarios"]} == {"appointment", "barge-in", "order-readback"}
    assert meta["demo_languages"] == ["en", "hi", "ar", "ja", "es"]
    assert meta["live_available"] is False
    assert meta["checks"][0] == "language"


def test_runs_list_and_detail(client):
    (run,) = client.get("/api/runs").json()
    assert run["id"] == "20261213-120000"
    assert run["summary"]["fail"] == 1 and run["demo"] is True
    detail = client.get("/api/runs/20261213-120000").json()
    assert detail["cases"][0]["checks"][0]["detail"].endswith("48218")
    assert client.get("/api/runs/nope").status_code == 404
    assert client.get("/api/runs/..%2F..%2Fetc").status_code == 404


def test_audio_is_transcoded_to_pcm(client):
    res = client.get("/api/runs/20261213-120000/audio/order-readback/ar/agent-1.wav")
    assert res.status_code == 200
    assert res.headers["content-type"] == "audio/wav"
    fmt_tag, channels, rate, _, _, bits = struct.unpack("<HHIIHH", res.content[20:36])
    assert (fmt_tag, channels, rate, bits) == (1, 1, 8000, 16)


@pytest.mark.parametrize(
    "path",
    ["../../results.json", "order-readback/ar/missing.wav", "results.json"],
)
def test_audio_rejects_paths_outside_or_non_wav(client, path):
    assert client.get(f"/api/runs/20261213-120000/audio/{path}").status_code == 404


def test_start_run_validation(client, monkeypatch):
    monkeypatch.delenv("GRADIUM_API_KEY", raising=False)
    bad = [
        ({"mode": "demo", "languages": ["fi"]}, 422),
        ({"mode": "demo", "languages": ["xx"]}, 422),
        ({"mode": "demo", "languages": []}, 422),
        ({"mode": "live", "languages": ["en"]}, 422),  # no target
        ({"mode": "live", "languages": ["en"], "target": "ws://x"}, 422),  # no Gradium key
        ({"mode": "nope", "languages": ["en"]}, 422),
    ]
    for body, code in bad:
        assert client.post("/api/runs", json=body).status_code == code, body


def test_demo_run_streams_events_and_saves_results(client):
    with client.websocket_connect("/api/events") as ws:
        res = client.post(
            "/api/runs",
            json={"mode": "demo", "languages": ["en"], "scenarios": ["order-readback"]},
        )
        assert res.status_code == 202
        run_id = res.json()["run_id"]
        assert (
            client.post("/api/runs", json={"mode": "demo", "languages": ["en"]}).status_code == 409
        )  # one run at a time
        kinds = []
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline:
            event = ws.receive_json()
            assert event["run_id"] == run_id
            kinds.append(event["type"])
            if event["type"] in ("run_finished", "run_failed"):
                break
    assert kinds[0] == "run_started" and kinds[-1] == "run_finished"
    assert "case_phase" in kinds and "case_finished" in kinds
    detail = client.get(f"/api/runs/{run_id}").json()
    assert detail["demo"] is True and detail["cases"][0]["status"] == "pass"
