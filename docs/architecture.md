# Architecture

callprobe tests a phone voice agent the way a caller meets it: through a Vobiz media stream.
It never sits inside the agent and never needs the agent's code. Anything that answers a Vobiz
`<Stream>` can be tested.

- [The big picture](#the-big-picture)
- [One call, step by step](#one-call-step-by-step)
- [Components](#components)
- [The timing model](#the-timing-model)
- [Wire formats](#wire-formats)
- [Data on disk](#data-on-disk)
- [Design decisions](#design-decisions)

---

## The big picture

```mermaid
flowchart LR
    subgraph gradium["Gradium"]
        tts["TTS<br/>ulaw_8000"]
        stt["STT<br/>language: any"]
    end
    subgraph cp["callprobe"]
        scen["Scenarios<br/>YAML x 15 languages"]
        runner["Runner<br/>scenario x language"]
        emu["Vobiz emulator<br/>start · media · playedStream"]
        checks["Checks<br/>6 scores per call"]
        out["results.json · WAV<br/>report.md · dashboard"]
    end
    agent(["Your voice agent<br/>/answer + /media"])

    scen --> runner
    runner -- "caller lines" --> tts
    tts -- "mu-law 8 kHz" --> runner
    runner --> emu
    emu <-- "Vobiz &lt;Stream&gt;<br/>20 ms mu-law frames" --> agent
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
    class scen,runner,checks,out probe
    class agent ext
```

Gradium appears twice: its TTS turns each scenario line into a native-sounding caller, and its
STT turns the agent's replies back into text. Both speak `ulaw_8000`, the exact format of a
Vobiz stream, so callprobe never resamples audio.

## One call, step by step

```mermaid
%%{init: {"theme": "base", "themeVariables": {"actorBkg": "#E83C00", "actorTextColor": "#FFFFFF", "actorBorder": "#B02E00", "signalColor": "#726863", "signalTextColor": "#17130F", "noteBkgColor": "#FDF7F3", "noteBorderColor": "#E83C00", "activationBkgColor": "#FFF0E8", "sequenceNumberColor": "#FFFFFF"}}}%%
sequenceDiagram
    autonumber
    participant R as Runner
    participant G as Gradium
    participant E as Emulator (as Vobiz)
    participant A as Agent

    R->>G: TTS each caller line (cached on disk)
    G-->>R: mu-law 8 kHz caller audio
    R->>A: POST /answer (CallUUID, From, To, Direction)
    A-->>R: <Stream bidirectional="true">wss://…/media</Stream>
    R->>E: place the call
    E->>A: start {streamId, callId, mediaFormat}
    loop every 20 ms, on an absolute clock
        E->>A: media (caller audio, or silence)
    end
    A-->>E: playAudio … checkpoint (greeting)
    Note over E: plays it in real time,<br/>then sends playedStream
    E->>A: caller turn 1
    A-->>E: playAudio … checkpoint (reply)
    E->>A: caller cuts in (interrupt_after_ms)
    A-->>E: clearAudio
    E->>A: clearedAudio
    E-->>R: call timeline
    R->>G: STT each agent reply (language: any)
    G-->>R: words with timestamps
    Note over R: run the checks,<br/>save results.json + WAV
```

## Components

| Module | Job | Talks to |
|---|---|---|
| `scenarios.py` + `scenarios/*.yaml` | What the caller says in each language, the goal, digits to read back, when to interrupt | - |
| `languages.py` | The 15 Gradium languages, their scripts and default voices | - |
| `gradium/tts.py` | Scenario text to caller audio (`ulaw_8000`) | Gradium `wss://api.gradium.ai/api/speech/tts` |
| `gradium/stt.py` | Agent audio to words with timestamps (`language: "any"`) | Gradium `wss://api.gradium.ai/api/speech/asr` |
| `gradium/voices.py` | A voice for every language: config, then flagship defaults, then the catalog | Gradium `/api/voices/` |
| `gradium/cache.py` | Caller audio cached as playable WAV, keyed by model, voice and text | disk |
| `answer.py` | POSTs to the answer URL like Vobiz and reads the `<Stream>` URL | agent `/answer` |
| `protocol.py` | Every Vobiz stream event, in one place | - |
| `emulator.py` | Plays Vobiz on one call: sends caller audio in real time, simulates the line | agent media socket |
| `recording.py` | The call timeline and the playback model every check reads | - |
| `checks/` | Six scores, each returning pass, fail, skip or error with a reason | Claude (task judge only) |
| `runner.py` | The scenario x language matrix, concurrency, progress events | all of the above |
| `results.py`, `report.py` | `results.json`, call audio, and the markdown report card | disk |
| `web/` | Dashboard and API over the same runner | browser |
| `demo/` | An offline agent and simulated speech, flawed on purpose | - |

## The timing model

Latency and barge-in are only meaningful if time behaves like a phone line. callprobe makes
three choices to get there:

1. **Caller audio is real time.** One 160-byte frame every 20 ms, scheduled against an absolute
   clock (`t0 + n × 20 ms`), so sleeping never drifts. The agent's voice activity detection sees
   exactly the cadence Vobiz would give it.
2. **Agent audio "plays" in real time.** Agents usually send audio faster than real time. The
   emulator keeps a playback cursor: a chunk starts playing when it arrives or when the previous
   chunk finishes, whichever is later. `clearAudio` cuts the cursor to *now*.
3. **Acknowledgements wait for playback.** `playedStream` for a checkpoint is sent only once
   the audio before it would have finished playing, and is dropped if a `clearAudio` came first.
   An agent that waits for `playedStream` behaves exactly as on a real call.

Everything a check needs is derived from that one timeline in `recording.py`:

| Measure | Definition |
|---|---|
| Reply latency | caller's last frame → first frame of the reply above −45 dBFS (leading silence does not count) |
| Playback gap | a reply chunk that arrives more than 60 ms after the previous one finished playing |
| Barge-in stop | caller starts talking over the agent → `clearAudio`, or the end of queued audio if none |
| Turn ownership | agent audio belongs to the latest caller turn that had ended (or, for an interruption, started) |

## Wire formats

**Vobiz stream** (`protocol.py`), JSON text frames on the media WebSocket:

| Direction | Event | Shape |
|---|---|---|
| Vobiz → agent | `start` | `{"event":"start","start":{"streamId","callId","mediaFormat":{"encoding":"audio/x-mulaw","sampleRate":8000}}}` |
| Vobiz → agent | `media` | `{"event":"media","media":{"payload":"<base64 mu-law>"}}` every 20 ms |
| Vobiz → agent | `playedStream` | `{"event":"playedStream","name":"<checkpoint>"}` |
| Vobiz → agent | `clearedAudio` | `{"event":"clearedAudio"}` |
| agent → Vobiz | `playAudio` | `{"event":"playAudio","media":{"contentType":"audio/x-mulaw","sampleRate":8000,"payload"}}` |
| agent → Vobiz | `checkpoint` | `{"event":"checkpoint","streamId","name"}` |
| agent → Vobiz | `clearAudio` | `{"event":"clearAudio","streamId"}` |

**Gradium** (`gradium/`): connect with `x-api-key`, send `setup` first, wait for `ready`,
stream, send `end_of_stream`, read until the server's `end_of_stream`. Any `error` frame becomes
a `GradiumError` with the server's message and code.

## Data on disk

```
callprobe-results/20261213-202209/
├── results.json              # the run: cases, checks, turns, timings (no credentials)
├── report.md                 # the markdown report card
└── order-readback/ar/
    ├── caller-1.wav          # what the agent heard
    ├── agent-greeting.wav    # what the agent said, per turn
    └── agent-1.wav
.callprobe-cache/<voice>/<sha>.wav   # synthesized caller lines, reused across runs
```

`results.json` is the single input for the markdown report and the dashboard, so any run can be
re-rendered or shared without placing a call again. It is saved after every call, so a stopped
run keeps what it finished.

## Design decisions

- **Black-box, protocol-level testing.** callprobe tests what callers experience, not the agent's
  internals, so it works for any stack on Vobiz (Gemini Live, Pipecat, LiveKit, OpenAI Realtime,
  custom).
- **No resampling anywhere.** Gradium speaks and hears `ulaw_8000`, which is what Vobiz carries.
- **Model-free scoring where it is possible.** Language identification uses Unicode scripts and
  function words; read-back uses digit words in 15 languages and native numerals. Only task
  completion needs judgement, and it is optional.
- **Checks never raise.** A broken agent is a `fail` with a reason; a broken check is an `error`
  that does not hide the others.
- **The demo is a product feature.** Its flaws are tested like features, so the demo always
  shows the failure modes callprobe exists to catch.
