"""Vobiz: place an outbound call, and answer it with a bidirectional ``<Stream>``.

The flow, for one "call me" request:

1. ``place_call`` POSTs to ``/api/v1/Account/{auth_id}/Call/`` with ``from`` (a number this
   account owns), ``to``, ``answer_url`` and ``hangup_url``. Vobiz rings ``to``.
2. When the phone is picked up, Vobiz POSTs to ``answer_url``. ``stream_document`` is the reply:
   it tells Vobiz to open a WebSocket to callprobe and stream the call's audio both ways as
   mu-law 8 kHz.
3. When the call ends, Vobiz POSTs ``CallUUID``, ``Duration`` and ``HangupCause`` to
   ``hangup_url``.

Auth is two headers, ``X-Auth-ID`` and ``X-Auth-Token``, both shown in the Vobiz console under
Voice > Voice Applications > Overview.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from html import escape
from typing import Any

import httpx

API_BASE = "https://api.vobiz.ai/api/v1"

_NUMBER = re.compile(r"^\+?[1-9]\d{7,14}$")


class VobizError(RuntimeError):
    """Vobiz refused a request, or callprobe is not set up to make one."""


def normalize_number(raw: str) -> str:
    """Return ``+<digits>`` for a phone number typed with spaces, dashes or brackets.

    The number must include its country code (``+91 98765 43210``, ``+1 (415) 555-0100``).
    """
    compact = re.sub(r"[\s\-().]", "", raw.strip())
    if compact.startswith("00"):
        compact = "+" + compact[2:]
    if not _NUMBER.match(compact):
        raise VobizError(
            f"{raw!r} is not a phone number with a country code (for example +91 98765 43210)"
        )
    return compact if compact.startswith("+") else "+" + compact


@dataclass(frozen=True)
class VobizConfig:
    auth_id: str
    auth_token: str
    from_number: str
    api_base: str = API_BASE

    @classmethod
    def from_env(cls) -> VobizConfig | None:
        """The account from ``VOBIZ_AUTH_ID``, ``VOBIZ_AUTH_TOKEN``, ``VOBIZ_FROM_NUMBER``,
        or None if any of them is unset."""
        auth_id = os.environ.get("VOBIZ_AUTH_ID", "").strip()
        token = os.environ.get("VOBIZ_AUTH_TOKEN", "").strip()
        number = os.environ.get("VOBIZ_FROM_NUMBER", "").strip()
        if not (auth_id and token and number):
            return None
        return cls(auth_id, token, normalize_number(number))

    def __repr__(self) -> str:  # never print the token
        return f"VobizConfig(auth_id={self.auth_id!r}, from_number={self.from_number!r})"


def _explain(response: httpx.Response) -> str:
    try:
        body: Any = response.json()
    except ValueError:
        body = response.text[:300]
    detail = body.get("error") or body.get("message") if isinstance(body, dict) else None
    detail = str(detail or body).strip()
    hint = {
        401: "check VOBIZ_AUTH_ID and VOBIZ_AUTH_TOKEN",
        402: "the Vobiz account balance is too low",
        404: "check VOBIZ_AUTH_ID",
    }.get(response.status_code, "")
    return f"Vobiz refused the call (HTTP {response.status_code}): {detail}" + (
        f"; {hint}" if hint else ""
    )


async def place_call(
    config: VobizConfig,
    to: str,
    answer_url: str,
    hangup_url: str,
    *,
    client: httpx.AsyncClient | None = None,
) -> str:
    """Ring ``to`` from the account's number and return Vobiz's request id for the call."""
    payload = {
        "from": config.from_number,
        "to": normalize_number(to),
        "answer_url": answer_url,
        "answer_method": "POST",
        "hangup_url": hangup_url,
        "hangup_method": "POST",
    }
    headers = {"X-Auth-ID": config.auth_id, "X-Auth-Token": config.auth_token}
    url = f"{config.api_base}/Account/{config.auth_id}/Call/"
    owns = client is None
    client = client or httpx.AsyncClient(timeout=20)
    try:
        response = await client.post(url, json=payload, headers=headers)
    except httpx.HTTPError as exc:
        raise VobizError(f"could not reach Vobiz: {exc}") from exc
    finally:
        if owns:
            await client.aclose()
    if response.status_code >= 400:
        raise VobizError(_explain(response))
    try:
        body = response.json()
    except ValueError:
        body = {}
    return (
        str(body.get("request_uuid") or body.get("call_uuid") or "")
        if isinstance(body, dict)
        else ""
    )


def stream_document(ws_url: str) -> str:
    """The answer-URL reply: stream the caller's audio to ``ws_url`` and play what comes back.

    ``keepCallAlive`` holds the call open for as long as the WebSocket is; closing the socket
    ends the call. Bidirectional streams carry only the caller's side (``audioTrack="inbound"``),
    so the agent never hears itself.
    """
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n<Response>\n'
        '  <Stream bidirectional="true" audioTrack="inbound" keepCallAlive="true"'
        ' contentType="audio/x-mulaw;rate=8000">'
        f"{escape(ws_url)}</Stream>\n</Response>\n"
    )
