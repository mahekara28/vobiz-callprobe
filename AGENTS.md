# AGENTS.md

> Instructions for anyone, human or coding agent, changing this repository. `CLAUDE.md` is a
> symlink to this file: edit this one only.

## What this project is

vobiz-callprobe (package and command `callprobe`) is a one-page app that rings your phone through **Vobiz** and puts an AI voice agent
on the line in one of **Gradium**'s 15 languages. Gradium is the agent's ears (live STT with an
end-of-turn signal) and voice (streaming TTS); **Gemini** (free tier) or **Claude** writes each
reply. The page shows the
live transcript and how long each reply took, split into hear, think and speak.

## Commands

```bash
make install     # .venv + editable install with dev tools + pre-commit hooks
make check       # what CI runs: ruff lint, ruff format --check, mypy --strict, pytest
make test        # tests only (no API keys, no network, no phone calls)
make run         # callprobe --tunnel (needs .env and cloudflared)
```

Run `make check` before every commit. CI runs the same on Python 3.10 to 3.13.

## Layout

```
src/callprobe/
  vobiz.py        Vobiz Call API and the <Stream> answer document
  call.py         LiveCall: one call's turn taking, barge-in and timing
  brain.py        Brain protocol; Claude via the anthropic SDK; choose()/make() pick a brain
  gemini.py       Gemini via its REST streaming API (httpx), used when GEMINI_API_KEY is set
  agents.py       the ready-made jobs and the phone-call system prompt
  gradium/        client.py (session), stt.py (Listener), tts.py (SpeechStream, SpeechPool), voices.py
  languages.py    the 15 Gradium languages and default voices
  audio.py        mu-law frame constants
  recording.py    Recorder (both sides on the caller's clock) and RecordingStore (recordings/)
  settings.py     .env loading and the list of what is missing
  tunnel.py       Cloudflare quick tunnel
  cli.py          `callprobe [--tunnel]`
  web/server.py   FastAPI: page, /api/*, Vobiz callbacks under /vobiz/*
  web/static/     plain HTML, CSS and JS (no build step)
tests/            pytest; fakes for Vobiz, Gradium (tests/fakes/gradium.py) and Claude
docs/             architecture.md, media/ (the README GIFs)
```

## Conventions

- Python 3.10+, `from __future__ import annotations`, full type hints; mypy runs in strict mode.
- Network code is `asyncio` with `websockets` and `httpx`. No blocking I/O in async paths.
- Each module starts with a docstring that says which part of the Vobiz, Gradium or Claude
  protocol it implements. Keep wire formats in one place (`vobiz.py`, `gradium/`, `brain.py`).
- Fail with a typed error (`VobizError`, `GradiumError`, `BrainError`, `AgentError`) whose
  message tells the user what to fix. During a call, report errors as events; never crash the
  call for one bad turn.
- `LiveCall` depends on small protocols (`Socket`, `Ears`, `Voice`, `Brain`), so tests drive it
  with fakes. Keep it that way.
- Tests need no credentials or network. Mark anything that does `@pytest.mark.live`.

## Secrets and safety

- Recordings stay on this computer: `/api/recordings*` is local-only like the rest of the page's
  API, ids are checked against a fixed pattern before any file is touched, and a recording keeps
  only the last four digits of the number called. Never add a public route to them.
- `GRADIUM_API_KEY`, `GEMINI_API_KEY` or `ANTHROPIC_API_KEY` (or an `ant auth login` profile), `VOBIZ_AUTH_ID`,
  `VOBIZ_AUTH_TOKEN`, `VOBIZ_FROM_NUMBER`. Read from the environment or `.env`; never log them,
  never send them to the page, never commit `.env`.
- The tunnel exposes the server. Only `/vobiz/*` may answer proxied requests (`local_only`
  middleware in `web/server.py`); do not add public routes that can place calls.
- Keep the one-call-at-a-time rule and the 5-minute limit: calls are billed.

## Git and pull requests

- Branch from `main`: `feat/...`, `fix/...`, `docs/...`, `ci/...`, `chore/...`.
- Conventional Commits: `feat(call): ...`, `fix(vobiz): ...`, `docs: ...`.
- Small, coherent commits. Open a PR with the template; merge only when CI is green, with a
  merge commit. Do not force-push or rewrite published history.
- No AI attribution in commits or PRs (no AI `Co-Authored-By` trailers, no "generated with"
  footers).

## Gotchas

- Vobiz audio is mu-law 8 kHz in 160-byte (20 ms) frames both ways. Gradium speaks and hears
  `ulaw_8000` directly; never resample.
- Gradium STT words lag the audio by ~0.8 s but its `vad` estimate does not. Do not end a turn
  on `vad` alone: `LiveCall` drafts and waits `SETTLE_STEPS` (10) quiet steps before playing.
- Gradium returns Japanese with spaces inside words; join with `close_unspaced_gaps`.
- The agent must speak about itself in the grammatical gender of its voice (Hindi "सकती हूँ" for
  a female voice, never "सकता हूँ"). The server reads the voice's `gender=` catalog tag and
  `agents.system_prompt` adds strict rules and examples from `SELF_FORMS`; add a language
  there when its self-reference is gendered. Never let the agent guess the caller's gender.
- Gradium TTS has no language field: the voice decides the language. It joins consecutive
  `text` messages with a space, so only send whole words.
- Gradium's free plan allows 2 concurrent TTS sessions; a call uses both (one speaking, one
  spare in `SpeechPool`).
- Vobiz ends a call by closing the media socket; there is no inbound `stop`. The hangup webhook
  can arrive before or after that.
- The page follows Vobiz's palette (`web/static/app.css`) but uses its own mark; never add
  Vobiz's, Gradium's or Anthropic's logos.
