"""Pick a Gradium voice for each language.

Gradium TTS speaks the language of the voice, so every language under test needs one. The order
of preference is: an explicit override, the flagship voice Gradium documents for that language,
then a voice from the catalog (``GET /api/voices/?include_catalog=true``) whose language matches,
preferring voices tagged for customer service.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

import httpx

from callprobe import languages
from callprobe.gradium.client import GradiumConfig, GradiumError

VOICES_PATH = "/api/voices/"


@dataclass(frozen=True)
class Voice:
    uid: str
    name: str
    language: str
    tags: tuple[str, ...] = ()

    @property
    def for_customer_service(self) -> bool:
        return any("customer" in t.lower() for t in self.tags)

    @property
    def gender(self) -> str:
        """ "female", "male", or "" if the catalog does not say."""
        for tag in self.tags:
            key, _, value = tag.partition("=")
            if key.strip().lower() == "gender" and value.strip().lower() in ("female", "male"):
                return value.strip().lower()
        return ""


def _language_code(value: str) -> str:
    """Normalise catalog language labels ("hi", "hi-IN", "hi_in", "Hindi") to a Gradium code."""
    value = value.strip().lower()
    head = value.replace("_", "-").split("-")[0]
    if head in languages.LANGUAGES:
        return head
    by_name = {lang.name.lower(): code for code, lang in languages.LANGUAGES.items()}
    return by_name.get(value, head)


def parse_catalog(items: Any) -> list[Voice]:
    if not isinstance(items, list):
        raise GradiumError("voice catalog response is not a list")
    voices = []
    for item in items:
        if not isinstance(item, dict) or not item.get("uid"):
            continue
        tags = tuple(
            f"{t.get('category')}={t.get('value')}" if isinstance(t, dict) else str(t)
            for t in item.get("tags") or []
        )
        voices.append(
            Voice(
                uid=str(item["uid"]),
                name=str(item.get("name", "")),
                language=_language_code(str(item.get("language", ""))),
                tags=tags,
            )
        )
    return voices


async def fetch_catalog(
    config: GradiumConfig, client: httpx.AsyncClient | None = None
) -> list[Voice]:
    owns = client is None
    http = client or httpx.AsyncClient(timeout=config.timeout_s)
    try:
        response = await http.get(
            config.http_url(VOICES_PATH),
            params={"include_catalog": "true", "limit": "10000"},
            headers={"x-api-key": config.api_key},
        )
    except httpx.HTTPError as exc:
        raise GradiumError(f"could not fetch the Gradium voice catalog: {exc}") from exc
    finally:
        if owns:
            await http.aclose()
    if response.status_code != 200:
        raise GradiumError(f"voice catalog request failed: HTTP {response.status_code}")
    return parse_catalog(response.json())


def pick_from_catalog(catalog: list[Voice], code: str) -> Voice | None:
    matches = [v for v in catalog if v.language == code]
    if not matches:
        return None
    matches.sort(key=lambda v: (not v.for_customer_service, v.name))
    return matches[0]


async def resolve(
    codes: list[str],
    config: GradiumConfig,
    overrides: Mapping[str, str] | None = None,
    *,
    catalog: list[Voice] | None = None,
) -> dict[str, str]:
    """Return ``{language code: voice id}`` for every code, or raise naming what is missing."""
    overrides = overrides or {}
    chosen: dict[str, str] = {}
    missing: list[str] = []
    for code in codes:
        if code in overrides:
            chosen[code] = overrides[code]
        elif (default := languages.get(code).default_voice) is not None:
            chosen[code] = default
        else:
            missing.append(code)
    if missing:
        catalog = catalog if catalog is not None else await fetch_catalog(config)
        for code in list(missing):
            voice = pick_from_catalog(catalog, code)
            if voice is not None:
                chosen[code] = voice.uid
                missing.remove(code)
    if missing:
        raise GradiumError(
            f"no Gradium voice found for {', '.join(missing)}; add a default_voice for it in "
            "callprobe/languages.py"
        )
    return chosen


async def pick(code: str, config: GradiumConfig, *, catalog: list[Voice] | None = None) -> Voice:
    """The voice for a call in ``code``, with its catalog details (the agent needs its gender to
    speak about itself correctly in gendered languages)."""
    catalog = catalog if catalog is not None else await fetch_catalog(config)
    uid = (await resolve([code], config, catalog=catalog))[code]
    return next((v for v in catalog if v.uid == uid), Voice(uid, "", code))
