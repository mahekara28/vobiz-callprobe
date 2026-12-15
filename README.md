<div align="center">

<h1>vobiz-callprobe</h1>

<p><b>Get a phone call from an AI agent, in your language.</b></p>

<p>Type your number, pick one of the 15 languages <a href="https://gradium.ai">Gradium</a> speaks, pick a job.<br>
Your phone rings through <a href="https://vobiz.ai">Vobiz</a>, an AI agent talks to you,<br>
and the page shows how fast it answered every turn.</p>

[![CI](https://img.shields.io/github/actions/workflow/status/mahekara28/vobiz-callprobe/ci.yml?branch=main&style=flat-square&label=CI&labelColor=17130F&color=E83C00)](https://github.com/mahekara28/vobiz-callprobe/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/python-3.10%E2%80%933.13-E83C00?style=flat-square&labelColor=17130F)
![Languages](https://img.shields.io/badge/languages-15-E86A00?style=flat-square&labelColor=17130F)
![License](https://img.shields.io/badge/license-MIT-F5EEEA?style=flat-square&labelColor=17130F)

<p>
  <a href="#run-it"><b>Run it</b></a> &nbsp;·&nbsp;
  <a href="#how-it-works"><b>How it works</b></a> &nbsp;·&nbsp;
  <a href="#what-the-numbers-mean"><b>The numbers</b></a> &nbsp;·&nbsp;
  <a href="#develop"><b>Develop</b></a>
</p>

<img src="docs/media/make-a-call.gif" alt="The vobiz-callprobe page: pick Hindi and Book a table, press Call me, and the page starts ringing your phone" width="780">

</div>

<br>

## See it in action

<table>
  <tr>
    <td width="50%" valign="top">
      <img src="docs/media/live-call.gif" alt="A real call in Hindi: Mahek on the phone, the conversation appearing word by word">
      <p><b>A real call, in Hindi.</b> The agent books a table for four, and every line appears as it is spoken. <sub>From the demo video; the transcript panel there is re-created from the call audio.</sub></p>
    </td>
    <td width="50%" valign="top">
      <img src="docs/media/every-reply.gif" alt="The live transcript with per-reply timing, and one reply broken into hear, think and speak">
      <p><b>Every reply, timed.</b> 2.6 s from the moment you stop talking to the agent's first word: 1.3 s hear, 0.9 s think, 0.4 s speak. Measured on a real call.</p>
    </td>
  </tr>
  <tr>
    <td width="50%" valign="top">
      <img src="docs/media/built-for-you.gif" alt="Six cards: places the call, streams the audio, hears and speaks, takes turns, writes the replies, times every reply">
      <p><b>The whole pipeline is already built.</b> Call placement, two-way audio, streaming speech, turn-taking with barge-in, replies and timing.</p>
    </td>
    <td width="50%" valign="top">
      <img src="docs/media/languages.gif" alt="The 15 languages, and the Hindi agent using the feminine सकती हूँ rather than सकता हूँ">
      <p><b>15 languages, spoken properly.</b> A female voice talks about itself in the feminine, so the Hindi agent says <i>सकती हूँ</i>, never <i>सकता हूँ</i>.</p>
    </td>
  </tr>
</table>

## Why

A voice agent that sounds great in an English demo can fall apart on a real phone line in Hindi
or Arabic: it answers too slowly, mangles a number, or talks over the caller. The only way to
know is to call it. vobiz-callprobe makes that a 30-second job: one form, one button, a real
call, and the timing of every reply broken into **hearing**, **thinking** and **speaking**, so you
can see where the seconds go.

## Run it

You need Python 3.10+, accounts at Gradium, Vobiz and Google AI Studio (or Anthropic), and
[cloudflared](https://developers.cloudflare.com/cloudflare-one/connections/connect-networks/downloads/)
for a free tunnel.

```bash
git clone https://github.com/mahekara28/vobiz-callprobe && cd vobiz-callprobe
make install                 # .venv with callprobe and dev tools
cp .env.example .env         # fill in the keys below
brew install cloudflared     # or see Cloudflare's downloads page
make run                     # opens http://127.0.0.1:8787
```

| Setting | Where to get it |
|---|---|
| `GRADIUM_API_KEY` | [gradium.ai](https://gradium.ai) → API keys |
| `GEMINI_API_KEY` (free) | [aistudio.google.com](https://aistudio.google.com) → Get API key |
| or `ANTHROPIC_API_KEY` | run `ant auth login` once instead, or create a key in the Claude Console |
| `VOBIZ_AUTH_ID`, `VOBIZ_AUTH_TOKEN` | Vobiz console → **Voice → Voice Applications → Overview** |
| `VOBIZ_FROM_NUMBER` | Vobiz console → **Phone Numbers**: a number you bought, with its country code |

If anything is missing, the page lists it instead of the form.

> [!TIP]
> Everything but the phone call can be free: Gradium and Gemini both have free tiers, and the
> tunnel is free. A new Vobiz account comes with ₹25 of credit and a shared trial number.

<details>
<summary><b>Setting up Vobiz, step by step</b></summary>

<br>

A new Vobiz account is an empty phone line: nothing happens until you give it a number to call
from. callprobe does the rest.

1. Sign up at [console.vobiz.ai](https://console.vobiz.ai). New accounts get ₹25 of credit.
2. **Phone Numbers → Buy**: pick a number. This is the caller ID your phone will show.
3. **Voice → Voice Applications → Overview**: copy the **Auth ID** and **Auth Token**.
4. Put all three in `.env`. You do **not** need to create a Voice Application or set an answer
   URL: callprobe passes its own answer URL with every call it places.

</details>

## How it works

```mermaid
flowchart LR
    you(["Your phone"])
    subgraph vobiz["Vobiz"]
        api["Call API"]
        line["Phone line<br/>mu-law 8 kHz"]
    end
    subgraph cp["callprobe (your computer)"]
        page["Page<br/>form + live transcript"]
        server["Server"]
        lc["LiveCall"]
    end
    subgraph gradium["Gradium"]
        stt["STT<br/>words + end of turn"]
        tts["TTS<br/>voice per language"]
    end
    claude["Claude<br/>writes each reply"]

    page -- "Call me" --> server
    server -- "POST /Call/" --> api
    api -- "rings" --> you
    you <--> line
    line -- "answer URL, then<br/>Stream WebSocket" --> lc
    lc -- "caller audio" --> stt
    stt -- "words, pause" --> lc
    lc -- "conversation" --> claude
    claude -- "reply, streamed" --> tts
    tts -- "audio, streamed" --> lc
    lc -- "playAudio" --> line
    lc -- "transcript + timing" --> page

    classDef vz fill:#E83C00,stroke:#B02E00,color:#FFFFFF
    classDef gr fill:#1A0F09,stroke:#FF7A3D,color:#F5EEEA
    classDef me fill:#FDF7F3,stroke:#E83C00,color:#17130F
    classDef ext fill:#F5EEEA,stroke:#726863,color:#17130F
    class api,line vz
    class stt,tts gr
    class page,server,lc me
    class you,claude ext
```

1. **Dial.** The page posts your number, language and job. The server asks Vobiz's Call API to
   ring you from your Vobiz number, with an answer URL that points back at callprobe through the
   tunnel.
2. **Connect.** When you pick up, Vobiz fetches the answer URL. callprobe replies with a
   bidirectional `<Stream>`, and Vobiz opens a WebSocket that carries the call's audio both ways
   as 20 ms frames of mu-law 8 kHz.
3. **Listen.** Your voice goes straight to Gradium's live speech-to-text, which returns words and,
   every 80 ms, the probability that you have stopped talking.
4. **Think and speak.** When you stop, Claude writes the reply in the call's language. Each word
   is streamed into Gradium's text-to-speech as it is written, and Gradium's audio is relayed to
   Vobiz as it arrives, so you hear the first words before the reply is finished.
5. **Show.** Every turn goes to the page as it happens, with its timing.

The answer document callprobe hands Vobiz is all it takes to get the call's audio:

```xml
<Response>
  <Stream bidirectional="true" audioTrack="inbound" keepCallAlive="true"
          contentType="audio/x-mulaw;rate=8000">wss://<tunnel>/vobiz/media/<call></Stream>
</Response>
```

Gradium speaks and hears `ulaw_8000`, the exact format a Vobiz line carries, so audio is never
resampled anywhere.

### One turn, in time

```mermaid
sequenceDiagram
    autonumber
    participant P as Phone (Vobiz)
    participant L as LiveCall
    participant S as Gradium STT
    participant C as Claude
    participant T as Gradium TTS
    P->>L: media (your voice)
    L->>S: audio
    S-->>L: words ... then "stopped" ≥ 0.9
    Note over L: hear: your last word → judged done
    L->>C: conversation so far
    C-->>T: reply text, word by word
    Note over L,C: think: judged done → first words
    T-->>L: audio
    Note over L,T: speak: first words → first audio
    L->>P: playAudio frames, then a checkpoint
```

Gradium's words arrive about 0.8 s behind the audio, but its "stopped" estimate does not, so on a
real call it can fire before your last words are transcribed. callprobe therefore drafts the
reply at once but plays nothing until 0.8 s pass with no new word; a late word drops the draft
silently and the turn goes on. Claude takes about that long to start writing, so the wait costs
almost nothing. If you talk over the agent, it stops: the reply is cancelled and a `clearAudio`
drops whatever Vobiz has not played yet.

More detail, including the Vobiz and Gradium wire formats, in
[docs/architecture.md](docs/architecture.md).

## What the numbers mean

Each agent reply on the page carries its total time and three parts:

| Part | From | To | What moves it |
|---|---|---|---|
| **hear** | your last word ends | callprobe judges you done | Gradium's end-of-turn estimate |
| **think** | judged done | Claude's first words | the model and its effort (`CALLPROBE_MODEL`) |
| **speak** | Claude's first words | first audio sent to Vobiz | Gradium TTS start-up (a socket is kept open) |

The bar under the transcript averages them over the call. The greeting shows the time from
pick-up to the agent's first words. With Gemini, callprobe uses `gemini-2.5-flash` with
thinking off (`GEMINI_MODEL` overrides); with Claude, `claude-opus-5-5` at low effort
(`CALLPROBE_MODEL` overrides). Switch brains and compare the **think** column.

## Recordings

Every call is saved on your computer, in `recordings/`: a WAV file with both voices and a JSON
file with the transcript and each reply's timing. The page lists them under **Recent calls**,
where you can play one back, read its transcript, download it or delete it. If you talk over
the agent, the audio Vobiz never played is left out, so the file sounds like the call did.

| Setting | Default | |
|---|---|---|
| `CALLPROBE_RECORD` | `1` | `0` records nothing |
| `CALLPROBE_RECORDINGS` | `recordings` | where the files go |

## Safety and cost

- The tunnel makes your computer reachable from the internet, and the page can place billed
  calls. Requests that come through the tunnel can reach only Vobiz's three callback URLs, each
  behind a random 128-bit call id; the page and its API answer only on `127.0.0.1`.
- One call at a time, and every call ends after 5 minutes.
- Each call costs Vobiz minutes and, beyond their free tiers, Gradium characters and model
  tokens. A call holds two Gradium TTS sessions (one speaking, one kept ready), which is the
  free plan's limit.
- Keys stay in `.env` (git-ignored) and are never sent to the page or written to logs.
- Recordings never leave your computer: they are served only on `127.0.0.1`, and keep only the
  last four digits of the number called. Let anyone you call know that the call is recorded.

## Project layout

```
src/callprobe/
  vobiz.py        place a call; the <Stream> answer document
  recording.py    both sides of a call on one clock, saved as WAV + transcript
  call.py         one live call: turn taking, barge-in, timing
  brain.py        the Brain protocol, Claude (streamed, server-side fallbacks), picking one
  gemini.py       Gemini over its REST streaming API (the free brain)
  agents.py       the three ready-made jobs and the phone-call system prompt
  gradium/        live STT (Listener) and streaming TTS (SpeechPool), voice catalog
  languages.py    the 15 languages and their default voices
  settings.py     .env and what is still missing
  tunnel.py       Cloudflare quick tunnel
  web/            FastAPI server; static/ is plain HTML, CSS and JS
tests/            no keys, no network: fakes for Vobiz, Gradium and Claude
```

## Develop

```bash
make check    # ruff, mypy --strict and pytest: what CI runs on Python 3.10 to 3.13
```

The tests drive `LiveCall` with a fake Vobiz socket, a fake Gradium server that speaks the real
WebSocket protocol, and a scripted Claude, so the whole call loop runs offline in under two
seconds. See [CONTRIBUTING.md](CONTRIBUTING.md) and [AGENTS.md](AGENTS.md).

## License

MIT. callprobe is an independent project and is not affiliated with Vobiz, Gradium or
Anthropic.
