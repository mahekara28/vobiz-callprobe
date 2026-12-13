"""Settings from ``callprobe.yaml`` and ``.env``, with command-line flags on top.

``callprobe.yaml`` keeps a team's test setup in the repository::

    target: https://agent.example.com/answer   # answer URL (or a ws:// media socket)
    languages: [en, hi, ar, ja, es]
    scenarios: [order-readback, barge-in]      # omit for all built-in scenarios
    scenarios_dir: ./scenarios                 # extra scenario files
    concurrency: 2
    voices: {ar: <gradium voice id>}
    thresholds: {latency_ms: 1500, gap_ms: 250, barge_in_ms: 800}

Secrets never go in this file; they come from the environment or ``.env``.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from callprobe.checks import Thresholds

CONFIG_NAMES = ("callprobe.yaml", "callprobe.yml")


class ConfigError(ValueError):
    pass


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


@dataclass
class FileConfig:
    target: str | None = None
    languages: list[str] = field(default_factory=list)
    scenarios: list[str] = field(default_factory=list)
    scenarios_dir: Path | None = None
    concurrency: int | None = None
    voices: dict[str, str] = field(default_factory=dict)
    thresholds: Thresholds = field(default_factory=Thresholds)


def _list(value: Any, key: str) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        return [v.strip() for v in value.split(",") if v.strip()]
    if isinstance(value, list) and all(isinstance(v, str) for v in value):
        return value
    raise ConfigError(f"{key} must be a list of strings")


def parse(data: Any, base: Path = Path(".")) -> FileConfig:
    if data is None:
        return FileConfig()
    if not isinstance(data, dict):
        raise ConfigError("callprobe.yaml must be a mapping")
    known = {"target", "languages", "scenarios", "scenarios_dir", "concurrency", "voices"}
    unknown = set(data) - known - {"thresholds"}
    if unknown:
        raise ConfigError(f"unknown setting(s) in callprobe.yaml: {', '.join(sorted(unknown))}")
    thresholds = data.get("thresholds") or {}
    if not isinstance(thresholds, dict):
        raise ConfigError("thresholds must be a mapping")
    try:
        limits = Thresholds(**{k: float(v) for k, v in thresholds.items()})
    except TypeError as exc:
        raise ConfigError(f"thresholds: {exc}") from None
    voices = data.get("voices") or {}
    if not isinstance(voices, dict):
        raise ConfigError("voices must map language codes to Gradium voice ids")
    concurrency = data.get("concurrency")
    if concurrency is not None and (not isinstance(concurrency, int) or concurrency < 1):
        raise ConfigError("concurrency must be a positive integer")
    scenarios_dir = data.get("scenarios_dir")
    return FileConfig(
        target=data.get("target"),
        languages=_list(data.get("languages"), "languages"),
        scenarios=_list(data.get("scenarios"), "scenarios"),
        scenarios_dir=(base / scenarios_dir) if scenarios_dir else None,
        concurrency=concurrency,
        voices={str(k): str(v) for k, v in voices.items()},
        thresholds=limits,
    )


def find_and_load(explicit: Path | None = None) -> FileConfig:
    if explicit is not None:
        if not explicit.is_file():
            raise ConfigError(f"config file not found: {explicit}")
        path: Path | None = explicit
    else:
        path = next((Path(n) for n in CONFIG_NAMES if Path(n).is_file()), None)
    if path is None:
        return FileConfig()
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise ConfigError(f"{path}: invalid YAML: {exc}") from exc
    return parse(data, path.parent)
