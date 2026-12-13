import dataclasses

import pytest

from callprobe.gradium import GradiumConfig, GradiumError, synthesize
from tests.fakes.sound import speech_for


async def test_synthesize_sends_telephony_setup(fake_gradium):
    audio = await synthesize("Hello there.", "voice-1", fake_gradium.config)
    assert audio == speech_for("Hello there.")
    (request,) = fake_gradium.tts_requests
    assert request["voice_id"] == "voice-1"
    assert request["output_format"] == "ulaw_8000"
    assert request["model_name"] == "default"
    assert request["text"] == "Hello there."


async def test_synthesize_reports_gradium_errors(fake_gradium):
    fake_gradium.fail_voices.add("nope")
    with pytest.raises(GradiumError, match=r"unknown voice \[1008\]"):
        await synthesize("Hi", "nope", fake_gradium.config)


async def test_synthesize_rejects_bad_key(fake_gradium):
    config = dataclasses.replace(fake_gradium.config, api_key="wrong")
    with pytest.raises(GradiumError, match=r"HTTP 401.*GRADIUM_API_KEY"):
        await synthesize("Hi", "v", config)


async def test_synthesize_unreachable_host():
    config = GradiumConfig(api_key="k", host="127.0.0.1:9", secure=False, timeout_s=2)
    with pytest.raises(GradiumError, match="could not reach"):
        await synthesize("Hi", "v", config)


async def test_synthesize_rejects_empty_text(fake_gradium):
    with pytest.raises(ValueError, match="nothing to synthesize"):
        await synthesize("   ", "v", fake_gradium.config)


def test_config_from_env(monkeypatch):
    monkeypatch.setenv("GRADIUM_API_KEY", " secret ")
    monkeypatch.setenv("GRADIUM_HOST", "eu.api.gradium.ai")
    config = GradiumConfig.from_env()
    assert config.api_key == "secret"
    assert config.ws_url("/x") == "wss://eu.api.gradium.ai/x"
    assert "secret" not in repr(config)


def test_config_from_env_requires_key(monkeypatch):
    monkeypatch.delenv("GRADIUM_API_KEY", raising=False)
    with pytest.raises(GradiumError, match="GRADIUM_API_KEY is not set"):
        GradiumConfig.from_env()
