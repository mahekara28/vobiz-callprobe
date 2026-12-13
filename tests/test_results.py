import json

import pytest

from callprobe.checks.base import CheckResult, Status
from callprobe.results import CaseResult, RunResult, TurnSummary, load, overall, save


def sample_run() -> RunResult:
    case = CaseResult(
        scenario="order-readback",
        language="hi",
        voice="v",
        status=Status.FAIL,
        checks=[
            CheckResult("latency", Status.PASS, "worst 700 ms", 700.0, "ms", {"turn 1": 700}),
            CheckResult("readback", Status.FAIL, "expected 48213; agent said 48218"),
        ],
        turns=[TurnSummary("caller", 0, "नमस्ते", 0.5, 2.0), TurnSummary("agent", 0, "जी")],
        duration_s=9.5,
        audio={"agent": "order-readback/hi/agent.wav"},
    )
    return RunResult(
        id="r1", started_at="2026-12-13T10:00:00", target="ws://x", cases=[case], demo=True
    )


def test_overall_takes_the_worst_status():
    p = CheckResult("a", Status.PASS, "")
    f = CheckResult("b", Status.FAIL, "")
    s = CheckResult("c", Status.SKIP, "")
    e = CheckResult("d", Status.ERROR, "")
    assert overall([p, s]) is Status.PASS
    assert overall([p, f, s]) is Status.FAIL
    assert overall([p, f, e]) is Status.ERROR
    assert overall([s]) is Status.SKIP
    assert overall([]) is Status.SKIP
    assert overall([p], error="socket closed") is Status.ERROR


def test_save_and_load_roundtrip(tmp_path):
    run = sample_run()
    path = save(run, tmp_path / "run")
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["cases"][0]["status"] == "fail"
    assert "नमस्ते" in path.read_text(encoding="utf-8")  # kept readable, not escaped
    again = load(tmp_path / "run")
    assert again == run
    assert again.case("order-readback", "hi").check("readback").status is Status.FAIL


def test_summary_and_axes():
    run = sample_run()
    assert run.summary() == {"pass": 0, "fail": 1, "skip": 0, "error": 0}
    assert run.languages == ["hi"]
    assert run.scenarios == ["order-readback"]
    assert run.case("x", "hi") is None


def test_load_rejects_other_schema(tmp_path):
    (tmp_path / "results.json").write_text('{"schema_version": 99, "cases": []}')
    with pytest.raises(ValueError, match="unsupported results schema"):
        load(tmp_path)
