from types import SimpleNamespace

import pytest

from callprobe import languages
from callprobe.agents import AGENTS, CUSTOM, AgentError, instructions_for, system_prompt
from callprobe.brain import FALLBACK_BETA, BrainError, ClaudeBrain


def test_every_preset_has_instructions():
    assert {a.id for a in AGENTS} == {"restaurant", "clinic", "delivery"}
    for agent in AGENTS:
        assert instructions_for(agent.id) == agent.instructions


def test_custom_instructions_are_trimmed_and_bounded():
    assert instructions_for(CUSTOM, "  Sell   a gym\nmembership ") == "Sell a gym membership"
    with pytest.raises(AgentError, match="write what"):
        instructions_for(CUSTOM, "   ")
    with pytest.raises(AgentError, match="under 800"):
        instructions_for(CUSTOM, "x" * 801)


def test_unknown_agent_lists_the_choices():
    with pytest.raises(AgentError, match="restaurant, clinic, delivery, custom"):
        instructions_for("pizza")


def test_a_female_voice_speaks_of_itself_in_feminine_hindi():
    prompt = system_prompt("Book a table.", languages.get("hi"), "female")
    assert "You speak with a female voice" in prompt
    assert "मैं कर सकती हूँ" in prompt
    assert "Never use the masculine forms (मैं बता रहा हूँ" in prompt


def test_a_male_voice_gets_the_masculine_forms():
    prompt = system_prompt("Book a table.", languages.get("es"), "male")
    assert "estoy seguro" in prompt.split("Never use")[0]
    assert "Never use the feminine forms (estoy encantada" in prompt


def test_english_gets_the_rule_without_example_phrases():
    prompt = system_prompt("x", languages.get("en"), "female")
    assert "You speak with a female voice" in prompt
    assert "say it like this" not in prompt


def test_unknown_voice_gender_adds_no_voice_rule():
    prompt = system_prompt("x", languages.get("hi"), "")
    assert "You speak with a" not in prompt
    assert "Never guess it from their name or voice" in prompt  # the caller rule is always on


def test_system_prompt_pins_the_language_and_phone_style():
    prompt = system_prompt("Book a table.", languages.get("hi"))
    assert "Your job: Book a table." in prompt
    assert "Speak only Hindi (हिन्दी)" in prompt
    assert "[call connected]" in prompt
    assert "no lists, markdown" in prompt
    assert "Speak only English." in system_prompt("x", languages.get("en"))


class FakeStream:
    def __init__(self, pieces, stop_reason):
        self.pieces, self.stop_reason = pieces, stop_reason

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    @property
    def text_stream(self):
        async def gen():
            for piece in self.pieces:
                yield piece

        return gen()

    async def get_final_message(self):
        return SimpleNamespace(stop_reason=self.stop_reason)


class FakeClient:
    def __init__(self, pieces=("Hello", " there."), stop_reason="end_turn", error=None):
        self.calls = []
        self.pieces, self.stop_reason, self.error = pieces, stop_reason, error
        self.beta = SimpleNamespace(messages=SimpleNamespace(stream=self.stream))

    def stream(self, **kwargs):
        self.calls.append(kwargs)
        if self.error:
            raise self.error
        return FakeStream(self.pieces, self.stop_reason)


async def test_brain_streams_with_low_effort_and_fallbacks(monkeypatch):
    monkeypatch.delenv("CALLPROBE_MODEL", raising=False)
    client = FakeClient()
    brain = ClaudeBrain("be brief", client=client)
    messages = [{"role": "user", "content": "[call connected]"}]
    assert [p async for p in brain.reply(messages)] == ["Hello", " there."]
    (call,) = client.calls
    assert call["model"] == "claude-opus-5-5"
    assert call["system"] == "be brief"
    assert call["messages"] == messages
    assert call["output_config"] == {"effort": "low"}
    assert call["betas"] == [FALLBACK_BETA]
    assert call["fallbacks"] == "default"


async def test_model_can_be_overridden(monkeypatch):
    monkeypatch.setenv("CALLPROBE_MODEL", "claude-haiku-5-5")
    client = FakeClient()
    async for _ in ClaudeBrain("s", client=client).reply([]):
        pass
    assert client.calls[0]["model"] == "claude-haiku-5-5"


async def test_refusal_and_errors_become_brain_errors():
    with pytest.raises(BrainError, match="declined"):
        async for _ in ClaudeBrain("s", client=FakeClient(stop_reason="refusal")).reply([]):
            pass
    with pytest.raises(BrainError, match="boom"):
        async for _ in ClaudeBrain("s", client=FakeClient(error=RuntimeError("boom"))).reply([]):
            pass
