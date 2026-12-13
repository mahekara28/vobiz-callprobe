"""Call scenarios: what the synthetic caller says, in each language, and what a good agent does.

A scenario is a YAML file::

    id: order-readback
    title: Read back an order number
    goal: >                      # what a correct agent achieves; used by the task judge
      The agent repeats the order number 48213 back to the caller.
    expect:
      digits: ["48213"]          # digit strings the agent must say back (read-back check)
    locales:
      en:
        reviewed: true           # a native speaker has checked this text
        turns:
          - say: "Hi, I'm calling about my order. The number is four, eight, two, one, three."
          - say: "Could you read it back to me, please?"
      hi:
        turns:
          - say: "..."

A turn may set ``pause_ms`` (silence after the agent finishes before the caller speaks, default
600) or ``interrupt_after_ms`` (start speaking this long after the agent starts its reply, to
test barge-in).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from importlib import resources
from pathlib import Path
from typing import Any

import yaml

from callprobe import languages

DEFAULT_PAUSE_MS = 600


class ScenarioError(ValueError):
    """A scenario file is malformed."""


@dataclass(frozen=True)
class Turn:
    say: str
    pause_ms: int = DEFAULT_PAUSE_MS
    interrupt_after_ms: int | None = None

    @property
    def interrupts(self) -> bool:
        return self.interrupt_after_ms is not None


@dataclass(frozen=True)
class Locale:
    language: str
    turns: tuple[Turn, ...]
    reviewed: bool = False


@dataclass(frozen=True)
class Scenario:
    id: str
    title: str
    goal: str
    locales: dict[str, Locale]
    description: str = ""
    expect_digits: tuple[str, ...] = ()
    source: str = field(default="", compare=False)

    @property
    def tests_barge_in(self) -> bool:
        return any(t.interrupts for loc in self.locales.values() for t in loc.turns)

    def locale(self, code: str) -> Locale | None:
        return self.locales.get(code)


def _require(data: dict[str, Any], key: str, kind: type, where: str) -> Any:
    if key not in data:
        raise ScenarioError(f"{where}: missing required field {key!r}")
    value = data[key]
    if not isinstance(value, kind):
        raise ScenarioError(f"{where}: {key!r} must be {kind.__name__}")
    return value


def _turn(raw: Any, where: str) -> Turn:
    if isinstance(raw, str):
        raw = {"say": raw}
    if not isinstance(raw, dict):
        raise ScenarioError(f"{where}: a turn must be a string or a mapping")
    unknown = set(raw) - {"say", "pause_ms", "interrupt_after_ms"}
    if unknown:
        raise ScenarioError(f"{where}: unknown turn field(s) {sorted(unknown)}")
    say = _require(raw, "say", str, where).strip()
    if not say:
        raise ScenarioError(f"{where}: 'say' is empty")
    pause = raw.get("pause_ms", DEFAULT_PAUSE_MS)
    interrupt = raw.get("interrupt_after_ms")
    if not isinstance(pause, int) or pause < 0:
        raise ScenarioError(f"{where}: pause_ms must be a non-negative integer")
    if interrupt is not None and (not isinstance(interrupt, int) or interrupt < 0):
        raise ScenarioError(f"{where}: interrupt_after_ms must be a non-negative integer")
    return Turn(say=say, pause_ms=pause, interrupt_after_ms=interrupt)


def parse(data: Any, source: str = "<memory>") -> Scenario:
    if not isinstance(data, dict):
        raise ScenarioError(f"{source}: a scenario must be a mapping")
    sid = _require(data, "id", str, source)
    where = f"{source} ({sid})"
    raw_locales = _require(data, "locales", dict, where)
    if not raw_locales:
        raise ScenarioError(f"{where}: no locales")
    locales: dict[str, Locale] = {}
    for code, raw in raw_locales.items():
        try:
            lang = languages.get(str(code))
        except languages.UnknownLanguageError as exc:
            raise ScenarioError(f"{where}: {exc}") from None
        lwhere = f"{where} [{lang.code}]"
        if not isinstance(raw, dict):
            raise ScenarioError(f"{lwhere}: locale must be a mapping")
        turns_raw = _require(raw, "turns", list, lwhere)
        if not turns_raw:
            raise ScenarioError(f"{lwhere}: no turns")
        turns = tuple(_turn(t, f"{lwhere} turn {i + 1}") for i, t in enumerate(turns_raw))
        if turns[0].interrupts:
            raise ScenarioError(f"{lwhere}: the first turn cannot interrupt (nothing to interrupt)")
        locales[lang.code] = Locale(lang.code, turns, bool(raw.get("reviewed", False)))
    turn_counts = {len(loc.turns) for loc in locales.values()}
    if len(turn_counts) > 1:
        raise ScenarioError(f"{where}: every locale must have the same number of turns")
    expect = data.get("expect") or {}
    if not isinstance(expect, dict):
        raise ScenarioError(f"{where}: 'expect' must be a mapping")
    digits = expect.get("digits", [])
    if not isinstance(digits, list) or not all(
        isinstance(d, str) and d.isascii() and d.isdigit() for d in digits
    ):
        raise ScenarioError(f"{where}: expect.digits must be a list of ASCII digit strings")
    return Scenario(
        id=sid,
        title=_require(data, "title", str, where),
        goal=_require(data, "goal", str, where).strip(),
        description=str(data.get("description", "")).strip(),
        locales=locales,
        expect_digits=tuple(digits),
        source=source,
    )


def load_file(path: Path) -> Scenario:
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise ScenarioError(f"{path}: invalid YAML: {exc}") from exc
    return parse(data, str(path))


def load_dir(path: Path) -> list[Scenario]:
    found = sorted([*path.glob("*.yaml"), *path.glob("*.yml")])
    scenarios = [load_file(p) for p in found]
    ids = [s.id for s in scenarios]
    dupes = sorted({i for i in ids if ids.count(i) > 1})
    if dupes:
        raise ScenarioError(f"{path}: duplicate scenario id(s): {', '.join(dupes)}")
    return scenarios


def builtin() -> list[Scenario]:
    """The scenarios shipped with callprobe."""
    root = resources.files("callprobe") / "scenarios"
    with resources.as_file(root) as path:
        return load_dir(Path(path))


def select(scenarios: list[Scenario], ids: list[str] | None) -> list[Scenario]:
    if not ids:
        return scenarios
    by_id = {s.id: s for s in scenarios}
    missing = [i for i in ids if i not in by_id]
    if missing:
        raise ScenarioError(f"unknown scenario(s): {', '.join(missing)}; have {', '.join(by_id)}")
    return [by_id[i] for i in ids]
