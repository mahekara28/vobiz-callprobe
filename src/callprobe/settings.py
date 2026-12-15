"""Everything callprobe needs to place a call, read from the environment or ``.env``.

Nothing here is ever logged or sent to the page except the names of what is missing.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from callprobe import brain
from callprobe.gradium.client import GradiumConfig, GradiumError
from callprobe.vobiz import VobizConfig, VobizError


def load_dotenv(path: Path = Path(".env")) -> None:
    """Load ``KEY=value`` lines into the environment without overriding what is already set."""
    if not path.is_file():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.removeprefix("export ").strip()
        value = value.strip().strip("'\"")
        if key and value:
            os.environ.setdefault(key, value)


@dataclass(frozen=True)
class Missing:
    name: str
    how: str


def public_base(url: str) -> str:
    """``https://host`` with no trailing slash, or "" if ``url`` is empty."""
    url = url.strip().rstrip("/")
    if url and not url.startswith(("https://", "http://")):
        url = "https://" + url
    return url


@dataclass(frozen=True)
class Settings:
    gradium: GradiumConfig | None = None
    vobiz: VobizConfig | None = None
    brain: str = ""  # "gemini" or "claude"
    public_url: str = ""
    problems: tuple[Missing, ...] = field(default_factory=tuple)

    @classmethod
    def from_env(cls, *, public_url: str = "") -> Settings:
        problems: list[Missing] = []
        gradium: GradiumConfig | None = None
        try:
            gradium = GradiumConfig.from_env()
        except GradiumError:
            problems.append(
                Missing("GRADIUM_API_KEY", "Create a key at gradium.ai and add it to .env.")
            )
        kind = brain.choose()
        if not kind:
            problems.append(
                Missing(
                    "GEMINI_API_KEY or ANTHROPIC_API_KEY",
                    "Free: create a Gemini key at aistudio.google.com. Or use Claude: run "
                    "ant auth login, or add ANTHROPIC_API_KEY.",
                )
            )
        vobiz: VobizConfig | None = None
        try:
            vobiz = VobizConfig.from_env()
        except VobizError as exc:
            problems.append(Missing("VOBIZ_FROM_NUMBER", str(exc)))
        else:
            if vobiz is None:
                if not (os.environ.get("VOBIZ_AUTH_ID") and os.environ.get("VOBIZ_AUTH_TOKEN")):
                    problems.append(
                        Missing(
                            "VOBIZ_AUTH_ID / VOBIZ_AUTH_TOKEN",
                            "console.vobiz.ai → Voice → Voice Applications → Overview.",
                        )
                    )
                if not os.environ.get("VOBIZ_FROM_NUMBER"):
                    problems.append(
                        Missing(
                            "VOBIZ_FROM_NUMBER",
                            "console.vobiz.ai → Phone Numbers: buy a number to call from.",
                        )
                    )
        base = public_base(public_url or os.environ.get("PUBLIC_URL", ""))
        if not base:
            problems.append(
                Missing(
                    "PUBLIC_URL",
                    "Start with callprobe --tunnel so Vobiz can reach this computer.",
                )
            )
        return cls(gradium, vobiz, kind, base, tuple(problems))

    @property
    def ready(self) -> bool:
        return not self.problems
