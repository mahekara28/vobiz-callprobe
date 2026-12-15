# Changelog

All notable changes to callprobe. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow
[Semantic Versioning](https://semver.org/).

## [Unreleased]

### Fixed

- **A dropped tunnel no longer needs a restart.** Cloudflare quick tunnels can lose their public
  name while cloudflared keeps running, or never get one. callprobe now tries a new tunnel up to
  three times at start-up, checks the name every 45 s while idle and before every call, and
  opens a fresh tunnel when it is gone.

### Added

- **Call recordings**: every call is saved on this computer (`recordings/`, git-ignored) as a
  mono 8 kHz WAV of both voices plus its transcript and timings. The page lists recent calls
  with a player, the transcript, download and delete. Audio that Vobiz dropped on a barge-in
  is dropped from the recording too. `CALLPROBE_RECORD=0` turns it off;
  `CALLPROBE_RECORDINGS` moves the folder. Only the last four digits of the number are kept.

## [0.2.0] - 2026-12-15

callprobe is now a one-page app that calls you. The offline test harness is gone.

### Added

- **Call me**: type a phone number, pick one of 15 languages and a job, and Vobiz rings you
  with an AI agent on the line. Three ready-made jobs (book a table, see a doctor, track an
  order) or your own instructions.
- **Live call loop** (`call.py`): Gradium live STT with its end-of-turn estimate, Claude
  streamed word by word into Gradium TTS over a socket kept open in advance, barge-in with
  `clearAudio`, and a 5-minute limit.
- **Reply timing**: every turn split into hear, think and speak, and an average for the call.
- **Vobiz client**: outbound calls through the Call API and the bidirectional `<Stream>`
  answer document; the hangup cause shown on the page.
- **`callprobe --tunnel`**: a Cloudflare quick tunnel for Vobiz's callbacks. Requests through
  the tunnel can reach only `/vobiz/*`.
- **Setup check**: the page lists any missing key with where to get it, including the Vobiz
  console steps.

### Fixed

- Replies no longer answer half a sentence: on the live API Gradium's end-of-turn estimate can
  arrive before the last words are transcribed, so a reply is drafted at once but plays only
  after 0.8 s with no new word.

### Removed

- The Vobiz emulator, scenarios, checks, report card, demo agent and the old dashboard, with
  their commands (`run`, `demo`, `ui`, `report`, `scenarios`, `languages`, `voices`).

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

[0.2.0]: https://github.com/mahekara28/vobiz-callprobe/releases/tag/v0.2.0
[0.1.0]: https://github.com/mahekara28/vobiz-callprobe/releases/tag/v0.1.0
