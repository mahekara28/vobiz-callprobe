<div align="center">

# callprobe

**Hear your voice agent the way every caller does.**

callprobe calls your [Vobiz](https://vobiz.ai) phone agent as native speakers of the 15
languages [Gradium](https://gradium.ai) speaks, then scores every call on language, latency,
barge-in, number read-back and task completion.

[![CI](https://github.com/mahekara28/callprobe/actions/workflows/ci.yml/badge.svg)](https://github.com/mahekara28/callprobe/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/python-3.10%E2%80%933.13-E83C00)
![Languages](https://img.shields.io/badge/caller%20languages-15-E83C00)
![License](https://img.shields.io/badge/license-MIT-17130F)

<img src="docs/images/report-card.png" alt="callprobe dashboard: a 15-call report card across five languages" width="920">

</div>

| | |
|---|---|
| Telephony | Vobiz bidirectional `<Stream>`, mu-law 8 kHz, 20 ms frames |
| Synthetic callers | Gradium TTS, `ulaw_8000`, one voice per language |
| Hearing the agent | Gradium STT, `ulaw_8000`, `language: "any"` |
| Languages | en, fr, de, es, pt, hi, ar, ja, ko, nl, fi, it, no, pl, sv |
| Checks | language · latency · playback gaps · barge-in · read-back · task (Claude judge, optional) |
| Interfaces | CLI with CI exit codes, markdown report card, web dashboard |
| Stack | Python 3.10+, asyncio, websockets, httpx; FastAPI for the dashboard |

---

## Contents

- [Why](#why)
- [How it works](#how-it-works)
- [Quick start](#quick-start)
- [Test your own agent](#test-your-own-agent)
- [The dashboard](#the-dashboard)
- [What gets checked](#what-gets-checked)
- [Scenarios](#scenarios)
- [Configuration](#configuration)
- [Use it in CI](#use-it-in-ci)
- [Project structure](#project-structure)
- [Development](#development)
- [Status and limits](#status-and-limits)

---

## Why

Most phone agents are tested in English and Hindi, by the people who built them, on good
connections. Their callers are not. The failures that matter on a real line are specific and
easy to miss:

- the agent answers a Japanese caller in English,
- reads an order number back with one digit wrong, or as "forty-eight thousand…",
- keeps talking when the caller interrupts,
- leaves dead air mid-sentence while it generates,
- takes two seconds to answer in one language and half a second in another.

callprobe catches these before callers do, in every language your agent claims to speak.

## How it works

```mermaid
flowchart LR
    subgraph gradium["Gradium"]
        tts["TTS<br/>native caller voices"]
        stt["STT<br/>language: any"]
    end
    subgraph cp["callprobe"]
        scen["Scenarios<br/>YAML x 15 languages"]
        emu["Vobiz emulator<br/>start · media · playedStream"]
        checks["Checks"]
        out["Report card<br/>results.json · WAV"]
    end
    agent(["Your agent<br/>on Vobiz"])

    scen -- "caller lines" --> tts
    tts -- "mu-law 8 kHz" --> emu
    emu <-- "Vobiz &lt;Stream&gt;<br/>20 ms frames, real time" --> agent
    emu -- "agent audio" --> stt
    stt -- "words + timestamps" --> checks
    emu -- "call timeline" --> checks
    checks --> out

    classDef vobiz fill:#E83C00,stroke:#B02E00,color:#FFFFFF
    classDef gradium fill:#1A0F09,stroke:#FF7A3D,color:#F5EEEA
    classDef probe fill:#FDF7F3,stroke:#E83C00,color:#17130F
    classDef ext fill:#F5EEEA,stroke:#726863,color:#17130F
    class emu vobiz
    class tts,stt gradium
    class scen,checks,out probe
    class agent ext
```

callprobe plays the part of Vobiz on the call. It asks your agent's answer URL for its media
socket exactly as Vobiz does on an inbound call, then:

1. **speaks** each scenario line as a native caller, synthesized by Gradium in `ulaw_8000`, the
   same format the line carries, sent as real-time 20 ms frames;
2. **listens** like a phone line: your agent's audio "plays" in real time, `playedStream` waits
   until it has played, and `clearAudio` cuts it off;
3. **interrupts** when a scenario says so, while your agent is still talking;
4. **transcribes** every reply with Gradium STT without hinting the language;
5. **scores** the call and saves the audio, so you can hear exactly what happened.

Because it works at the protocol level, it tests any agent on Vobiz: Gemini Live, Pipecat,
LiveKit, OpenAI Realtime, or your own bridge. More in [docs/architecture.md](docs/architecture.md).

## Quick start

Try the whole pipeline offline first. The demo needs no API keys and places no calls:

```bash
pip install "callprobe[web] @ git+https://github.com/mahekara28/callprobe.git"
callprobe demo          # 15 calls against a built-in agent, report card in callprobe-results/
callprobe ui --open     # the dashboard on http://127.0.0.1:8787
```

The demo agent speaks five languages and has **one realistic flaw per language**, so the report
card shows what callprobe catches:

| Language | Flaw | Caught by |
|---|---|---|
| English | none, the baseline | everything passes |
| Hindi | slow to answer a booking; stalls mid-sentence on a read-back | `latency`, `gaps` |
| Arabic | reads 48213 back as 48218 | `readback` |
| Japanese | confirms the booking in English | `language` |
| Spanish | talks straight over the caller | `barge_in` |

See the [sample report card](docs/sample-report.md) from a demo run.

## Test your own agent

You need a [Gradium](https://gradium.ai) API key and an agent that answers a Vobiz `<Stream>`,
such as [vobiz-ai/Vobiz-Gradium-Voice-Agent](https://github.com/vobiz-ai/Vobiz-Gradium-Voice-Agent).

```bash
export GRADIUM_API_KEY=...            # or put it in .env
export ANTHROPIC_API_KEY=...          # optional: enables the task-completion judge

# your agent running locally, e.g. `python app.py` on port 5050
callprobe run --target http://127.0.0.1:5050/answer --via-answer-host --languages hi,ar,ja,es
```

Each call prints one line as it finishes, then the path of the report card. This is real output
from the demo agent; a live run looks the same:

```
callprobe run 20261213-202209: 15 calls -> ws://127.0.0.1:<port>/media/demo
  PASS  barge-in/en  language:pass latency:pass gaps:pass barge_in:pass readback:skip task:skip
  FAIL  barge-in/es  language:pass latency:pass gaps:pass barge_in:fail readback:skip task:skip
  FAIL  order-readback/ar  language:pass latency:pass gaps:pass barge_in:skip readback:fail task:skip
  ...
done: 10 pass, 5 fail
report: callprobe-results/20261213-202209/report.md
```

`--target` is your agent's **answer URL** (what you set on the Vobiz application) or its media
socket (`ws://` or `wss://`) directly. `--via-answer-host` connects to the socket on the answer
URL's host, which skips your tunnel when the agent runs on the same machine.

## The dashboard

`callprobe ui` serves a dashboard over the same runner: start runs against the demo agent or
your own, watch calls progress live, and open any call to see what happened.

<table>
<tr>
<td width="50%"><img src="docs/images/inspector-barge-in.png" alt="Call inspector for a Spanish barge-in failure: the agent kept talking 4.5 seconds after the caller cut in"></td>
<td width="50%"><img src="docs/images/inspector-readback.png" alt="Call inspector for an Arabic read-back failure: expected 48213, the agent said 48218"></td>
</tr>
<tr>
<td><b>Barge-in, Spanish.</b> The timeline shows the caller cutting in and the agent talking
straight through for 4.5 s without ever sending <code>clearAudio</code>.</td>
<td><b>Read-back, Arabic.</b> The agent read 48213 back as 48218. Play any turn, caller or agent,
to hear exactly what was said.</td>
</tr>
</table>

The call inspector shows a timeline of who spoke when, with the barge-in cut and `clearAudio`;
every check against its limit; and the transcript, with playback of every turn. Link straight to
a call with `/?run=<id>&call=<scenario>/<lang>`. The API is documented at `/api/docs`.

## What gets checked

| Check | Question | How | Default limit |
|---|---|---|---|
| `language` | Did it answer in the caller's language? | Gradium STT with `language: "any"`, then Unicode script and function-word detection for all 15 languages | - |
| `latency` | How long until the caller hears it? | caller's last frame → first *audible* reply frame | 1500 ms |
| `gaps` | Does it go silent mid-sentence? | reply audio arriving after the previous chunk finished playing | 250 ms |
| `barge_in` | Does it stop when interrupted? | caller cut-in → `clearAudio` (or end of queued audio) | 800 ms |
| `readback` | Did it read the number back right? | digit words in 15 languages plus native numerals, per reply | exact |
| `task` | Did it do what the caller needed? | Claude as judge, strict JSON through structured outputs | judge |

Details, edge cases and how to add a check: [docs/checks.md](docs/checks.md).

## Scenarios

Three scenarios ship built in, in English, Hindi, Arabic, Japanese and Spanish:
`order-readback`, `appointment` and `barge-in`. Scenarios are YAML, so adding a language or a
scenario needs no Python:

```yaml
id: order-readback
title: Read back an order number
goal: The agent repeats the order number 4-8-2-1-3 back to the caller correctly.
expect:
  digits: ["48213"]
locales:
  hi:
    turns:
      - say: "नमस्ते, मैं अपने ऑर्डर के बारे में कॉल कर रही हूँ। मेरा ऑर्डर नंबर है चार, आठ, दो, एक, तीन।"
      - say: "क्या आप ऑर्डर नंबर एक बार दोहरा कर बता सकते हैं?"
```

Only English is reviewed by a native speaker so far. If you speak Hindi, Arabic, Japanese or
Spanish, a review is the most useful contribution you can make. See [docs/scenarios.md](docs/scenarios.md).

## Configuration

Keep a team's setup in `callprobe.yaml` (flags override it; secrets stay in the environment):

```yaml
target: https://agent.example.com/answer
languages: [en, hi, ar, ja, es]
scenarios: [order-readback, barge-in]   # omit for all
scenarios_dir: ./scenarios              # your own scenario files
concurrency: 2                          # Gradium's free plan allows 2 TTS sessions at once
voices: {ar: <gradium voice id>}        # otherwise: flagship defaults, then the voice catalog
thresholds: {latency_ms: 1500, gap_ms: 250, barge_in_ms: 800}
```

| Command | What it does |
|---|---|
| `callprobe run` | Call an agent in every scenario and language, write `report.md`, exit 1 on any failure |
| `callprobe demo` | The same, offline, against the built-in demo agent |
| `callprobe ui` | The web dashboard (`pip install 'callprobe[web]'`) |
| `callprobe report <run dir>` | Re-render the report card from `results.json` |
| `callprobe scenarios` / `languages` | What is available |
| `callprobe voices --language ar` | Gradium catalog voices for a language |

| Environment | |
|---|---|
| `GRADIUM_API_KEY` | required for real runs |
| `GRADIUM_HOST` | `api.gradium.ai` by default |
| `ANTHROPIC_API_KEY` | optional, enables the `task` check (`pip install 'callprobe[judge]'`) |
| `CALLPROBE_JUDGE_MODEL` | judge model, `claude-opus-5-5` by default |

## Use it in CI

`callprobe run` exits `1` when any call fails, so it can gate a deploy. Add the report card to
the job summary:

```yaml
- run: pip install "callprobe @ git+https://github.com/mahekara28/callprobe.git"
- run: callprobe run --target "$AGENT_ANSWER_URL" --languages all
  env:
    GRADIUM_API_KEY: ${{ secrets.GRADIUM_API_KEY }}
- if: always()
  run: cat callprobe-results/*/report.md >> "$GITHUB_STEP_SUMMARY"
```

## Project structure

```
src/callprobe/
├── cli.py            the `callprobe` command
├── runner.py         scenario x language matrix, concurrency, progress events
├── emulator.py       plays Vobiz on one call, in real time
├── recording.py      the call timeline and the playback model
├── protocol.py       every Vobiz <Stream> event
├── answer.py         reads an agent's <Stream> from its answer URL
├── gradium/          TTS, STT, voice selection, audio cache
├── checks/           language, latency, gaps, barge_in, readback, task
├── scenarios/        built-in scenarios (YAML)
├── results.py        results.json and call audio
├── report.py         markdown report card
├── web/              FastAPI dashboard (static, no build step)
└── demo/             offline demo agent and simulated speech
tests/                pytest; fakes for Gradium and agents in tests/fakes/
docs/                 architecture, checks, scenarios
```

## Development

```bash
git clone https://github.com/mahekara28/callprobe.git && cd callprobe
make install   # .venv, editable install with dev tools, pre-commit hooks
make check     # ruff, mypy --strict, pytest: exactly what CI runs
```

The test suite needs no API keys and places no calls. It runs against a local server that speaks
Gradium's real WebSocket protocol, fake agents that misbehave on purpose, and the real emulator.
See [CONTRIBUTING.md](CONTRIBUTING.md) and [AGENTS.md](AGENTS.md).

## Status and limits

- **Tested offline, end to end.** Everything runs in CI against faithful fakes of Gradium's
  protocol and Vobiz's stream, and against the demo agent. The first run against the live Gradium
  API and a real Vobiz agent is the next milestone; please open an issue with what you find.
- **Emulated line, not the PSTN.** callprobe connects to your agent's media socket the way
  Vobiz does, so it does not measure carrier latency or real line noise.
- **Scenario text needs native review** in every language except English.
- **Gradium plan limits apply.** The free plan allows 2 concurrent TTS sessions and 1,500
  characters per session; keep `concurrency` low on a free key. Caller audio is cached, so
  re-runs cost nothing for TTS.

---

<sub>callprobe is an independent open-source project built on Vobiz telephony and Gradium speech
models. It is not affiliated with or endorsed by either. MIT licensed.</sub>
