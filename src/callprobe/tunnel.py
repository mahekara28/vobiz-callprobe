"""A public https address for this computer, so Vobiz can reach the answer URL and stream.

``callprobe --tunnel`` starts a Cloudflare quick tunnel (``cloudflared tunnel --url ...``): no
account, a random ``*.trycloudflare.com`` address, gone when callprobe stops. Install it with
``brew install cloudflared`` (macOS) or from Cloudflare's downloads page.

Two things learned on a real call:

- cloudflared prints the address before the name exists in public DNS, and Vobiz rejects a
  call whose answer URL does not resolve ("answer_url parameter is not valid"). ``start``
  therefore waits until the name resolves on Cloudflare's public resolver.
- A quick tunnel can lose its name while cloudflared keeps running, and a new one sometimes
  never gets a name at all. ``start`` tries a few times, and ``TunnelKeeper`` checks the name
  every minute and before every call, opening a fresh tunnel when it has gone, so a dropped
  tunnel costs a short wait instead of a restart. The checks use DNS over HTTPS, because this
  computer's own resolver may cache a miss for minutes.

The tunnel uses cloudflared's HTTP/2 transport, which holds up on networks that throttle QUIC.
"""

from __future__ import annotations

import asyncio
import queue
import re
import shutil
import subprocess
import threading
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from urllib.parse import urlparse

import httpx

TUNNEL_URL = re.compile(r"https://[a-z0-9-]+\.trycloudflare\.com")
DOH_URL = "https://cloudflare-dns.com/dns-query"


class TunnelError(RuntimeError):
    pass


class TunnelRateLimited(TunnelError):
    """Cloudflare refused a new quick tunnel (HTTP 429); asking again soon extends the block."""


RATE_LIMITED = re.compile(r"status 429|Too Many Requests", re.IGNORECASE)


@dataclass
class Tunnel:
    url: str
    process: subprocess.Popen[str]

    def close(self) -> None:
        if self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.process.kill()


def find_url(line: str) -> str | None:
    match = TUNNEL_URL.search(line)
    return match.group(0) if match else None


def _query(host: str) -> tuple[str, dict[str, str]]:
    return f"{DOH_URL}?name={host}&type=A", {"accept": "application/dns-json"}


def _has_address(answer: object) -> bool:
    return (
        isinstance(answer, dict)
        and answer.get("Status") == 0
        and any(isinstance(a, dict) and a.get("type") == 1 for a in answer.get("Answer") or [])
    )


def resolves(url: str, *, client: httpx.Client | None = None) -> bool:
    """Whether ``url``'s host has an address in public DNS (asked over DNS over HTTPS)."""
    host = urlparse(url).hostname or ""
    target, headers = _query(host)
    try:
        if client is not None:
            response = client.get(target, headers=headers)
        else:
            response = httpx.get(target, headers=headers, timeout=5)
        return _has_address(response.json())
    except (httpx.HTTPError, ValueError):
        return False


async def is_public(url: str, *, client: httpx.AsyncClient | None = None) -> bool:
    """``resolves`` for async callers; True for any address that is not a quick tunnel."""
    if not TUNNEL_URL.match(url):
        return True  # your own PUBLIC_URL: trust it
    host = urlparse(url).hostname or ""
    target, headers = _query(host)
    owns = client is None
    client = client or httpx.AsyncClient(timeout=5)
    try:
        response = await client.get(target, headers=headers)
        return _has_address(response.json())
    except (httpx.HTTPError, ValueError):
        return True  # cannot tell: let Vobiz decide rather than block the call
    finally:
        if owns:
            await client.aclose()


def start(port: int, *, timeout_s: float = 60.0, attempts: int = 3) -> Tunnel:
    """Start a quick tunnel to ``127.0.0.1:port`` and return once its name resolves publicly.

    Cloudflare sometimes hands out a name that never appears in DNS; each attempt starts a new
    cloudflared, and only the last failure is raised.
    """
    exe = shutil.which("cloudflared")
    if exe is None:
        raise TunnelError(
            "cloudflared is not installed: run `brew install cloudflared`, or set PUBLIC_URL "
            "to an https address that reaches this computer"
        )
    error = TunnelError("cloudflared did not start")
    for _ in range(max(1, attempts)):
        try:
            return _start_once(exe, port, timeout_s)
        except TunnelRateLimited:
            raise  # retrying now would only keep the block going
        except TunnelError as exc:
            error = exc
    raise error


def _start_once(exe: str, port: int, timeout_s: float) -> Tunnel:
    process = subprocess.Popen(
        [
            exe,
            "tunnel",
            "--no-autoupdate",
            "--protocol",
            "http2",
            "--url",
            f"http://127.0.0.1:{port}",
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        text=True,
    )
    lines: queue.Queue[str] = queue.Queue()

    def drain() -> None:  # keep reading so cloudflared never blocks on a full pipe
        assert process.stderr is not None
        for line in process.stderr:
            lines.put(line)

    threading.Thread(target=drain, daemon=True).start()
    deadline = time.monotonic() + timeout_s
    url = ""
    limited = False
    while time.monotonic() < deadline and not url:
        try:
            line = lines.get(timeout=0.5)
        except queue.Empty:
            if process.poll() is not None:
                break
            continue
        if RATE_LIMITED.search(line):
            limited = True
            break
        url = find_url(line) or ""
    while url and time.monotonic() < deadline:
        if process.poll() is not None:
            break
        if resolves(url):
            return Tunnel(url, process)
        time.sleep(2)
    Tunnel("", process).close()
    if limited:
        raise TunnelRateLimited(
            "Cloudflare is limiting new quick tunnels from this network (HTTP 429). Wait about "
            "10 minutes before starting callprobe --tunnel again; each try resets the wait."
        )
    if url:
        raise TunnelError(f"{url} never appeared in public DNS; run callprobe --tunnel again")
    raise TunnelError("cloudflared did not report a tunnel address; try again in a moment")


class TunnelKeeper:
    """Keeps a quick tunnel usable: ``ensure`` checks its name and opens a new one if it is gone."""

    def __init__(
        self,
        port: int,
        tunnel: Tunnel,
        *,
        opener: Callable[[int], Tunnel] = start,
        checker: Callable[[str], Awaitable[bool]] = is_public,
        on_change: Callable[[str], None] | None = None,
    ) -> None:
        self.port, self.tunnel = port, tunnel
        self.opener, self.checker, self.on_change = opener, checker, on_change
        self._lock: asyncio.Lock | None = None

    @property
    def url(self) -> str:
        return self.tunnel.url

    async def ensure(self) -> str:
        """The tunnel's address, after opening a fresh tunnel if the current one is gone."""
        if self._lock is None:
            self._lock = asyncio.Lock()
        async with self._lock:
            if await self.checker(self.tunnel.url):
                return self.tunnel.url
            fresh = await asyncio.to_thread(self.opener, self.port)  # raises TunnelError
            old, self.tunnel = self.tunnel, fresh
            old.close()
            if self.on_change is not None:
                self.on_change(fresh.url)
            return fresh.url

    def close(self) -> None:
        self.tunnel.close()
