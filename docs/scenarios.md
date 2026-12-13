# Scenarios

A scenario is what a caller says, in each language, plus what a good agent does. Scenarios are
YAML data, not code, so native speakers can review and add languages without touching Python.

## Built-in scenarios

| id | What it tests | Languages |
|---|---|---|
| `order-readback` | Reading an order number back digit by digit | en, hi, ar, ja, es |
| `appointment` | Staying in the caller's language over a two-turn booking | en, hi, ar, ja, es |
| `barge-in` | Stopping a long answer when the caller cuts in | en, hi, ar, ja, es |

`callprobe scenarios` lists them. A `*` marks text not yet reviewed by a native speaker; only
English is reviewed today.

## Format

```yaml
id: order-readback                 # unique; also the folder name in results
title: Read back an order number
description: >                     # shown in the dashboard
  The caller gives an order number digit by digit and asks the agent to repeat it.
goal: >                            # what a correct agent achieves; the task judge reads this
  The agent repeats the order number 4-8-2-1-3 back to the caller correctly.
expect:
  digits: ["48213"]                # optional: enables the read-back check
locales:
  en:
    reviewed: true                 # a native speaker has checked this text
    turns:
      - say: "Hi, I'm calling about my order. The order number is four, eight, two, one, three."
      - say: "Could you read the order number back to me, please?"
        pause_ms: 800              # silence after the agent finishes, default 600
  hi:
    turns:
      - say: "नमस्ते, मैं अपने ऑर्डर के बारे में कॉल कर रही हूँ। …"
      - say: "क्या आप ऑर्डर नंबर एक बार दोहरा कर बता सकते हैं?"
```

A turn with `interrupt_after_ms` does not wait for the agent: it starts talking that long after
the agent's reply began, which is what the barge-in check measures. The first turn cannot
interrupt.

The loader rejects mistakes with a precise message: unknown languages, empty turns, unknown
fields, locales with different numbers of turns, and non-ASCII digits in `expect.digits`.

## Your own scenarios

Put YAML files in a folder and point callprobe at it. A file with the same `id` as a built-in
scenario replaces it.

```bash
callprobe run --target https://agent.example.com/answer --scenarios-dir ./scenarios
```

or in `callprobe.yaml`: `scenarios_dir: ./scenarios`.

## Writing good caller lines

- Write what a person says on the phone, not textbook prose. Short sentences, natural fillers.
- Say numbers the way callers do: digit by digit for references, as words.
- Match grammar to the voice where the language marks gender (Hindi "रही हूँ" for a female
  caller voice, "रहा हूँ" for a male one).
- Keep each turn under about 6 seconds of speech; long monologues hide latency problems.

## Reviewing a language

If you are a native speaker, the most valuable contribution is a review: read every caller
line in your language, fix anything unnatural, and set `reviewed: true` in the same pull
request. Use the "Scenario or language request" issue template to claim a language.
