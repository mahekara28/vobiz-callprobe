"""The demo is part of the product, so its deliberate flaws are tested like features."""

from callprobe.checks.base import Status
from callprobe.demo.run import demo_config, run_demo


async def run(tmp_path, scenario: str, languages: list[str]):
    config = demo_config(tmp_path, languages, [scenario], concurrency=len(languages))
    return await run_demo(config)


async def test_order_readback_flags_arabic_digit_and_hindi_stall(tmp_path):
    result = await run(tmp_path, "order-readback", ["en", "ar", "hi"])
    en, ar, hi = (result.case("order-readback", code) for code in ("en", "ar", "hi"))
    assert result.demo
    assert en.status is Status.PASS, [(c.check, c.detail) for c in en.checks]
    assert ar.check("readback").status is Status.FAIL
    assert "48218" in ar.check("readback").detail
    assert ar.check("language").status is Status.PASS
    assert hi.check("gaps").status is Status.FAIL
    assert hi.check("readback").status is Status.PASS


async def test_appointment_flags_japanese_drift_and_hindi_latency(tmp_path):
    result = await run(tmp_path, "appointment", ["ja", "hi"])
    ja, hi = result.case("appointment", "ja"), result.case("appointment", "hi")
    assert ja.check("language").status is Status.FAIL
    assert "turn 2 in en" in ja.check("language").detail
    assert hi.check("latency").status is Status.FAIL


async def test_barge_in_flags_spanish(tmp_path):
    result = await run(tmp_path, "barge-in", ["en", "es"])
    en, es = result.case("barge-in", "en"), result.case("barge-in", "es")
    assert en.check("barge_in").status is Status.PASS, en.check("barge_in").detail
    assert [m["kind"] for m in en.marks] == ["clearAudio"]  # kept for the timeline
    assert es.marks == []
    assert es.check("barge_in").status is Status.FAIL
    assert "never sent clearAudio" in es.check("barge_in").detail


async def test_demo_runs_again_in_the_same_folder(tmp_path):
    # Regression: a second demo run reused caller audio cached by the first, which the new
    # demo agent could not recognise, so every caller got "Sorry, could you say that again?".
    first = await run(tmp_path, "order-readback", ["en"])
    second = await run(tmp_path, "order-readback", ["en"])
    for result in (first, second):
        case = result.case("order-readback", "en")
        assert case.status is Status.PASS, [(c.check, c.detail) for c in case.checks]
    assert not (tmp_path / ".demo-cache").exists()
