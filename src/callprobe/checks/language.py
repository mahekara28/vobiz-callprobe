"""Language match: did the agent answer in the caller's language?

Each reply is transcribed by Gradium with ``language: "any"``, so the transcript is not nudged
towards the expected answer. Its language is then identified in two steps that need no model:

1. **Script.** Devanagari is Hindi, Arabic script is Arabic, Hangul is Korean, and kana or kanji
   is Japanese.
2. **Function words** for the Latin-script languages. The most common short words ("the",
   "und", "och", "ikke", ...) separate the 11 Latin-script languages well, even in a short reply.

Replies too short to call are left out rather than guessed.
"""

from __future__ import annotations

import re
import unicodedata

from callprobe.checks.base import CallContext, CheckResult, Status

MIN_WORDS = 3

FUNCTION_WORDS: dict[str, frozenset[str]] = {
    code: frozenset(words.split())
    for code, words in {
        "en": "the and is you to your are for it we can our of this that with have will please"
        " thank what would how",
        "es": "el la de que y es en los las su por para una con puede gracias usted nuestro"
        " está hola cómo muy",
        "fr": "le la les de et est vous pour une nous que avec votre merci je pas bonjour"
        " sont dans",
        "de": "der die das und ist sie ich wir nicht mit für ein eine zu ihr ihre danke bitte"
        " sind gerne",
        "pt": "o os de que é para um uma com não você seu sua obrigado nosso olá está são",
        "it": "il di che è per un una con non sono lei suo grazie nostro siamo della ciao",
        "nl": "de het een en is van ik u wij niet met voor uw dank op zijn graag",
        "fi": "ja on ei se että olen me te kanssa kiitos voin teidän meidän mutta tämä",
        "no": "og er det jeg ikke til med vi deg takk kan på har hva hvordan",
        "sv": "och är det jag inte till med vi dig tack kan på har vad hur",
        "pl": "w nie jest się to na z że do jak pan pani dziękuję mogę czy nasz",
    }.items()
}

_SCRIPT_TO_LANG = {"DEVANAGARI": "hi", "ARABIC": "ar", "HANGUL": "ko"}
_JAPANESE = ("HIRAGANA", "KATAKANA", "CJK")


def _script_counts(text: str) -> dict[str, int]:
    counts: dict[str, int] = {}
    for ch in text:
        if not ch.isalpha():
            continue
        name = unicodedata.name(ch, "")
        if name.startswith(_JAPANESE):
            script = "JAPANESE"
        else:
            script = name.split(" ")[0] if name else "OTHER"
        counts[script] = counts.get(script, 0) + 1
    return counts


def detect(text: str) -> str | None:
    """Best guess at the language code of ``text``, or ``None`` if it is too short to tell."""
    counts = _script_counts(text)
    if not counts:
        return None
    script = max(counts, key=lambda s: counts[s])
    if script == "JAPANESE":
        return "ja" if counts[script] >= 4 else None
    if script in _SCRIPT_TO_LANG:
        return _SCRIPT_TO_LANG[script] if counts[script] >= 4 else None
    if script != "LATIN":
        return None
    words = re.findall(r"[^\W\d_]+", text.lower())
    if len(words) < MIN_WORDS:
        return None
    scores = {code: sum(w in vocab for w in words) for code, vocab in FUNCTION_WORDS.items()}
    best = max(scores, key=lambda c: scores[c])
    ranked = sorted(scores.values(), reverse=True)
    if ranked[0] == 0 or ranked[0] == ranked[1]:
        return None  # no evidence, or a tie between close languages
    return best


class LanguageCheck:
    name = "language"

    async def run(self, ctx: CallContext) -> CheckResult:
        expected = ctx.language
        per_turn: dict[str, object] = {}
        wrong: list[str] = []
        for turn in ctx.recording.agent_turns():
            text = ctx.reply_text(turn.index)
            # The greeting is spoken before the agent has heard the caller, in whatever language
            # it is configured to open with, so only replies are held to the caller's language.
            if not text or turn.index < 0:
                continue
            label = f"turn {turn.index + 1}"
            found = detect(text)
            per_turn[label] = found or "unclear"
            if found is not None and found != expected:
                wrong.append(f"{label} in {found}")
        judged = [v for v in per_turn.values() if v != "unclear"]
        if not per_turn:
            return CheckResult(self.name, Status.FAIL, "no agent speech was transcribed")
        if wrong:
            return CheckResult(
                self.name,
                Status.FAIL,
                f"expected {expected}, heard {', '.join(wrong)}",
                data=per_turn,
            )
        if not judged:
            return CheckResult(
                self.name, Status.SKIP, "replies too short to identify", data=per_turn
            )
        return CheckResult(
            self.name,
            Status.PASS,
            f"all {len(judged)} identified replies in {expected}",
            data=per_turn,
        )
