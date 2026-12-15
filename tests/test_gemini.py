import json

import httpx
import pytest

from callprobe import brain
from callprobe.brain import BrainError
from callprobe.gemini import GeminiBrain, pieces, request_body

HISTORY = [
    {"role": "user", "content": "[call connected]"},
    {"role": "assistant", "content": "Hello, Saffron House."},
    {"role": "user", "content": "A table for two."},
]


def sse(*events: dict) -> bytes:
    return b"".join(f"data: {json.dumps(e)}\r\n\r\n".encode() for e in events)


def text_event(text: str) -> dict:
    return {"candidates": [{"content": {"role": "model", "parts": [{"text": text}]}}]}


def gemini(handler, model="gemini-2.5-flash") -> GeminiBrain:
    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return GeminiBrain("be brief", api_key="g-key", model=model, client=client)


async def test_streams_the_reply_and_maps_roles():
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        body = sse(text_event("Sure, "), text_event("for when?"), {"usageMetadata": {}})
        return httpx.Response(200, content=body, headers={"content-type": "text/event-stream"})

    assert [p async for p in gemini(handler).reply(HISTORY)] == ["Sure, ", "for when?"]
    (request,) = seen
    assert request.url.path.endswith("/models/gemini-2.5-flash:streamGenerateContent")
    assert request.url.params["alt"] == "sse"
    assert request.headers["x-goog-api-key"] == "g-key"
    body = json.loads(request.content)
    assert body["systemInstruction"] == {"parts": [{"text": "be brief"}]}
    assert [c["role"] for c in body["contents"]] == ["user", "model", "user"]
    assert body["generationConfig"]["thinkingConfig"] == {"thinkingBudget": 0}


def test_thinking_is_left_alone_on_other_models():
    assert "thinkingConfig" not in request_body("s", HISTORY, "gemini-3-flash")["generationConfig"]


async def test_http_errors_carry_gemini_message():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(400, json={"error": {"message": "API key not valid."}})

    with pytest.raises(BrainError, match=r"HTTP 400\): API key not valid"):
        async for _ in gemini(handler).reply(HISTORY):
            pass


def test_blocked_and_declined_turns_raise():
    with pytest.raises(BrainError, match="blocked"):
        pieces({"promptFeedback": {"blockReason": "SAFETY"}})
    with pytest.raises(BrainError, match="declined"):
        pieces({"candidates": [{"finishReason": "SAFETY"}]})


def test_thought_parts_are_not_spoken():
    event = {
        "candidates": [
            {"content": {"parts": [{"text": "hmm", "thought": True}, {"text": "Hello"}]}}
        ]
    }
    assert pieces(event) == ["Hello"]


def test_choose_prefers_the_free_brain(monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_AUTH_TOKEN", raising=False)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    assert brain.choose() == ""
    monkeypatch.setenv("ANTHROPIC_API_KEY", "a")
    assert brain.choose() == "claude"
    monkeypatch.setenv("GEMINI_API_KEY", "g")
    assert brain.choose() == "gemini"
    assert isinstance(brain.make("gemini", "s"), GeminiBrain)
