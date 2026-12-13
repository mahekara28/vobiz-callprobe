"""Demo mode: a built-in multilingual agent and simulated speech, for trying callprobe offline.

Nothing in demo mode calls Gradium or Vobiz, and every demo run is marked as simulated in the
results, reports and web UI.
"""

from callprobe.demo.speech import SimulatedSpeech

__all__ = ["SimulatedSpeech"]
