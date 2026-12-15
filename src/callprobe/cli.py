"""The ``callprobe`` command: start the page, and optionally a tunnel so Vobiz can reach it.

callprobe --tunnel          # the usual way: page on http://127.0.0.1:8787, public tunnel
callprobe                   # no tunnel: set PUBLIC_URL to your own https address
"""

from __future__ import annotations

import argparse
import sys
import webbrowser
from pathlib import Path

from callprobe import __version__
from callprobe.recording import RecordingStore
from callprobe.settings import Settings, load_dotenv
from callprobe.tunnel import Tunnel, TunnelError, TunnelKeeper
from callprobe.tunnel import start as start_tunnel


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="vobiz-callprobe",
        description="Get a phone call from an AI voice agent in any of Gradium's 15 languages.",
    )
    parser.add_argument("--port", type=int, default=8787, help="port for the page (8787)")
    parser.add_argument(
        "--tunnel", action="store_true", help="open a Cloudflare quick tunnel for Vobiz"
    )
    parser.add_argument("--no-browser", action="store_true", help="do not open the page")
    parser.add_argument("--version", action="version", version=f"vobiz-callprobe {__version__}")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    load_dotenv(Path(".env"))
    tunnel: Tunnel | None = None
    if args.tunnel:
        print("Opening a tunnel so Vobiz can reach this computer (up to a minute)…", flush=True)
        try:
            tunnel = start_tunnel(args.port)
        except TunnelError as exc:
            print(f"callprobe: {exc}", file=sys.stderr)
            return 2
        print(f"Tunnel: {tunnel.url}", flush=True)
    settings = Settings.from_env(public_url=tunnel.url if tunnel else "")
    recordings = RecordingStore.from_env()
    keeper = (
        TunnelKeeper(
            args.port,
            tunnel,
            on_change=lambda url: print(f"Tunnel dropped; reopened at {url}", flush=True),
        )
        if tunnel is not None
        else None
    )
    page = f"http://127.0.0.1:{args.port}"
    print(f"vobiz-callprobe {__version__} on {page}", flush=True)
    if recordings is not None:
        print(f"Recording calls to {recordings.folder.resolve()}", flush=True)
    for item in settings.problems:
        print(f"  missing {item.name}: {item.how}", flush=True)
    try:
        import uvicorn

        from callprobe.web.server import create_app

        if not args.no_browser:
            webbrowser.open(page)
        uvicorn.run(
            create_app(
                settings,
                recordings=recordings,
                tunnel=keeper,
            ),
            host="127.0.0.1",
            port=args.port,
            log_level="warning",
        )
    except KeyboardInterrupt:
        pass
    finally:
        if keeper is not None:
            keeper.close()
        elif tunnel is not None:
            tunnel.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
