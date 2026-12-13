"""The ``callprobe`` command.

    callprobe run --target http://127.0.0.1:5050/answer --languages hi,ar,ja
    callprobe report callprobe-results/20261213-193005
    callprobe scenarios | languages | voices --language ar

``run`` exits 1 when any call fails or errors, so it can gate a deploy in CI.
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

from callprobe import __version__, languages, report, results, scenarios
from callprobe.checks import AnthropicJudge, Status
from callprobe.config import ConfigError, find_and_load, load_dotenv
from callprobe.gradium import GradiumConfig, GradiumError
from callprobe.gradium import voices as gradium_voices
from callprobe.runner import GradiumSpeech, RunConfig, print_event, run_matrix


def _voice_overrides(values: list[str]) -> dict[str, str]:
    out = {}
    for value in values:
        code, sep, voice = value.partition("=")
        if not sep or not voice:
            raise ConfigError(f"--voice expects LANG=VOICE_ID, got {value!r}")
        out[languages.get(code).code] = voice.strip()
    return out


def _load_scenarios(extra_dir: Path | None, ids: list[str]) -> list[scenarios.Scenario]:
    available = scenarios.builtin()
    if extra_dir is not None:
        mine = scenarios.load_dir(extra_dir)
        by_id = {s.id: s for s in available}
        by_id.update({s.id: s for s in mine})  # a local scenario replaces a built-in one
        available = list(by_id.values())
    return scenarios.select(available, ids or None)


def cmd_run(args: argparse.Namespace) -> int:
    file_cfg = find_and_load(args.config)
    target = args.target or file_cfg.target
    if not target:
        raise ConfigError("no target: pass --target or set `target:` in callprobe.yaml")
    lang_value = args.languages or ",".join(file_cfg.languages) or "en,hi,ar,ja,es"
    langs = [lang.code for lang in languages.parse_list(lang_value)]
    ids = [s for s in (args.scenarios or "").split(",") if s] or file_cfg.scenarios
    chosen = _load_scenarios(args.scenarios_dir or file_cfg.scenarios_dir, ids)
    config = RunConfig(
        target=target,
        scenarios=chosen,
        languages=langs,
        out_dir=args.out,
        voices={**file_cfg.voices, **_voice_overrides(args.voice)},
        concurrency=args.concurrency or file_cfg.concurrency or 1,
        via_answer_host=args.via_answer_host,
        thresholds=file_cfg.thresholds,
    )
    judge = None if args.no_judge else AnthropicJudge.from_env()
    if judge is None and not args.no_judge:
        print("note: no ANTHROPIC_API_KEY, so the task check is skipped", file=sys.stderr)
    speech = GradiumSpeech(GradiumConfig.from_env())
    run = asyncio.run(run_matrix(config, speech, judge, print_event))
    run_dir = config.out_dir / run.id
    path = report.write(run, run_dir)
    print(f"report: {path}")
    bad = sum(1 for c in run.cases if c.status in (Status.FAIL, Status.ERROR))
    return 1 if bad else 0


def cmd_demo(args: argparse.Namespace) -> int:
    from callprobe.demo.run import DEMO_LANGUAGES, demo_config, run_demo

    langs = [lang.code for lang in languages.parse_list(args.languages)] if args.languages else None
    unknown = [code for code in langs or [] if code not in DEMO_LANGUAGES]
    if unknown:
        raise ConfigError(f"the demo agent speaks {', '.join(DEMO_LANGUAGES)}, not {unknown[0]}")
    ids = [s for s in (args.scenarios or "").split(",") if s] or None
    config = demo_config(args.out, langs, ids, args.concurrency)
    print("demo mode: simulated agent and simulated speech, no API keys or calls")
    run = asyncio.run(run_demo(config, print_event))
    path = report.write(run, config.out_dir / run.id)
    print(f"report: {path}")
    return 0  # the demo agent fails some checks on purpose


def cmd_ui(args: argparse.Namespace) -> int:
    try:
        import uvicorn

        from callprobe.web.server import create_app
    except ImportError:
        hint = "the dashboard needs the web extra: pip install 'callprobe[web]'"
        raise ConfigError(hint) from None
    url = f"http://{args.host}:{args.port}"
    print(f"callprobe dashboard on {url}  (results in {args.out}/, Ctrl+C to stop)")
    if args.host not in ("127.0.0.1", "localhost"):
        warning = "warning: the dashboard can start billed runs; do not expose it publicly"
        print(warning, file=sys.stderr)
    if args.open:
        import webbrowser

        webbrowser.open(url)
    uvicorn.run(create_app(args.out), host=args.host, port=args.port, log_level="warning")
    return 0


def cmd_report(args: argparse.Namespace) -> int:
    run = results.load(args.run_dir)
    if args.stdout:
        print(report.to_markdown(run), end="")
    else:
        print(report.write(run, args.run_dir if args.run_dir.is_dir() else args.run_dir.parent))
    return 0


def cmd_scenarios(args: argparse.Namespace) -> int:
    for s in _load_scenarios(args.scenarios_dir, []):
        langs = ", ".join(f"{code}{'' if loc.reviewed else '*'}" for code, loc in s.locales.items())
        print(f"{s.id:18} {s.title}  [{langs}]")
    print("\n* not yet reviewed by a native speaker")
    return 0


def cmd_languages(args: argparse.Namespace) -> int:
    for lang in languages.LANGUAGES.values():
        voice = lang.default_voice or "(from the Gradium catalog)"
        print(f"{lang.code:3} {lang.name:11} {lang.native:12} {lang.script:11} voice {voice}")
    return 0


def cmd_voices(args: argparse.Namespace) -> int:
    code = languages.get(args.language).code
    catalog = asyncio.run(gradium_voices.fetch_catalog(GradiumConfig.from_env()))
    matches = [v for v in catalog if v.language == code]
    matches.sort(key=lambda v: (not v.for_customer_service, v.name))
    for v in matches[: args.limit]:
        tag = "  customer-service" if v.for_customer_service else ""
        print(f"{v.uid:20} {v.name}{tag}")
    if not matches:
        print(f"no catalog voices for {code}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="callprobe",
        description="Test phone voice agents on Vobiz in every language Gradium speaks.",
    )
    parser.add_argument("--version", action="version", version=f"callprobe {__version__}")
    sub = parser.add_subparsers(dest="command")

    run = sub.add_parser("run", help="call an agent in every scenario and language, and score it")
    run.add_argument("--target", help="agent answer URL (http/https) or media socket (ws/wss)")
    run.add_argument("--languages", help="comma-separated codes, or 'all' (default en,hi,ar,ja,es)")
    run.add_argument("--scenarios", help="comma-separated scenario ids (default: all)")
    run.add_argument("--scenarios-dir", type=Path, help="folder with extra scenario YAML files")
    run.add_argument("--voice", action="append", default=[], metavar="LANG=VOICE_ID")
    run.add_argument("--concurrency", type=int, help="calls at once (Gradium free plan: 2)")
    run.add_argument(
        "--via-answer-host",
        action="store_true",
        help="connect to the media socket on the answer URL's host (skip the agent's tunnel)",
    )
    run.add_argument("--out", type=Path, default=Path("callprobe-results"))
    run.add_argument("--config", type=Path, help="config file (default ./callprobe.yaml)")
    run.add_argument("--no-judge", action="store_true", help="skip the task-completion check")
    run.set_defaults(func=cmd_run)

    demo = sub.add_parser("demo", help="run against the built-in demo agent, offline, no keys")
    demo.add_argument("--languages", help="any of en,hi,ar,ja,es (default all five)")
    demo.add_argument("--scenarios", help="comma-separated scenario ids (default: all)")
    demo.add_argument("--concurrency", type=int, default=5)
    demo.add_argument("--out", type=Path, default=Path("callprobe-results"))
    demo.set_defaults(func=cmd_demo)

    ui = sub.add_parser("ui", help="open the web dashboard (needs callprobe[web])")
    ui.add_argument("--host", default="127.0.0.1")
    ui.add_argument("--port", type=int, default=8787)
    ui.add_argument("--out", type=Path, default=Path("callprobe-results"))
    ui.add_argument("--open", action="store_true", help="open it in your browser")
    ui.set_defaults(func=cmd_ui)

    rep = sub.add_parser("report", help="re-render report.md for a finished run")
    rep.add_argument("run_dir", type=Path)
    rep.add_argument("--stdout", action="store_true", help="print instead of writing report.md")
    rep.set_defaults(func=cmd_report)

    scen = sub.add_parser("scenarios", help="list scenarios and their languages")
    scen.add_argument("--scenarios-dir", type=Path)
    scen.set_defaults(func=cmd_scenarios)

    sub.add_parser("languages", help="list the 15 languages and default voices").set_defaults(
        func=cmd_languages
    )

    voices = sub.add_parser("voices", help="list Gradium catalog voices for a language")
    voices.add_argument("--language", required=True)
    voices.add_argument("--limit", type=int, default=20)
    voices.set_defaults(func=cmd_voices)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if not getattr(args, "func", None):
        parser.print_help()
        return 0
    load_dotenv()
    try:
        code: int = args.func(args)
    except (
        ConfigError,
        GradiumError,
        scenarios.ScenarioError,
        languages.UnknownLanguageError,
    ) as exc:
        print(f"callprobe: {exc}", file=sys.stderr)
        return 2
    except FileNotFoundError as exc:
        print(f"callprobe: {exc}", file=sys.stderr)
        return 2
    return code


if __name__ == "__main__":
    sys.exit(main())
