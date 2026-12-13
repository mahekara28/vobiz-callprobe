"""Clients for Gradium's hosted speech API (https://docs.gradium.ai).

callprobe uses Gradium twice on every call: TTS turns scenario text into a native-sounding
caller, and STT turns the agent's replies back into text so they can be scored.
"""

from callprobe.gradium.client import GradiumConfig, GradiumError
from callprobe.gradium.stt import Transcript, Word, transcribe
from callprobe.gradium.tts import synthesize

__all__ = ["GradiumConfig", "GradiumError", "Transcript", "Word", "synthesize", "transcribe"]
