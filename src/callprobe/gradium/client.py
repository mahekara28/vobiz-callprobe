"""Connection settings and the WebSocket session shared by Gradium TTS and STT.

Both endpoints follow the same lifecycle: connect with an ``x-api-key`` header, send a
``setup`` message first, wait for ``ready``, stream, send ``end_of_stream``, and read until the
server's ``end_of_stream``. Any ``error`` message ends the session.
"""

from __future__ import annotations

import asyncio
import json
import os
from collections.abc import AsyncIterator
from dataclasses import dataclass
from types import TracebackType
from typing import Any

from websockets.asyncio.client import ClientConnection, connect
from websockets.exceptions import ConnectionClosed, InvalidStatus
from websockets.protocol import State

DEFAULT_HOST = "api.gradium.ai"


class GradiumError(RuntimeError):
    """Gradium refused a request or the session failed."""

    def __init__(self, message: str, code: int | None = None) -> None:
        super().__init__(f"{message} [{code}]" if code is not None else message)
        self.code = code


@dataclass(frozen=True)
class GradiumConfig:
    api_key: str
    host: str = DEFAULT_HOST
    secure: bool = True  # tests point this at a local plain-ws fake
    timeout_s: float = 30.0

    @classmethod
    def from_env(cls) -> GradiumConfig:
        key = os.environ.get("GRADIUM_API_KEY", "").strip()
        if not key:
            raise GradiumError("GRADIUM_API_KEY is not set; get a key at https://gradium.ai")
        return cls(api_key=key, host=os.environ.get("GRADIUM_HOST", DEFAULT_HOST).strip())

    def ws_url(self, path: str) -> str:
        return f"{'wss' if self.secure else 'ws'}://{self.host}{path}"

    def http_url(self, path: str) -> str:
        return f"{'https' if self.secure else 'http'}://{self.host}{path}"

    def __repr__(self) -> str:  # never print the key
        return f"GradiumConfig(host={self.host!r}, secure={self.secure})"


class Session:
    """One Gradium WebSocket request: ``async with Session(cfg, path, setup) as s: ...``."""

    def __init__(self, config: GradiumConfig, path: str, setup: dict[str, Any]) -> None:
        self.config = config
        self.path = path
        self.setup = {"type": "setup", **setup}
        self.ready: dict[str, Any] = {}
        self._ws: ClientConnection | None = None

    async def __aenter__(self) -> Session:
        try:
            self._ws = await connect(
                self.config.ws_url(self.path),
                additional_headers={"x-api-key": self.config.api_key},
                open_timeout=self.config.timeout_s,
                max_size=None,
            )
        except InvalidStatus as exc:
            status = exc.response.status_code
            hint = " (check GRADIUM_API_KEY)" if status in (401, 403) else ""
            raise GradiumError(f"Gradium rejected the connection: HTTP {status}{hint}") from exc
        except OSError as exc:
            raise GradiumError(f"could not reach Gradium at {self.config.host}: {exc}") from exc
        try:
            await self.send(self.setup)
            msg = await asyncio.wait_for(self._recv(), self.config.timeout_s)
            if msg.get("type") != "ready":
                raise GradiumError(f"expected ready from Gradium, got {msg.get('type')!r}")
            self.ready = msg
        except BaseException:
            await self._ws.close()
            raise
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        if self._ws is not None:
            await self._ws.close()

    async def send(self, message: dict[str, Any]) -> None:
        assert self._ws is not None, "session not open"
        await self._ws.send(json.dumps(message))

    async def _recv(self) -> dict[str, Any]:
        assert self._ws is not None, "session not open"
        try:
            raw = await self._ws.recv()
        except ConnectionClosed as exc:
            raise GradiumError("Gradium closed the connection unexpectedly") from exc
        msg = json.loads(raw)
        if not isinstance(msg, dict):
            raise GradiumError("Gradium sent a non-object message")
        if msg.get("type") == "error":
            raise GradiumError(str(msg.get("message", "unknown error")), msg.get("code"))
        return msg

    async def stream(self) -> AsyncIterator[dict[str, Any]]:
        """Yield server messages until ``end_of_stream`` or the socket closes, with no deadline.

        For sessions that last as long as a phone call."""
        while True:
            try:
                msg = await self._recv()
            except GradiumError as exc:
                if isinstance(exc.__cause__, ConnectionClosed):
                    return
                raise
            if msg.get("type") == "end_of_stream":
                return
            yield msg

    async def close(self) -> None:
        if self._ws is not None:
            await self._ws.close()

    @property
    def is_open(self) -> bool:
        return self._ws is not None and self._ws.state is State.OPEN

    async def messages(self) -> AsyncIterator[dict[str, Any]]:
        """Yield server messages until ``end_of_stream``, within the configured timeout."""
        loop = asyncio.get_running_loop()
        deadline = loop.time() + self.config.timeout_s
        while True:
            remaining = deadline - loop.time()
            if remaining <= 0:
                raise GradiumError(f"Gradium did not finish within {self.config.timeout_s:.0f} s")
            try:
                msg = await asyncio.wait_for(self._recv(), remaining)
            except asyncio.TimeoutError:
                raise GradiumError(
                    f"Gradium did not finish within {self.config.timeout_s:.0f} s"
                ) from None
            if msg.get("type") == "end_of_stream":
                return
            yield msg
