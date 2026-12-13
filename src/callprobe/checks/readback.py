"""Number read-back: did the agent say the expected digits back?

This is where multilingual phone agents fail most: a wrong digit, digits read in the wrong
language, or an order number turned into a quantity ("forty-eight thousand two hundred...").

The agent's transcript is reduced to a digit stream: digit words in any of the 15 languages,
ASCII digits, and native numerals (Arabic-Indic ``٤``, Devanagari ``४``, full-width ``４``,
kanji ``四``) all count. The check passes if every expected digit string appears in that stream.
Spoken quantities do not reduce to digits, so they fail, which is the point.
"""

from __future__ import annotations

import re
import unicodedata

from callprobe.checks.base import CallContext, CheckResult, Status

# Digit words 0-9 per language, as callers and agents say them when reading a number out.
DIGIT_WORDS: dict[str, str] = {
    "en": "zero|oh one two three four five six seven eight nine",
    "es": "cero uno|una dos tres cuatro cinco seis siete ocho nueve",
    "fr": "zéro|zero un|une deux trois quatre cinq six sept huit neuf",
    "de": "null eins|ein zwei|zwo drei vier fünf|fuenf sechs sieben acht neun",
    "pt": "zero um|uma dois|duas três|tres quatro cinco seis sete oito nove",
    "it": "zero uno|una due tre quattro cinque sei sette otto nove",
    "nl": "nul een|één twee drie vier vijf zes zeven acht negen",
    "fi": "nolla yksi kaksi kolme neljä viisi kuusi seitsemän kahdeksan yhdeksän",
    "no": "null en|ett to tre fire fem seks sju|syv åtte ni",
    "sv": "noll en|ett två tre fyra fem sex sju åtta nio",
    "pl": "zero jeden|jedna dwa|dwie trzy cztery pięć sześć siedem osiem dziewięć",
    "hi": "शून्य|जीरो एक दो तीन चार पांच|पाँच छह|छः|छे सात आठ नौ",
    "ar": "صفر واحد|واحدة اثنان|اثنين|إثنان|إثنين ثلاثة|ثلاثه|تلاتة أربعة|اربعة|أربعه|اربعه"
    " خمسة|خمسه ستة|سته سبعة|سبعه ثمانية|ثمانيه|تمانية تسعة|تسعه",
    "ja": "ゼロ|れい|零|〇 いち|一 に|二 さん|三 よん|し|四 ご|五 ろく|六 なな|しち|七"
    " はち|八 きゅう|く|九",
    "ko": "공|영 일|하나 이|둘 삼|셋 사|넷 오|다섯 육|여섯 칠|일곱 팔|여덟 구|아홉",
}

_WORD_TO_DIGIT: dict[str, dict[str, str]] = {
    lang: {
        variant: str(digit)
        for digit, group in enumerate(words.split())
        for variant in group.split("|")
    }
    for lang, words in DIGIT_WORDS.items()
}
_ALL_WORDS: dict[str, str] = {}
for _table in _WORD_TO_DIGIT.values():
    for _word, _digit in _table.items():
        _ALL_WORDS.setdefault(_word, _digit)

_UNSPACED = ("ja",)  # languages written without spaces between words


def _native_digit(ch: str) -> str | None:
    if ch.isascii():
        return ch if ch.isdigit() else None
    try:
        return str(unicodedata.decimal(ch))  # ٤ ४ ４ and other decimal digits
    except ValueError:
        return None


def _strip_punctuation(token: str) -> str:
    """Trim punctuation (by Unicode category, so ``।`` and ``،`` count) from both ends."""
    start, end = 0, len(token)
    while start < end and unicodedata.category(token[start]).startswith("P"):
        start += 1
    while end > start and unicodedata.category(token[end - 1]).startswith("P"):
        end -= 1
    return token[start:end]


def _as_digits(token: str) -> str | None:
    """``"48,213"``, ``"٤٨٢١٣"`` or ``"４"`` as digits; ``None`` if it is not a number."""
    bare = token.replace(",", "").replace(".", "")
    digits = [_native_digit(ch) for ch in bare]
    if bare and all(d is not None for d in digits):
        return "".join(d for d in digits if d is not None)
    return None


def digit_stream(text: str, language: str) -> str:
    """Reduce ``text`` to the digits it spells out, in order."""
    table = _WORD_TO_DIGIT.get(language) or _ALL_WORDS
    if language in _UNSPACED:
        return _digits_unspaced(text, {**_ALL_WORDS, **table})
    out: list[str] = []
    for raw in text.lower().split():
        token = _strip_punctuation(raw)
        if (number := _as_digits(token)) is not None:
            out.append(number)
        elif token in table:
            out.append(table[token])
    return "".join(out)


_JA_SEPARATORS = re.compile(r"[\s、。,，.・!?！？「」]+")
_JA_SUFFIXES = ("でございます", "ですね", "です", "ね", "は", "番")
_KANJI_DIGITS = "〇一二三四五六七八九零"


def _segment(token: str, table: dict[str, str]) -> str | None:
    """Split ``token`` entirely into digit words, or ``None`` if it cannot be done."""
    best: list[str | None] = [""] + [None] * len(token)
    longest = max(len(w) for w in table)
    for end in range(1, len(token) + 1):
        for size in range(1, min(longest, end) + 1):
            prev = best[end - size]
            piece = token[end - size : end]
            digit = table.get(piece) or (_native_digit(piece) if size == 1 else None)
            if prev is not None and digit is not None:
                best[end] = prev + digit
                break
    return best[-1] or None


def _digits_unspaced(text: str, table: dict[str, str]) -> str:
    """Digits in Japanese, where words are not separated by spaces.

    Single kana such as ``に`` or ``ご`` are also particles and prefixes, so a group of text
    counts as a read-out number only if, after common endings like ``です``, it splits
    *completely* into digit words. Kanji and numeric digits are always counted.
    """
    out: list[str] = []
    for group in _JA_SEPARATORS.split(text):
        token = group
        for suffix in _JA_SUFFIXES:
            if token.endswith(suffix) and len(token) > len(suffix):
                token = token[: -len(suffix)]
        if token and (whole := _segment(token, table)) is not None:
            out.append(whole)
            continue
        out.extend(d for ch in group if (d := _kanji_or_digit(ch)) is not None)
    return "".join(out)


def _kanji_or_digit(ch: str) -> str | None:
    if ch in _KANJI_DIGITS:
        return _ALL_WORDS.get(ch)
    return _native_digit(ch)


class ReadbackCheck:
    name = "readback"

    async def run(self, ctx: CallContext) -> CheckResult:
        expected = ctx.scenario.expect_digits
        if not expected:
            return CheckResult(self.name, Status.SKIP, "scenario expects no read-back")
        # Judged per reply: digits from two different replies must not join into a false match.
        spoken = [
            digit_stream(ctx.transcripts[turn].text, ctx.language)
            for turn in sorted(ctx.transcripts)
        ]
        missing = [d for d in expected if not any(d in reply for reply in spoken)]
        said = list(dict.fromkeys(reply for reply in spoken if reply))  # distinct, in order
        data: dict[str, object] = {"expected": list(expected), "heard_digits": said}
        if not ctx.transcripts:
            return CheckResult(self.name, Status.FAIL, "no agent speech was transcribed", data=data)
        if missing:
            shown = ", ".join(said) or "no digits"
            return CheckResult(
                self.name,
                Status.FAIL,
                f"expected {', '.join(missing)}; agent said {shown}",
                data=data,
            )
        return CheckResult(
            self.name, Status.PASS, f"read back {', '.join(expected)} correctly", data=data
        )
