"""Local voice-profile storage. Samples never leave the device."""
from __future__ import annotations

import json
import time
import uuid
from dataclasses import asdict, dataclass
from pathlib import Path

from .errors import EngineError


@dataclass
class VoiceProfile:
    id: str
    name: str
    sample_path: str
    duration_seconds: float | None
    consent_confirmed: bool
    created_at: float


ALLOWED_SAMPLE_EXTS = {".wav", ".mp3", ".m4a", ".webm", ".ogg", ".flac"}
MAX_SAMPLE_BYTES = 25 * 1024 * 1024


class VoiceStore:
    def __init__(self, data_dir: Path):
        self.data_dir = Path(data_dir)
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.samples_dir = self.data_dir / "voices"
        self.samples_dir.mkdir(parents=True, exist_ok=True)
        self.index_path = self.data_dir / "voices.json"

    def _load(self) -> list[VoiceProfile]:
        if not self.index_path.exists():
            return []
        raw = json.loads(self.index_path.read_text(encoding="utf-8"))
        return [VoiceProfile(**item) for item in raw]

    def _save(self, profiles: list[VoiceProfile]) -> None:
        self.index_path.write_text(
            json.dumps([asdict(p) for p in profiles], indent=2), encoding="utf-8")

    def list(self) -> list[VoiceProfile]:
        return self._load()

    def add(self, name: str, sample_path: str, duration_seconds: float | None,
            consent_confirmed: bool) -> VoiceProfile:
        if not consent_confirmed:
            raise EngineError(
                "CONSENT_REQUIRED",
                "Please confirm this is your voice, or that you have the "
                "speaker's permission to clone it.")
        if not name.strip():
            raise EngineError("NAME_REQUIRED", "Give this voice a name.")
        if duration_seconds is not None and duration_seconds < 3:
            raise EngineError("SAMPLE_TOO_SHORT",
                              "Voice sample is too short. Record 10-30 seconds of clean speech.")
        profile = VoiceProfile(
            id=uuid.uuid4().hex[:12], name=name.strip(), sample_path=sample_path,
            duration_seconds=duration_seconds, consent_confirmed=True,
            created_at=time.time())
        profiles = self._load()
        profiles.append(profile)
        self._save(profiles)
        return profile

    def get(self, voice_id: str) -> VoiceProfile:
        for profile in self._load():
            if profile.id == voice_id:
                return profile
        raise EngineError("UNKNOWN_VOICE", f"Unknown voice profile: {voice_id}")

    def add_sample(self, name: str, audio: bytes, extension: str,
                   duration_seconds: float | None,
                   consent_confirmed: bool) -> VoiceProfile:
        """Save uploaded/recorded sample bytes under app-data/voices/.

        The profile stores the real on-disk path so generation can pass it
        to the model as the audio prompt. Bytes never leave the device.
        """
        ext = extension.lower()
        if not ext.startswith("."):
            ext = "." + ext
        if ext not in ALLOWED_SAMPLE_EXTS:
            raise EngineError(
                "SAMPLE_FORMAT",
                f"Unsupported sample format '{ext}'. Use WAV, MP3, M4A, "
                "WebM, OGG or FLAC.")
        if not audio:
            raise EngineError("SAMPLE_EMPTY", "The voice sample is empty.")
        if len(audio) > MAX_SAMPLE_BYTES:
            raise EngineError(
                "SAMPLE_TOO_LARGE",
                "That sample file is too large. A clean 10-30 second "
                "recording is plenty.")
        # Validate consent/name/duration before writing anything.
        profile = self.add(name, "", duration_seconds, consent_confirmed)
        dest = self.samples_dir / f"{profile.id}{ext}"
        dest.write_bytes(audio)
        profiles = self._load()
        for item in profiles:
            if item.id == profile.id:
                item.sample_path = str(dest)
        self._save(profiles)
        return self.get(profile.id)

    def delete(self, voice_id: str) -> None:
        profiles = self._load()
        for profile in profiles:
            if profile.id == voice_id and profile.sample_path:
                path = Path(profile.sample_path)
                # Only ever delete files we saved under app-data/voices/.
                try:
                    if path.resolve().parent == self.samples_dir.resolve():
                        path.unlink(missing_ok=True)
                except OSError:
                    pass
        self._save([p for p in profiles if p.id != voice_id])
