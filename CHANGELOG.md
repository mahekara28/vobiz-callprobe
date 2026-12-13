# Changelog

All notable changes to callprobe. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow
[Semantic Versioning](https://semver.org/).

## [0.1.0] - 2026-12-13

The first release: test a Vobiz voice agent in the 15 languages Gradium speaks.

### Added

- **Vobiz emulator**: answers like Vobiz on an inbound call (POST to the answer URL, open the
  `<Stream>` socket), sends caller audio as real-time 20 ms mu-law frames on an absolute clock,
  simulates playback, acknowledges checkpoints with `playedStream` only after audio has played,
  and answers `clearAudio` with `clearedAudio`.
- **Gradium clients**: TTS (`ulaw_8000` callers), STT (`ulaw_8000`, `language: "any"`), a voice
  per language from config, flagship defaults or the catalog, and an on-disk caller audio cache.
- **Six checks**: language (all 15 languages, no model), latency to first audible word, playback
  gaps, barge-in stop time, number read-back (digit words in 15 languages and native numerals),
  and task completion judged by Claude through structured outputs (optional).
- **Scenarios** as YAML with strict validation; `order-readback`, `appointment` and `barge-in`
  built in, in English, Hindi, Arabic, Japanese and Spanish.
- **CLI**: `run` (exit code 1 on failure, for CI), `demo`, `ui`, `report`, `scenarios`,
  `languages`, `voices`; settings from `callprobe.yaml` and `.env`.
- **Results**: `results.json` plus every turn's audio as WAV, and a markdown report card.
- **Web dashboard** (`callprobe[web]`): Vobiz-themed launcher, live run progress over a
  websocket, scenario x language report card, per-language scoreboard, and a call inspector
  with a timeline, every check against its limit, and the transcript with playback.
- **Demo mode**: an offline multilingual agent with simulated speech and one deliberate,
  realistic flaw per language.
- **Project**: strict typing, 214 tests with no keys or network, CI on Python 3.10 to 3.13,
  pre-commit hooks, `AGENTS.md`, contributing guide, issue and pull request templates.

### Known limits

- Not yet run against the live Gradium API or a real Vobiz agent; tested end to end against
  protocol-faithful fakes and the demo agent.
- Scenario text is reviewed by a native speaker only in English.

[0.1.0]: https://github.com/mahekara28/callprobe/releases/tag/v0.1.0
