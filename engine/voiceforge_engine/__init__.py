"""VoiceForge Local engine (prototype).

Stdlib-only at import time. Heavy dependencies (torch, chatterbox-tts) are
lazy-imported inside the adapter only when real generation is requested.
"""

__version__ = "0.1.0"
