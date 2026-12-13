"""callprobe's web dashboard: a small FastAPI app over the same runner the CLI uses.

Routes
    GET  /                          the dashboard (static, no build step)
    GET  /api/meta                  languages, scenarios, and what this server can run
    GET  /api/runs                  past runs in the results folder, newest first
    GET  /api/runs/{id}             one run's results.json
    GET  /api/runs/{id}/audio/{p}   a call's audio, transcoded to PCM WAV for any browser
    POST /api/runs                  start a run (demo agent, or a real agent with Gradium)
    WS   /api/events                live runner events for the run in progress

Only one run executes at a time: calls are real-time and share Gradium's concurrency limit.
The server binds to 127.0.0.1 by default; it holds API keys from the environment and is not
meant to be exposed to the internet.
"""

from __future__ import annotations

import asyncio
import io
import os
from contextlib import suppress
from dataclasses import dataclass, field
from importlib import resources
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.responses import HTMLResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from callprobe import __version__, audio, languages, results, scenarios
from callprobe.checks import CHECK_NAMES, AnthropicJudge, Thresholds
from callprobe.demo.run import DEMO_LANGUAGES, demo_config, run_demo
from callprobe.gradium import GradiumConfig, GradiumError
from callprobe.runner import Event, GradiumSpeech, RunConfig, Runner, new_run_id

STATIC = resources.files("callprobe") / "web" / "static"


class StartRun(BaseModel):
    mode: str = Field(pattern="^(demo|live)$")
    languages: list[str] = Field(min_length=1)
    scenarios: list[str] = Field(default_factory=list)
    target: str | None = None
    concurrency: int = Field(default=0, ge=0, le=10)


@dataclass
class RunManager:
    """Runs one job at a time and fans its events out to every connected browser."""

    out_dir: Path
    task: asyncio.Task[Any] | None = None
    run_id: str | None = None
    history: list[Event] = field(default_factory=list)  # events of the current run
    listeners: set[asyncio.Queue[Event]] = field(default_factory=set)

    @property
    def busy(self) -> bool:
        return self.task is not None and not self.task.done()

    def publish(self, event: Event) -> None:
        event = {**event, "run_id": self.run_id}
        self.history.append(event)
        for queue in list(self.listeners):
            queue.put_nowait(event)

    def start(self, run_id: str, job: Any) -> None:
        self.run_id = run_id
        self.history = []
        self.task = asyncio.create_task(self._guard(job))

    async def _guard(self, job: Any) -> None:
        try:
            await job
        except Exception as exc:  # surface the failure to the browser instead of losing it
            self.publish({"type": "run_failed", "error": f"{type(exc).__name__}: {exc}"})


def _run_dir(out_dir: Path, run_id: str) -> Path:
    if not run_id.replace("-", "").isalnum():
        raise HTTPException(404, "no such run")
    path = out_dir / run_id
    if not (path / "results.json").is_file():
        raise HTTPException(404, "no such run")
    return path


def _pcm_wav(ulaw: bytes) -> bytes:
    """mu-law to 16-bit PCM WAV: every browser plays PCM, not all play G.711."""
    import struct

    pcm = audio.ulaw_to_pcm16(ulaw).tobytes()
    fmt = struct.pack("<HHIIHH", 1, 1, audio.SAMPLE_RATE, audio.SAMPLE_RATE * 2, 2, 16)
    buf = io.BytesIO()
    buf.write(b"RIFF" + struct.pack("<I", 36 + len(pcm)) + b"WAVE")
    buf.write(b"fmt " + struct.pack("<I", len(fmt)) + fmt)
    buf.write(b"data" + struct.pack("<I", len(pcm)) + pcm)
    return buf.getvalue()


def create_app(out_dir: Path = Path("callprobe-results")) -> FastAPI:
    app = FastAPI(title="callprobe", version=__version__, docs_url="/api/docs")
    manager = RunManager(out_dir)
    app.state.manager = manager

    @app.get("/api/meta")
    def meta() -> dict[str, Any]:
        builtin = scenarios.builtin()
        return {
            "version": __version__,
            "checks": list(CHECK_NAMES),
            "thresholds": Thresholds().__dict__,
            "demo_languages": DEMO_LANGUAGES,
            "live_available": bool(os.environ.get("GRADIUM_API_KEY")),
            "judge_available": AnthropicJudge.from_env() is not None,
            "languages": [
                {"code": lang.code, "name": lang.name, "native": lang.native, "script": lang.script}
                for lang in languages.LANGUAGES.values()
            ],
            "scenarios": [
                {
                    "id": s.id,
                    "title": s.title,
                    "description": s.description,
                    "languages": list(s.locales),
                    "reviewed": [c for c, loc in s.locales.items() if loc.reviewed],
                    "barge_in": s.tests_barge_in,
                    "readback": list(s.expect_digits),
                }
                for s in builtin
            ],
            "busy": manager.busy,
            "active_run": manager.run_id if manager.busy else None,
        }

    @app.get("/api/runs")
    def list_runs() -> list[dict[str, Any]]:
        runs = []
        if out_dir.is_dir():
            for path in sorted(out_dir.glob("*/results.json"), reverse=True):
                try:
                    run = results.load(path)
                except (ValueError, KeyError, OSError):
                    continue
                runs.append(
                    {
                        "id": run.id,
                        "started_at": run.started_at,
                        "finished_at": run.finished_at,
                        "target": run.target,
                        "demo": run.demo,
                        "calls": len(run.cases),
                        "summary": run.summary(),
                        "languages": run.languages,
                    }
                )
        return runs

    @app.get("/api/runs/{run_id}")
    def get_run(run_id: str) -> JSONResponse:
        run = results.load(_run_dir(out_dir, run_id))
        return JSONResponse(results.to_dict(run))

    @app.get("/api/runs/{run_id}/audio/{rel:path}")
    def get_audio(run_id: str, rel: str) -> Response:
        root = _run_dir(out_dir, run_id).resolve()
        path = (root / rel).resolve()
        if root not in path.parents or path.suffix != ".wav" or not path.is_file():
            raise HTTPException(404, "no such audio")
        return Response(_pcm_wav(audio.read_wav(path)), media_type="audio/wav")

    @app.post("/api/runs", status_code=202)
    async def start_run(body: StartRun) -> dict[str, str]:
        if manager.busy:
            raise HTTPException(409, "a run is already in progress")
        try:
            codes = [languages.get(c).code for c in body.languages]
            chosen = scenarios.select(scenarios.builtin(), body.scenarios or None)
        except (languages.UnknownLanguageError, scenarios.ScenarioError) as exc:
            raise HTTPException(422, str(exc)) from None
        run_id = new_run_id()
        if body.mode == "demo":
            bad = [c for c in codes if c not in DEMO_LANGUAGES]
            if bad:
                raise HTTPException(422, f"the demo agent speaks {', '.join(DEMO_LANGUAGES)}")
            config = demo_config(out_dir, codes, [s.id for s in chosen], body.concurrency or 5)
            manager.start(run_id, run_demo(config, manager.publish, run_id))
            return {"run_id": run_id}
        if not body.target:
            raise HTTPException(422, "a live run needs the agent's answer URL or media socket")
        try:
            speech = GradiumSpeech(GradiumConfig.from_env())
        except GradiumError as exc:
            raise HTTPException(422, str(exc)) from None
        config = RunConfig(
            target=body.target,
            scenarios=chosen,
            languages=codes,
            out_dir=out_dir,
            concurrency=body.concurrency or 1,
        )
        runner = Runner(config, speech, AnthropicJudge.from_env(), manager.publish, run_id)
        manager.start(run_id, runner.execute())
        return {"run_id": run_id}

    @app.websocket("/api/events")
    async def events(ws: WebSocket) -> None:
        await ws.accept()
        queue: asyncio.Queue[Event] = asyncio.Queue()
        for event in manager.history if manager.busy else []:
            queue.put_nowait(event)  # a browser that joins mid-run catches up
        manager.listeners.add(queue)
        try:
            while True:
                await ws.send_json(await queue.get())
        except (WebSocketDisconnect, RuntimeError):
            pass
        finally:
            manager.listeners.discard(queue)
            with suppress(RuntimeError):
                await ws.close()

    if STATIC.joinpath("index.html").is_file():  # the API also works without the dashboard

        @app.get("/", include_in_schema=False)
        def index() -> HTMLResponse:
            # stamp the version into asset URLs so a browser never mixes old CSS with new JS
            page = STATIC.joinpath("index.html").read_text(encoding="utf-8")
            return HTMLResponse(page.replace("__VERSION__", __version__))

        with resources.as_file(STATIC) as static_path:
            app.mount("/static", StaticFiles(directory=static_path), name="static")
    return app
