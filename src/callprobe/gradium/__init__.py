"""Clients for Gradium's hosted speech API (https://docs.gradium.ai).

On every call Gradium is the agent's ears (live STT, with an end-of-turn signal) and its voice
(streaming TTS in the call's language).
"""

from callprobe.gradium.client import GradiumConfig, GradiumError
from callprobe.gradium.stt import Listener
from callprobe.gradium.tts import SpeechPool, SpeechStream

__all__ = ["GradiumConfig", "GradiumError", "Listener", "SpeechPool", "SpeechStream"]
