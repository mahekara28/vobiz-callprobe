# Checks

Every call gets six scores. Each returns `pass`, `fail`, `skip` (not applicable) or `error` (the
check itself broke), a headline value where one makes sense, and a one-line reason. A call's
overall result is its worst score: error, then fail, then pass, then skip.

| Check | Question | Default limit | Applies when |
|---|---|---|---|
| [`language`](#language) | Did it answer in the caller's language? | - | always |
| [`latency`](#latency) | How long until the caller hears the agent? | 1500 ms | always |
| [`gaps`](#gaps) | Does it go silent mid-sentence? | 250 ms | always |
| [`barge_in`](#barge_in) | Does it stop when interrupted? | 800 ms | the scenario interrupts |
| [`readback`](#readback) | Did it say the number back correctly? | exact | the scenario has `expect.digits` |
| [`task`](#task) | Did the conversation reach the goal? | judge | a judge is configured |

Change limits in `callprobe.yaml`:

```yaml
thresholds: {latency_ms: 1200, gap_ms: 200, barge_in_ms: 600}
```

## language

Each reply is transcribed by Gradium with `language: "any"`, so the transcript is never nudged
towards the expected answer. The reply's language is then identified without a model:

1. **By script**: Devanagari is Hindi, Arabic script is Arabic, Hangul is Korean, and kana or
   kanji is Japanese.
2. **By function words** for the 11 Latin-script languages: the most common short words ("the",
   "und", "och", "ikke", …) separate them well, even in one sentence.

Replies too short to call ("Okay.") are left out rather than guessed. The greeting is not
judged: an agent speaks it in its configured language before it has heard the caller.

> **Fails like:** `expected ja, heard turn 2 in en`

## latency

From the caller's last audio frame to the first frame of the reply louder than −45 dBFS. An
agent that sends a few hundred milliseconds of silence first does not get credit for it, because
the caller does not either. Reported as the worst turn, with the median in the reason.

> **Fails like:** `worst 2265 ms, median 1890 ms (limit 1500 ms)` or `no reply to caller turn 2`

## gaps

Agents stream replies while generating them. If the next chunk arrives after the previous one
has finished playing, the caller hears dead air mid-sentence. Jitter under 60 ms is ignored.

> **Fails like:** `longest gap 700 ms (limit 250 ms): audio arrived late`

## barge_in

A scenario turn with `interrupt_after_ms` cuts in that long after the agent's reply starts. The
check measures how long the agent's audio kept playing after the caller started talking: until
`clearAudio` if the agent sent one, or until the end of everything it had queued if not. If the
agent had already finished before the cut-in, the check is skipped.

> **Fails like:** `kept talking 4486 ms after the caller cut in; never sent clearAudio`

## readback

The transcript of each reply is reduced to a digit stream: digit words in all 15 languages,
ASCII digits, and native numerals (`٤٨٢١٣`, `४८२१३`, `四八二一三`, `４８２１３`) all count.
The check passes if any single reply contains every expected digit string. It is judged per
reply, so digits from two different replies never join into a false match. A number spoken as a
quantity ("forty-eight thousand two hundred thirteen") fails on purpose: on a phone line, that is
not how a reference number should be read back.

Japanese has no spaces between words, and single kana such as `に` double as particles. A group
of kana counts as a read-out number only if it splits *completely* into digit words.

> **Fails like:** `expected 48213; agent said 48218`

## task

The only check that needs judgement. The judge sees the scenario's `goal` and the conversation
(caller lines and the agent's transcribed replies, in order) and returns a strict JSON verdict.

The default judge is Claude through the official `anthropic` SDK (`pip install 'callprobe[judge]'`,
`ANTHROPIC_API_KEY`), using structured outputs (`output_config.format`) at low effort, with
server-side refusal fallback. Set `CALLPROBE_JUDGE_MODEL` to change the model. Without
credentials the check is skipped, never guessed; `--no-judge` skips it explicitly.

> **Fails like:** `The agent confirmed Thursday but never gave a time.`

## Writing a new check

A check is a class with a `name` and an `async run(ctx) -> CheckResult`. `ctx` holds the
scenario, the language, the call timeline and the transcripts. Read timings from
`ctx.recording` so every check agrees on the numbers. Add it to `default_checks()`, add a column
label in `report.py`, and test it with hand-built recordings from `tests/checks_helpers.py`: one
call that passes and one that fails.
