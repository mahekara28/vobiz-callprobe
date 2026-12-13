import pytest

from callprobe import __version__, config
from callprobe.cli import main
from callprobe.results import RunResult, save


def test_version_flag(capsys):
    with pytest.raises(SystemExit) as exc:
        main(["--version"])
    assert exc.value.code == 0
    assert __version__ in capsys.readouterr().out


def test_no_args_prints_help(capsys):
    assert main([]) == 0
    assert "usage: callprobe" in capsys.readouterr().out


def test_scenarios_and_languages_commands(capsys):
    assert main(["scenarios"]) == 0
    out = capsys.readouterr().out
    assert "order-readback" in out and "hi*" in out
    assert main(["languages"]) == 0
    out = capsys.readouterr().out
    assert out.count("\n") == 15 and "Hindi" in out


def test_run_without_target_is_a_usage_error(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    assert main(["run"]) == 2
    assert "no target" in capsys.readouterr().err


def test_run_with_bad_language(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    assert main(["run", "--target", "ws://x/media", "--languages", "ta"]) == 2
    assert "unknown language 'ta'" in capsys.readouterr().err


def test_run_without_gradium_key(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("GRADIUM_API_KEY", raising=False)
    assert main(["run", "--target", "ws://x/media", "--no-judge"]) == 2
    assert "GRADIUM_API_KEY is not set" in capsys.readouterr().err


def test_demo_command(tmp_path, capsys):
    out = tmp_path / "out"
    code = main(["demo", "--languages", "en", "--scenarios", "order-readback", "--out", str(out)])
    assert code == 0
    printed = capsys.readouterr().out
    assert "demo mode" in printed and "PASS  order-readback/en" in printed
    (report_md,) = out.glob("*/report.md")
    assert "Demo mode" in report_md.read_text(encoding="utf-8")


def test_demo_rejects_languages_it_does_not_speak(tmp_path, capsys):
    assert main(["demo", "--languages", "fi", "--out", str(tmp_path)]) == 2
    assert "the demo agent speaks" in capsys.readouterr().err


def test_ui_command_serves_the_dashboard(tmp_path, monkeypatch, capsys):
    import uvicorn

    seen = {}
    monkeypatch.setattr(uvicorn, "run", lambda app, **kw: seen.update(app=app, **kw))
    assert main(["ui", "--port", "9999", "--out", str(tmp_path)]) == 0
    assert seen["port"] == 9999 and seen["host"] == "127.0.0.1"
    assert any(getattr(r, "path", "") == "/api/meta" for r in seen["app"].routes)
    assert "http://127.0.0.1:9999" in capsys.readouterr().out


def test_ui_warns_when_exposed(tmp_path, monkeypatch, capsys):
    import uvicorn

    monkeypatch.setattr(uvicorn, "run", lambda app, **kw: None)
    main(["ui", "--host", "0.0.0.0", "--out", str(tmp_path)])
    assert "do not expose it publicly" in capsys.readouterr().err


def test_report_command(tmp_path, capsys):
    save(RunResult(id="r", started_at="t", target="ws://x"), tmp_path)
    assert main(["report", str(tmp_path), "--stdout"]) == 0
    assert "callprobe report card" in capsys.readouterr().out
    assert main(["report", str(tmp_path)]) == 0
    assert (tmp_path / "report.md").exists()


def test_config_file_parsing(tmp_path):
    (tmp_path / "callprobe.yaml").write_text(
        "target: http://a/answer\nlanguages: hi, ar\nconcurrency: 2\n"
        "voices: {ar: v-ar}\nthresholds: {latency_ms: 900}\nscenarios_dir: sc\n"
    )
    cfg = config.find_and_load(tmp_path / "callprobe.yaml")
    assert cfg.target == "http://a/answer"
    assert cfg.languages == ["hi", "ar"]
    assert cfg.voices == {"ar": "v-ar"}
    assert cfg.thresholds.latency_ms == 900
    assert cfg.scenarios_dir == tmp_path / "sc"


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("- a list", "must be a mapping"),
        ("targt: x", "unknown setting"),
        ("concurrency: 0", "positive integer"),
        ("thresholds: {speed: 1}", "thresholds"),
        ("languages: 5", "list of strings"),
    ],
)
def test_config_file_errors(tmp_path, text, message):
    path = tmp_path / "c.yaml"
    path.write_text(text)
    with pytest.raises(config.ConfigError, match=message):
        config.find_and_load(path)


def test_dotenv_does_not_override(tmp_path, monkeypatch):
    env = tmp_path / ".env"
    env.write_text("# comment\nexport CALLPROBE_T1='one'\nCALLPROBE_T2=two\nBROKEN\n")
    monkeypatch.setenv("CALLPROBE_T2", "already")
    monkeypatch.delenv("CALLPROBE_T1", raising=False)
    config.load_dotenv(env)
    import os

    assert os.environ["CALLPROBE_T1"] == "one"
    assert os.environ["CALLPROBE_T2"] == "already"
