"""What the voice agent does on the call: three ready-made jobs, or your own instructions.

Each preset is a small, checkable task with names, numbers and a read-back, the things phone
agents most often get wrong in a language other than English.
"""

from __future__ import annotations

from dataclasses import dataclass

from callprobe.languages import Language

CUSTOM = "custom"
MAX_CUSTOM_CHARS = 800


class AgentError(ValueError):
    """The agent choice or the custom instructions cannot be used."""


@dataclass(frozen=True)
class Agent:
    id: str
    title: str
    blurb: str
    instructions: str


AGENTS: tuple[Agent, ...] = (
    Agent(
        "restaurant",
        "Book a table",
        "The host at Saffron House takes your reservation.",
        "You are the host at Saffron House, a restaurant. Take a table booking: the caller's "
        "name, how many people, the date and the time. When you have all four, confirm them "
        "back in one sentence.",
    ),
    Agent(
        "clinic",
        "See a doctor",
        "The receptionist at Lakeside Clinic books your visit.",
        "You are the receptionist at Lakeside Clinic. Book an appointment: the patient's name, "
        "the reason for the visit in a few words, and a day and time. If the caller has no "
        "preference, offer two free slots. Confirm the booking back at the end.",
    ),
    Agent(
        "delivery",
        "Track an order",
        "QuickCart support finds your late grocery order.",
        "You are a support agent for QuickCart, an online grocery store. The caller's order is "
        "late. Ask for the order number and read it back digit by digit to confirm it. Then "
        "tell them it is out for delivery and will arrive within forty minutes.",
    ),
)


def instructions_for(agent_id: str, custom: str = "") -> str:
    """The job description for ``agent_id``, or the caller's own text for ``custom``."""
    if agent_id == CUSTOM:
        text = " ".join(custom.split())
        if not text:
            raise AgentError("write what the agent should do, or pick one of the ready-made jobs")
        if len(text) > MAX_CUSTOM_CHARS:
            raise AgentError(f"keep the instructions under {MAX_CUSTOM_CHARS} characters")
        return text
    for agent in AGENTS:
        if agent.id == agent_id:
            return agent.instructions
    known = ", ".join([a.id for a in AGENTS] + [CUSTOM])
    raise AgentError(f"unknown agent {agent_id!r}; choose one of {known}")


def system_prompt(instructions: str, language: Language) -> str:
    """The system prompt for one call: the job, plus the rules of speaking on a phone line."""
    lang = language.name
    if language.native != language.name:
        lang += f" ({language.native})"
    return (
        "You are a voice agent on a live phone call.\n\n"
        f"Your job: {instructions}\n\n"
        "How to speak:\n"
        f"- Speak only {lang}. If the caller uses another language, answer in {language.name}.\n"
        "- A text-to-speech voice reads out everything you write. Write plain spoken "
        "sentences: no lists, markdown, emoji or symbols.\n"
        "- Keep each reply to one or two short sentences, then let the caller speak.\n"
        f"- Say numbers, dates and times the way a person says them in {language.name}.\n"
        "- The caller's words come from speech recognition and may contain mistakes. If "
        "something important is unclear, ask again.\n"
        '- The message "[call connected]" means the caller just picked up: greet them and say '
        "who you are in one sentence.\n"
        "- If the caller says goodbye, say a short goodbye."
    )
