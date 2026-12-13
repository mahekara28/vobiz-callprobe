import copy

import pytest

from callprobe import scenarios
from callprobe.scenarios import ScenarioError

VALID = {
    "id": "demo",
    "title": "Demo",
    "goal": "The agent answers.",
    "expect": {"digits": ["123"]},
    "locales": {
        "en": {"reviewed": True, "turns": ["Hello there.", {"say": "Again?", "pause_ms": 200}]},
        "HI": {"turns": ["नमस्ते।", {"say": "फिर से?", "interrupt_after_ms": 900}]},
    },
}


def mutate(**changes):
    data = copy.deepcopy(VALID)
    data.update(changes)
    return data


def test_parse_valid():
    s = scenarios.parse(VALID)
    assert s.id == "demo"
    assert set(s.locales) == {"en", "hi"}
    assert s.locales["en"].reviewed is True
    assert s.locales["hi"].reviewed is False
    assert s.locales["en"].turns[1].pause_ms == 200
    assert s.locales["en"].turns[0].pause_ms == scenarios.DEFAULT_PAUSE_MS
    assert s.locales["hi"].turns[1].interrupt_after_ms == 900
    assert s.expect_digits == ("123",)
    assert s.tests_barge_in


@pytest.mark.parametrize(
    ("data", "message"),
    [
        ([], "must be a mapping"),
        (mutate(id=None), "'id' must be str"),
        (mutate(locales={}), "no locales"),
        (mutate(locales={"xx": {"turns": ["a"]}}), "unknown language"),
        (mutate(locales={"en": {"turns": []}}), "no turns"),
        (mutate(locales={"en": {"turns": [{"say": " "}]}}), "'say' is empty"),
        (mutate(locales={"en": {"turns": [{"say": "a", "speed": 2}]}}), "unknown turn field"),
        (mutate(locales={"en": {"turns": [{"say": "a", "pause_ms": -1}]}}), "pause_ms"),
        (mutate(locales={"en": {"turns": [{"say": "a", "interrupt_after_ms": 5}]}}), "first turn"),
        (mutate(locales={"en": {"turns": ["a"]}, "es": {"turns": ["a", "b"]}}), "same number"),
        (mutate(expect={"digits": [123]}), "ASCII digit"),
        (mutate(expect={"digits": ["١٢٣"]}), "ASCII digit"),
        (mutate(goal=5), "'goal' must be str"),
    ],
)
def test_parse_rejects(data, message):
    with pytest.raises(ScenarioError, match=message):
        scenarios.parse(data)


def test_load_dir_and_duplicates(tmp_path):
    (tmp_path / "a.yaml").write_text("id: a\ntitle: A\ngoal: g\nlocales: {en: {turns: [hi]}}\n")
    (tmp_path / "b.yml").write_text("id: b\ntitle: B\ngoal: g\nlocales: {en: {turns: [hi]}}\n")
    assert [s.id for s in scenarios.load_dir(tmp_path)] == ["a", "b"]
    (tmp_path / "c.yaml").write_text("id: a\ntitle: C\ngoal: g\nlocales: {en: {turns: [hi]}}\n")
    with pytest.raises(ScenarioError, match="duplicate"):
        scenarios.load_dir(tmp_path)


def test_load_file_invalid_yaml(tmp_path):
    bad = tmp_path / "bad.yaml"
    bad.write_text("id: [unclosed\n")
    with pytest.raises(ScenarioError, match="invalid YAML"):
        scenarios.load_file(bad)


def test_select():
    s = scenarios.parse(VALID)
    assert scenarios.select([s], None) == [s]
    assert scenarios.select([s], ["demo"]) == [s]
    with pytest.raises(ScenarioError, match="unknown scenario"):
        scenarios.select([s], ["nope"])


def test_builtin_scenarios_load_and_cover_starter_languages():
    builtin = {s.id: s for s in scenarios.builtin()}
    assert set(builtin) == {"appointment", "barge-in", "order-readback"}
    for scenario in builtin.values():
        assert {"en", "hi", "ar", "ja", "es"} <= set(scenario.locales)
    assert builtin["order-readback"].expect_digits == ("48213",)
    assert builtin["barge-in"].tests_barge_in
    assert not builtin["appointment"].tests_barge_in
