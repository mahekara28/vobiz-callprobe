"""Telephony audio helpers.

Vobiz carries G.711 mu-law at 8 kHz in both directions, in 20 ms frames of 160 bytes. Gradium can
produce (``ulaw_8000``) and accept (``ulaw_8000``) that format directly, so callprobe never has to
resample: it only needs to slice, pad, measure and save mu-law audio.
"""

from __future__ import annotations

import struct
from array import array
from collections.abc import Iterator
from pathlib import Path

SAMPLE_RATE = 8000
FRAME_MS = 20
FRAME_BYTES = SAMPLE_RATE * FRAME_MS // 1000  # 160 bytes of mu-law per 20 ms frame
ULAW_SILENCE = 0xFF  # mu-law code for a zero sample

_BIAS = 0x84
_CLIP = 32635


def _decode(code: int) -> int:
    code = ~code & 0xFF
    sign, exponent, mantissa = code & 0x80, (code >> 4) & 0x07, code & 0x0F
    sample = (((mantissa << 3) + _BIAS) << exponent) - _BIAS
    return -sample if sign else sample


ULAW_TO_PCM: array[int] = array("h", [_decode(i) for i in range(256)])


def _encode(sample: int) -> int:
    sign = 0x80 if sample < 0 else 0
    if sign:
        sample = -sample
    sample = min(sample, _CLIP) + _BIAS
    exponent = 7
    mask = 0x4000
    while exponent > 0 and not sample & mask:
        exponent -= 1
        mask >>= 1
    mantissa = (sample >> (exponent + 3)) & 0x0F
    return ~(sign | (exponent << 4) | mantissa) & 0xFF


def ulaw_to_pcm16(ulaw: bytes) -> array[int]:
    """Decode mu-law bytes to signed 16-bit samples."""
    return array("h", (ULAW_TO_PCM[b] for b in ulaw))


def pcm16_to_ulaw(samples: array[int] | list[int]) -> bytes:
    """Encode signed 16-bit samples to mu-law bytes."""
    return bytes(_encode(s) for s in samples)


def silence(ms: int) -> bytes:
    """``ms`` milliseconds of mu-law silence."""
    return bytes([ULAW_SILENCE]) * (SAMPLE_RATE * ms // 1000)


def duration_s(ulaw: bytes) -> float:
    """Playback length of mu-law 8 kHz audio, in seconds."""
    return len(ulaw) / SAMPLE_RATE


def frames(ulaw: bytes, size: int = FRAME_BYTES) -> Iterator[bytes]:
    """Slice audio into fixed-size frames, padding the last one with silence."""
    for i in range(0, len(ulaw), size):
        frame = ulaw[i : i + size]
        if len(frame) < size:
            frame += bytes([ULAW_SILENCE]) * (size - len(frame))
        yield frame


def write_wav(path: Path, ulaw: bytes) -> None:
    """Save mu-law 8 kHz audio as a playable WAV file (format tag 7, G.711 mu-law)."""
    fmt = struct.pack("<HHIIHHH", 7, 1, SAMPLE_RATE, SAMPLE_RATE, 1, 8, 0)
    data = b"fmt " + struct.pack("<I", len(fmt)) + fmt
    data += b"data" + struct.pack("<I", len(ulaw)) + ulaw
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"RIFF" + struct.pack("<I", 4 + len(data)) + b"WAVE" + data)


def read_wav(path: Path) -> bytes:
    """Read the mu-law payload of a WAV file written by :func:`write_wav`."""
    raw = path.read_bytes()
    if raw[:4] != b"RIFF" or raw[8:12] != b"WAVE":
        raise ValueError(f"{path} is not a WAV file")
    pos = 12
    fmt_tag = None
    while pos + 8 <= len(raw):
        chunk_id, size = raw[pos : pos + 4], struct.unpack("<I", raw[pos + 4 : pos + 8])[0]
        body = raw[pos + 8 : pos + 8 + size]
        if chunk_id == b"fmt ":
            fmt_tag, channels, rate = struct.unpack("<HHI", body[:8])
            if fmt_tag != 7 or channels != 1 or rate != SAMPLE_RATE:
                raise ValueError(f"{path} is not mono mu-law 8 kHz")
        elif chunk_id == b"data":
            if fmt_tag is None:
                raise ValueError(f"{path} has no fmt chunk before data")
            return body
        pos += 8 + size + (size & 1)
    raise ValueError(f"{path} has no data chunk")
