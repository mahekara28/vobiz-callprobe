# AGENTS.md

> Instructions for anyone, human or coding agent, changing this repository. `CLAUDE.md` is a
> symlink to this file: edit this one only.

## What this project is

callprobe tests phone voice agents that run on **Vobiz** telephony. It plays the part of Vobiz
on a call: it opens the agent's media stream, speaks as a native caller using **Gradium** TTS,
records what the agent says back, transcribes it with **Gradium** STT, and scores each call on
language, latency, barge-in, number read-back and task completion.

## Commands

```bash
make install     # .venv + editable install with dev tools + pre-commit hooks
make check       # what CI runs: ruff lint, ruff format --check, mypy --strict, pytest
make test        # tests only (no API keys, no network, no phone calls)
make format      # autofix formatting and lint
```

Run `make check` before every commit. CI runs the same on Python 3.10 to 3.13.

## Layout

```
src/callprobe/
  audio.py        mu-law codec, 20 ms framing, WAV, speech-span detection
  protocol.py     Vobiz <Stream> events (start/media/playedStream/clearedAudio, playAudio/checkpoint/clearAudio)
  answer.py       POST to an agent's answer URL and read its <Stream> URL
  languages.py    the 15 Gradium languages and default voices
  scenarios.py    scenario YAML schema and loader
  scenarios/      built-in scenarios (data, reviewed per language)
  gradium/        Gradium TTS and STT WebSocket clients, voice catalog, audio cache
  emulator.py     stands in for Vobiz on one call (real-time frames, simulated playback)
  recording.py    the call timeline and playback model every check reads
  checks/         one module per score (language, latency, timing, readback, task)
  runner.py       scenario x language matrix, concurrency, progress events
  results.py      results.json and call audio on disk
  report.py       markdown report card
  config.py       callprobe.yaml and .env
  cli.py          `callprobe` command
  web/            FastAPI dashboard; static/ is plain HTML, CSS and JS (no build step)
  demo/           offline demo agent, simulated speech, the deliberate flaws in script.py
tests/            pytest; fakes for Gradium and agents live in tests/fakes/
docs/             architecture, checks, scenarios, screenshots
```

## Conventions

- Python 3.10+, `from __future__ import annotations`, full type hints; mypy runs in strict mode.
- Network code is `asyncio` with `websockets` and `httpx`. No blocking I/O in async paths.
- Each module starts with a docstring that says which part of the Vobiz or Gradium protocol it
  implements. Keep wire formats in one place (`protocol.py`, `gradium/`), not spread around.
- Fail loudly on bad input with a typed error (`ScenarioError`, `ProtocolError`, `AnswerError`,
  `GradiumError`) and a message that tells the user what to fix.
- A check returns `pass`, `fail`, `skip` or `error` with a value and a one-line reason. It never
  raises for a bad call; it reports it.
- Tests sit next to the behaviour they cover. Every new check or protocol path needs a passing
  and a failing case. Tests must not need credentials or network; mark real-service tests
  `@pytest.mark.live`.
- Scenario text is data. Native speakers review it; set `reviewed: true` only after that.

## Secrets

- `GRADIUM_API_KEY` (required to run), `ANTHROPIC_API_KEY` (optional task judge),
  `VOBIZ_AUTH_ID` / `VOBIZ_AUTH_TOKEN` (only for real phone calls). Read from the environment
  or `.env`; never log them, never write them into results, never commit `.env`.

## Git and pull requests

- Branch from `main`: `feat/...`, `fix/...`, `docs/...`, `ci/...`, `chore/...`.
- Conventional Commits: `feat(checks): ...`, `fix(emulator): ...`, `docs: ...`.
- Small, coherent commits. Open a PR with the template; merge only when CI is green, with a
  merge commit. Do not force-push or rewrite published history.
- No AI attribution in commits or PRs (no AI `Co-Authored-By` trailers, no "generated with"
  footers).

## Gotchas

- Vobiz audio is mu-law 8 kHz in 160-byte (20 ms) frames both ways. Gradium speaks and hears
  `ulaw_8000` directly, so callprobe never resamples.
- Gradium TTS has no language field: the voice decides the language.
- Gradium joins consecutive TTS `text` messages with a space; only split text on word
  boundaries.
- Gradium's free plan allows 2 concurrent TTS sessions and 1,500 characters per session; keep
  `--concurrency` low on free keys.
- Timing matters: the emulator sends audio in real time. Do not "speed up" calls in tests by
  skipping sleeps in production code; inject a clock instead.
- The demo's flaws are product behaviour: `tests/test_demo_run.py` asserts each one is caught. If
  you change `demo/script.py`, keep that test and the README's flaw table in step.
- The dashboard follows Vobiz's palette (`--vz-*` in `web/static/app.css`) but uses its own mark;
  never add Vobiz's or Gradium's logos.
