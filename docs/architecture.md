# Architecture

callprobe is one small server between three services. It places a call through Vobiz, carries
the call's audio between Vobiz and Gradium, and asks Claude what to say.

## The call, end to end

```mermaid
sequenceDiagram
    autonumber
    participant B as Page
    participant S as callprobe server
    participant V as Vobiz
    participant P as Your phone
    B->>S: POST /api/calls {to, language, agent}
    S->>V: POST /api/v1/Account/{auth_id}/Call/
    V->>P: rings
    P-->>V: picks up
    V->>S: POST /vobiz/answer/{id}
    S-->>V: <Stream bidirectional="true" keepCallAlive="true">wss://…/vobiz/media/{id}
    V->>S: WebSocket /vobiz/media/{id}: start, then media every 20 ms
    S-->>B: server-sent events: answered, caller, agent, …
    P-->>V: hangs up
    V->>S: closes the WebSocket
    V->>S: POST /vobiz/hangup/{id} (HangupCause, Duration)
    S-->>B: ended
```

The server keeps one `Room` per call: its language, voice, system prompt and every event so far.
The page subscribes to `/api/calls/{id}/events`; a late subscriber, or a refreshed page, gets the
backlog first and then live events.

## Vobiz

| What | Wire format |
|---|---|
| Place a call | `POST https://api.vobiz.ai/api/v1/Account/{auth_id}/Call/`, headers `X-Auth-ID`, `X-Auth-Token`, JSON `from`, `to`, `answer_url`, `answer_method`, `hangup_url`, `hangup_method` |
| Answer | XML `<Response><Stream bidirectional="true" audioTrack="inbound" keepCallAlive="true" contentType="audio/x-mulaw;rate=8000">wss://…</Stream></Response>` |
| Vobiz → callprobe | `start` (`start.streamId`), `media` (`media.payload`, base64 mu-law, 160 bytes), `playedStream` (`name` of a checkpoint), `clearedAudio` |
| callprobe → Vobiz | `playAudio` (`media.contentType`, `sampleRate`, `payload`), `checkpoint` (`streamId`, `name`), `clearAudio` (`streamId`) |
| End | Vobiz closes the socket (there is no inbound `stop`), then POSTs the hangup URL |

`keepCallAlive` holds the call open for as long as the socket is; when callprobe closes it (the
5-minute limit) the call ends. A bidirectional stream carries only the caller's track, so the
agent never hears itself.

## Gradium

Both endpoints take an `x-api-key` header, a `setup` message first, and reply `ready`.

| | Setup | In | Out |
|---|---|---|---|
| STT `wss://api.gradium.ai/api/speech/asr` | `input_format: "ulaw_8000"`, `json_config.language` | `audio` (base64, 80 ms chunks) | `text` (`start_s`), `end_text` (`stop_s`), `step` every 80 ms with `vad: [{horizon_s, inactivity_prob}]` |
| TTS `wss://api.gradium.ai/api/speech/tts` | `voice_id`, `output_format: "ulaw_8000"` | `text` (whole words), `end_of_stream` | `audio` (base64 mu-law), `end_of_stream` |

What the live API showed, and what callprobe does about it:

- **STT words lag the audio by about 0.8 s** (`delay_in_frames: 10` in `ready`); the `vad`
  estimate does not. `LiveCall` drafts a reply when `inactivity_prob` (0.5 s horizon) passes 0.9
  but plays nothing until 10 steps pass with no new word.
- **Japanese comes back one character per word, with spaces inside words** (`"し こ ま"`).
  `close_unspaced_gaps` removes spaces between characters of unspaced scripts.
- **TTS joins `text` messages with a space**, so `SpeechStream.feed` only sends whole words.
- **Opening a TTS socket costs a few hundred milliseconds.** `SpeechPool` keeps one open and
  replaces it if it has been idle for 15 s.
- **TTS has no language field**: the voice decides the language. `languages.py` holds a default
  voice for six languages; the others are chosen from the voice catalog when a call starts.

## Claude

`ClaudeBrain` streams each reply with the official `anthropic` SDK
(`client.beta.messages.stream`), `effort: "low"`, at most 400 tokens, and server-side fallbacks
(`server-side-fallback-2026-07-01`, `fallbacks: "default"`), so a declined turn is retried
instead of leaving the caller in silence. The conversation opens with a `[call connected]` user
message, so the greeting is written in the call's language too. The system prompt
(`agents.system_prompt`) pins the language and the style of speech: short spoken sentences, no
lists or symbols, numbers said the way a person says them.

## Turn taking, precisely

```mermaid
stateDiagram-v2
    [*] --> Listening
    Listening --> Drafting: words, and inactivity ≥ 0.9
    Drafting --> Listening: a new word (draft dropped, nothing was played)
    Drafting --> Speaking: 10 steps with no new word
    Speaking --> Listening: playedStream for this turn's checkpoint
    Speaking --> Listening: you talk (reply cancelled, clearAudio)
```

A turn that was cut off before the agent said anything leaves no assistant message, so the next
thing you say is joined to it: Claude sees one turn, not two.

## Timing

`LiveCall` places your last word on the wall clock as *time of the first audio frame + the
word's `stop_s`*. That holds because Vobiz sends audio in real time and callprobe forwards it
to Gradium as it arrives. For each turn it reports `hear_ms` (last word → judged done),
`think_ms` (judged done → Claude's first text), `speak_ms` (first text → first audio frame sent)
and `total_ms`. Audio is "sent" when it is handed to Vobiz; the phone network adds its own delay
on top, the same for every turn.

## Exposure

`callprobe --tunnel` runs `cloudflared tunnel --url http://127.0.0.1:8787`, a quick tunnel with
a random `*.trycloudflare.com` address. Any request that arrived through a proxy carries
`cf-ray` or `x-forwarded-for`; the server answers those only on `/vobiz/*`. Call ids are
`uuid4().hex`, a media socket can be opened once per call, and an unknown or finished call gets
`<Hangup/>`.
