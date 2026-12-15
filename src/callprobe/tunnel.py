"""A public https address for this computer, so Vobiz can reach the answer URL and stream.

``callprobe --tunnel`` starts a Cloudflare quick tunnel (``cloudflared tunnel --url ...``): no
account, a random ``*.trycloudflare.com`` address, gone when callprobe stops. Install it with
``brew install cloudflared`` (macOS) or from Cloudflare's downloads page.
"""

from __future__ import annotations

import queue
import re
import shutil
import subprocess
import threading
import time
from dataclasses import dataclass

TUNNEL_URL = re.compile(r"https://[a-z0-9-]+\.trycloudflare\.com")


class TunnelError(RuntimeError):
    pass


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


def start(port: int, *, timeout_s: float = 45.0) -> Tunnel:
    """Start a quick tunnel to ``127.0.0.1:port`` and return once its address is known."""
    exe = shutil.which("cloudflared")
    if exe is None:
        raise TunnelError(
            "cloudflared is not installed: run `brew install cloudflared`, or set PUBLIC_URL "
            "to an https address that reaches this computer"
        )
    process = subprocess.Popen(
        [exe, "tunnel", "--no-autoupdate", "--url", f"http://127.0.0.1:{port}"],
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
    while time.monotonic() < deadline:
        try:
            line = lines.get(timeout=0.5)
        except queue.Empty:
            if process.poll() is not None:
                break
            continue
        url = find_url(line)
        if url:
            return Tunnel(url, process)
    Tunnel("", process).close()
    raise TunnelError("cloudflared did not report a tunnel address; try again in a moment")
