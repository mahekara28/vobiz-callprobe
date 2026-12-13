"""Telephony audio helpers.

Vobiz carries G.711 mu-law at 8 kHz in both directions, in 20 ms frames of 160 bytes. Gradium can
produce (``ulaw_8000``) and accept (``ulaw_8000``) that format directly, so callprobe never has to
resample: it only needs to slice, pad, measure and save mu-law audio.
"""

from __future__ import annotations

import math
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


SPEECH_DBFS = -45.0  # frames louder than this count as speech; line noise sits well below


def level_dbfs(frame: bytes) -> float:
    """RMS level of mu-law audio in dBFS (0 is full scale, silence is -inf)."""
    if not frame:
        return float("-inf")
    pcm = ULAW_TO_PCM
    energy = sum(pcm[b] * pcm[b] for b in frame) / len(frame)
    if energy == 0:
        return float("-inf")
    return 10 * math.log10(energy / (32768.0 * 32768.0))


def speech_spans(
    ulaw: bytes, threshold_dbfs: float = SPEECH_DBFS, min_gap_ms: int = 200
) -> list[tuple[float, float]]:
    """Find where speech is, as ``(start_s, end_s)`` spans.

    Frames above ``threshold_dbfs`` are speech. Pauses shorter than ``min_gap_ms`` (between
    words) are bridged so a sentence comes back as one span.
    """
    spans: list[tuple[float, float]] = []
    frame_s = FRAME_MS / 1000
    max_gap = min_gap_ms / 1000
    for i, frame in enumerate(frames(ulaw)):
        if level_dbfs(frame) < threshold_dbfs:
            continue
        start, end = i * frame_s, (i + 1) * frame_s
        if spans and start - spans[-1][1] <= max_gap:
            spans[-1] = (spans[-1][0], end)
        else:
            spans.append((start, end))
    return spans


def first_speech_s(ulaw: bytes, threshold_dbfs: float = SPEECH_DBFS) -> float | None:
    """Offset of the first speech frame, or ``None`` if the audio is all silence."""
    spans = speech_spans(ulaw, threshold_dbfs)
    return spans[0][0] if spans else None
