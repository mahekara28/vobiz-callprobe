"""Phone audio as Vobiz carries it: G.711 mu-law, 8 kHz, 20 ms frames of 160 bytes.

Gradium speaks and hears exactly this format (``ulaw_8000``), so callprobe never resamples:
it only slices Gradium's audio into frames for Vobiz.
"""

SAMPLE_RATE = 8000
FRAME_MS = 20
FRAME_BYTES = SAMPLE_RATE * FRAME_MS // 1000  # 160 bytes of mu-law per 20 ms frame
ULAW_SILENCE = 0xFF  # mu-law code for a zero sample, used to pad the last frame
