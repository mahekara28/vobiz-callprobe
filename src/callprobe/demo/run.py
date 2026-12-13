"""Run the full callprobe pipeline against the demo agent, offline."""

from __future__ import annotations

from pathlib import Path

from callprobe import scenarios
from callprobe.demo.agent import DemoAgent
from callprobe.demo.speech import SimulatedSpeech
from callprobe.emulator import Timing
from callprobe.results import RunResult
from callprobe.runner import EventSink, RunConfig, Runner

DEMO_LANGUAGES = ["en", "hi", "ar", "ja", "es"]


def demo_config(
    out_dir: Path = Path("callprobe-results"),
    languages: list[str] | None = None,
    scenario_ids: list[str] | None = None,
    concurrency: int = 5,
) -> RunConfig:
    return RunConfig(
        target="demo://callprobe-demo-agent",
        scenarios=scenarios.select(scenarios.builtin(), scenario_ids),
        languages=languages or DEMO_LANGUAGES,
        out_dir=out_dir,
        # No disk cache: simulated speech is free, and the demo agent only recognises clips
        # synthesized in this process, so cached audio from an earlier run would be unheard.
        cache_dir=None,
        concurrency=concurrency,
        timing=Timing(greeting_timeout_s=4, reply_timeout_s=6, quiet_s=0.8),
        demo=True,
    )


async def run_demo(
    config: RunConfig, on_event: EventSink | None = None, run_id: str | None = None
) -> RunResult:
    """Start the demo agent, run ``config`` against it, stop the agent."""
    speech = SimulatedSpeech()
    agent = await DemoAgent(speech).start()
    try:
        config.target = agent.url
        runner = Runner(config, speech, judge=None, on_event=on_event, run_id=run_id)
        runner.run.target = "demo agent (simulated)"
        return await runner.execute()
    finally:
        await agent.stop()
