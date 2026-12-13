import json
from types import SimpleNamespace

import pytest

from callprobe.checks.base import Status
from callprobe.checks.task import AnthropicJudge, TaskCheck, Verdict
from tests.checks_helpers import SPEECH, context, recording


class StubJudge:
    def __init__(self, passed: bool) -> None:
        self.passed = passed
        self.seen: list = []

    async def judge(self, goal, conversation):
        self.seen.append((goal, conversation))
        return Verdict(self.passed, "stub reason")


def two_turn_ctx(**texts):
    rec = recording([(1.0, 2.0, False), (4.0, 5.0, False)], [(0.1, SPEECH), (2.5, SPEECH)])
    return context(rec, **texts)


async def test_task_skips_without_judge():
    result = await TaskCheck(None).run(two_turn_ctx(t0="hi"))
    assert result.status is Status.SKIP


async def test_task_builds_conversation_in_order():
    judge = StubJudge(True)
    ctx = two_turn_ctx(greeting="Hello!", t0="Your order is 48213.")
    result = await TaskCheck(judge).run(ctx)
    assert result.status is Status.PASS
    assert result.detail == "stub reason"
    goal, conversation = judge.seen[0]
    assert goal == "The agent reads back 48213."
    assert conversation == [
        ("agent", "Hello!"),
        ("caller", "turn 0"),
        ("agent", "Your order is 48213."),
        ("caller", "turn 1"),
        ("agent", "(no reply)"),
    ]


async def test_task_fails_when_agent_silent_without_calling_judge():
    judge = StubJudge(True)
    result = await TaskCheck(judge).run(two_turn_ctx())
    assert result.status is Status.FAIL
    assert judge.seen == []


class FakeMessages:
    def __init__(self, response):
        self.response = response
        self.kwargs = None

    async def create(self, **kwargs):
        self.kwargs = kwargs
        return self.response


def fake_client(response):
    messages = FakeMessages(response)
    return SimpleNamespace(beta=SimpleNamespace(messages=messages)), messages


def message(stop_reason="end_turn", payload=None):
    blocks = [SimpleNamespace(type="thinking", thinking="")]
    if payload is not None:
        blocks.append(SimpleNamespace(type="text", text=json.dumps(payload)))
    return SimpleNamespace(stop_reason=stop_reason, content=blocks)


async def test_anthropic_judge_requests_structured_verdict():
    client, messages = fake_client(message(payload={"passed": False, "reason": "wrong digits"}))
    verdict = await AnthropicJudge(model="claude-opus-5-5", client=client).judge(
        "goal", [("caller", "hi"), ("agent", "hello")]
    )
    assert verdict == Verdict(False, "wrong digits")
    sent = messages.kwargs
    assert sent["model"] == "claude-opus-5-5"
    assert sent["output_config"]["format"]["type"] == "json_schema"
    assert sent["output_config"]["format"]["schema"]["required"] == ["passed", "reason"]
    assert sent["fallbacks"] == "default"
    assert "CALLER: hi\nAGENT: hello" in sent["messages"][0]["content"]


async def test_anthropic_judge_raises_on_refusal_and_missing_text():
    client, _ = fake_client(message(stop_reason="refusal"))
    with pytest.raises(RuntimeError, match="declined"):
        await AnthropicJudge(client=client).judge("g", [])
    client, _ = fake_client(message(stop_reason="max_tokens"))
    with pytest.raises(RuntimeError, match="no verdict"):
        await AnthropicJudge(client=client).judge("g", [])


def test_from_env_without_credentials(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_AUTH_TOKEN", raising=False)
    assert AnthropicJudge.from_env() is None


def test_model_from_env(monkeypatch):
    monkeypatch.setenv("CALLPROBE_JUDGE_MODEL", "claude-sonnet-5-5")
    assert AnthropicJudge(client=object()).model == "claude-sonnet-5-5"
