# Contributing to callprobe

Thanks for helping make phone voice agents work for more callers. The most useful contributions
are new scenarios, native-speaker review of scenario text, and new checks.

## Set up

```bash
git clone https://github.com/mahekara28/callprobe.git
cd callprobe
make install    # .venv, editable install with dev tools, pre-commit hooks
make check      # lint, strict types and tests: the same as CI
```

The test suite needs no API keys and places no calls. It runs against a fake agent, a fake
Gradium server and a fake Vobiz stream, all in-process.

## Workflow

1. Open an issue first for anything bigger than a small fix, so we can agree on the approach.
2. Branch from `main` with a short descriptive name: `feat/hindi-numbers`, `fix/barge-in-timing`,
   `docs/scenario-guide`.
3. Keep commits small and coherent. Use [Conventional Commits](https://www.conventionalcommits.org/):
   `feat(checks): ...`, `fix(emulator): ...`, `docs: ...`, `test: ...`, `ci: ...`, `chore: ...`.
4. Run `make check` before you push. Add or update tests next to the behaviour you change, and
   cover failures and edge cases, not only the happy path.
5. Open a pull request using the template. CI must pass before merge. We merge with merge commits
   and do not rewrite published history.

## Adding or reviewing a language

Scenario text lives in `scenarios/*.yaml`, one block per language. If you are a native speaker:

- Make the caller lines sound like a real person on the phone, not a textbook.
- Write numbers the way a caller would say them (for example, digit by digit for order numbers).
- Mark the scenario `reviewed: true` for your language in the same pull request.

## Adding a check

A check takes one finished call and returns pass, fail, skip or error with a value and a short
reason. See `src/callprobe/checks/` and `docs/checks.md`. A new check needs unit tests with a
recorded call that passes and one that fails.

## Reporting a bug

Use the bug report template and attach the `results.json` from the run if you can. It contains
timings and transcripts but no credentials.
