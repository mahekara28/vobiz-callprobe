from callprobe import results, scenarios
from callprobe.checks.base import Status
from callprobe.emulator import Timing
from callprobe.runner import GradiumSpeech, RunConfig, run_matrix
from tests.fakes.agent import FakeAgent

FAST = Timing(greeting_timeout_s=2, reply_timeout_s=3, quiet_s=0.5)


def order_scenario():
    return scenarios.parse(
        {
            "id": "order",
            "title": "Order",
            "goal": "Reads back 482.",
            "expect": {"digits": ["482"]},
            "locales": {
                "en": {"turns": [{"say": "My order is four eight two.", "pause_ms": 100}]},
                "hi": {"turns": [{"say": "मेरा ऑर्डर चार आठ दो है।", "pause_ms": 100}]},
            },
        }
    )


async def test_run_matrix_end_to_end(tmp_path, fake_gradium):
    agent = await FakeAgent(
        gradium=fake_gradium,
        greeting="Hello, how can I help?",
        reply=lambda turn: "Sure, your order is four eight two.",
    ).start()
    events = []
    config = RunConfig(
        target=agent.url,
        scenarios=[order_scenario()],
        languages=["en", "hi", "ja"],  # ja has no locale in this scenario: not run
        out_dir=tmp_path / "out",
        cache_dir=tmp_path / "cache",
        timing=FAST,
        concurrency=2,
    )
    try:
        run = await run_matrix(config, GradiumSpeech(fake_gradium.config), on_event=events.append)
    finally:
        await agent.stop()

    assert [c.key for c in run.cases] == ["order/en", "order/hi"]
    en, hi = run.cases
    assert en.status is Status.PASS, en.checks
    assert en.check("readback").status is Status.PASS
    assert en.check("task").status is Status.SKIP  # no judge
    # the fake agent always answers in English, which the Hindi case must catch
    assert hi.status is Status.FAIL
    assert hi.check("language").detail == "expected hi, heard turn 1 in en"

    run_dir = tmp_path / "out" / run.id
    assert results.load(run_dir) == run
    for name in ("caller-1", "agent-greeting", "agent-1"):
        assert (run_dir / en.audio[name]).exists()
    texts = [t.text for t in en.turns]
    assert texts[0] == "Hello, how can I help?"
    assert "My order is four eight two." in texts

    kinds = [e["type"] for e in events]
    assert kinds[0] == "run_started" and kinds[-1] == "run_finished"
    assert kinds.count("case_finished") == 2
    assert events[-1]["summary"] == {"pass": 1, "fail": 1, "skip": 0, "error": 0}


async def test_run_records_errors_instead_of_crashing(tmp_path, fake_gradium):
    config = RunConfig(
        target="ws://127.0.0.1:9/media/nothing-listens-here",
        scenarios=[order_scenario()],
        languages=["en"],
        out_dir=tmp_path / "out",
        cache_dir=tmp_path / "cache",
        timing=FAST,
    )
    run = await run_matrix(config, GradiumSpeech(fake_gradium.config))
    (case,) = run.cases
    assert case.status is Status.ERROR
    assert case.error


async def test_caller_audio_is_cached_across_runs(tmp_path, fake_gradium):
    agent = await FakeAgent(gradium=fake_gradium).start()
    config = RunConfig(
        target=agent.url,
        scenarios=[order_scenario()],
        languages=["en"],
        out_dir=tmp_path / "out",
        cache_dir=tmp_path / "cache",
        timing=FAST,
    )
    try:
        await run_matrix(config, GradiumSpeech(fake_gradium.config))
        first = len(fake_gradium.tts_requests)
        await run_matrix(config, GradiumSpeech(fake_gradium.config))
    finally:
        await agent.stop()
    assert first == 1
    assert len(fake_gradium.tts_requests) == 1
