from callprobe import report
from callprobe.checks.base import CheckResult, Status
from callprobe.results import CaseResult, RunResult, TurnSummary


def run_with(*cases: CaseResult, demo: bool = False) -> RunResult:
    return RunResult(
        id="r1", started_at="t", target="http://agent/answer", cases=list(cases), demo=demo
    )


def passing() -> CaseResult:
    return CaseResult(
        "order-readback",
        "en",
        "v",
        Status.PASS,
        checks=[
            CheckResult("language", Status.PASS, "ok"),
            CheckResult("latency", Status.PASS, "worst 640 ms", 640.0, "ms"),
            CheckResult("task", Status.SKIP, "no judge"),
        ],
    )


def failing() -> CaseResult:
    return CaseResult(
        "order-readback",
        "ar",
        "v",
        Status.FAIL,
        checks=[CheckResult("readback", Status.FAIL, "expected 48213; agent said 48218")],
        turns=[
            TurnSummary("caller", 0, "رقم الطلب أربعة ثمانية"),
            TurnSummary("agent", 0, "رقم طلبك أربعة ثمانية اثنان واحد ثمانية"),
        ],
    )


def test_matrix_rows_and_cells():
    md = report.to_markdown(run_with(passing(), failing()))
    header = "| Scenario | Language | Lang. match | Latency | Gaps | Barge-in | Read-back | Task |"
    assert header + " Result |" in md
    assert (
        "| `order-readback` | English (en) | ✅ | ✅ 640 ms | · | · | · | ➖ | ✅ **pass** |" in md
    )
    assert "Arabic (ar)" in md
    assert "✅ 1 pass · ❌ 1 fail" in md


def test_failures_section_with_transcript():
    md = report.to_markdown(run_with(failing()))
    assert "## What went wrong" in md
    assert "- ❌ **readback**: expected 48213; agent said 48218" in md
    assert "<details><summary>Transcript</summary>" in md
    assert "🤖 agent" in md


def test_errors_and_demo_banner():
    broken = CaseResult("x", "hi", "v", Status.ERROR, error="agent closed the media socket")
    md = report.to_markdown(run_with(broken, demo=True))
    assert "Demo mode" in md
    assert "- ⚠️ **call**: agent closed the media socket" in md


def test_empty_run():
    assert "No calls." in report.to_markdown(run_with())


def test_write(tmp_path):
    path = report.write(run_with(passing()), tmp_path)
    assert path.read_text(encoding="utf-8").startswith("# callprobe report card")
