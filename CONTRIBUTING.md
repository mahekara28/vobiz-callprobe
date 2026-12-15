# Contributing to callprobe

Thanks for helping voice agents work for more callers. Useful contributions: new ready-made
jobs, better prompts for a language you speak natively, latency improvements, and bug reports
from real calls.

## Set up

```bash
git clone https://github.com/mahekara28/vobiz-callprobe.git
cd vobiz-callprobe
make install    # .venv, editable install with dev tools, pre-commit hooks
make check      # lint, strict types and tests: the same as CI
```

The test suite needs no API keys and places no calls. It drives a whole call with a fake Vobiz
socket, a fake Gradium server and a scripted Claude, all in-process.

## Workflow

1. Open an issue first for anything bigger than a small fix, so we can agree on the approach.
2. Branch from `main` with a short descriptive name: `feat/arabic-greeting`,
   `fix/barge-in-echo`, `docs/vobiz-setup`.
3. Keep commits small and coherent. Use [Conventional Commits](https://www.conventionalcommits.org/):
   `feat(call): ...`, `fix(vobiz): ...`, `docs: ...`, `test: ...`, `ci: ...`, `chore: ...`.
4. Run `make check` before you push. Add or update tests next to the behaviour you change, and
   cover failures and edge cases, not only the happy path.
5. Open a pull request using the template. CI must pass before merge. We merge with merge commits
   and do not rewrite published history.

## Adding a ready-made job

Jobs live in `src/callprobe/agents.py`. A good one is short, has a clear end, and includes the
things phone agents get wrong: a name, a number to read back, a date or time. Add it to
`AGENTS` and to `tests/test_agents_and_brain.py`.

## Testing with a real call

Real calls are billed and ring a real phone: only call numbers you own. Start with
`make run`, call yourself, and attach the page's timings (or a screenshot) to your pull request
when you change anything on the call path.

## Reporting a bug

Use the bug report template. Say which language and job you used, and paste the timings or the
error the page showed. Never paste keys.
