"""The 15 languages Gradium's speech models cover (December 2026).

Codes are the ones Gradium's STT ``json_config.language`` accepts. Gradium TTS has no language
parameter: the language is the voice's, so each language needs a voice. Defaults below are
Gradium's documented flagship voices; languages without one are resolved from the voice
catalog at run time, or set in ``callprobe.yaml``.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Language:
    code: str
    name: str
    native: str
    script: str  # Unicode script the language is normally written in
    default_voice: str | None = None


LANGUAGES: dict[str, Language] = {
    lang.code: lang
    for lang in [
        Language("en", "English", "English", "Latin", "Bla6SbVMczYnOhfK"),  # Marlowe, en-us
        Language("fr", "French", "Français", "Latin", "0fvH6XAKvA748v2v"),  # Tiphaine
        Language("de", "German", "Deutsch", "Latin", "MxhgvuHuUER7qjmL"),  # Jule
        Language("es", "Spanish", "Español", "Latin", "zQ07ICK7Zqh1EGIq"),  # Sibilia, es-mx
        Language("pt", "Portuguese", "Português", "Latin", "PFqBlOXTW2ah2iBK"),  # Tainá, pt-br
        Language(
            "hi", "Hindi", "हिन्दी", "Devanagari", "3bIdO9CHnAh_pRAf"
        ),  # Brittany (Vobiz Hindi example)
        Language("ar", "Arabic", "العربية", "Arabic"),
        Language("ja", "Japanese", "日本語", "Japanese"),
        Language("ko", "Korean", "한국어", "Hangul"),
        Language("nl", "Dutch", "Nederlands", "Latin"),
        Language("fi", "Finnish", "Suomi", "Latin"),
        Language("it", "Italian", "Italiano", "Latin"),
        Language("no", "Norwegian", "Norsk", "Latin"),
        Language("pl", "Polish", "Polski", "Latin"),
        Language("sv", "Swedish", "Svenska", "Latin"),
    ]
}


class UnknownLanguageError(ValueError):
    pass


def get(code: str) -> Language:
    try:
        return LANGUAGES[code.strip().lower()]
    except KeyError:
        supported = ", ".join(LANGUAGES)
        raise UnknownLanguageError(
            f"unknown language {code!r}; Gradium supports: {supported}"
        ) from None


def parse_list(value: str) -> list[Language]:
    """Parse ``"hi,ar, ja"`` (or ``"all"``) into languages, keeping order and dropping repeats."""
    if value.strip().lower() == "all":
        return list(LANGUAGES.values())
    seen: dict[str, Language] = {}
    for part in value.split(","):
        if part.strip():
            lang = get(part)
            seen.setdefault(lang.code, lang)
    if not seen:
        raise UnknownLanguageError("no languages given")
    return list(seen.values())
