"""Milestone 6.0: Local-only Voice Assistant pipeline manager.

Provides hardware audio-device discovery, local STT/TTS provider availability
reporting, interruption/cancellation coordination, and strict cloud-blocking
(cloud TTS/STT such as edge_tts, deepgram, elevenlabs, openai are rejected).
Wake-word listening is disabled by default; push-to-talk is the default mode.
"""

from __future__ import annotations

import importlib.util
import threading
from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List, Optional

BLOCKED_CLOUD_SPEECH_PROVIDERS = frozenset(
    {"edge_tts", "deepgram", "elevenlabs", "elevenlabs_tts", "openai_tts", "openai_whisper", "cartesia", "cartesia_tts"}
)
SUPPORTED_LANGUAGES = frozenset({"auto", "en", "hi", "hinglish"})


class VoiceSecurityError(PermissionError):
    """Raised when attempting to use a blocked cloud speech provider."""


@dataclass
class VoiceConfig:
    language: str = "auto"  # auto | en | hi | hinglish
    speed: float = 1.0  # 0.5 - 2.0
    volume: float = 1.0  # 0.0 - 1.0
    input_device_id: Optional[int] = None
    output_device_id: Optional[int] = None
    wake_word_enabled: bool = False  # Always disabled by default
    persist_raw_audio: bool = False  # Always False by default for privacy

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def _has_module(name: str) -> bool:
    return importlib.util.find_spec(name) is not None


def assert_local_speech_provider(provider: str) -> None:
    low = provider.strip().lower()
    if low in BLOCKED_CLOUD_SPEECH_PROVIDERS:
        raise VoiceSecurityError(f"Cloud speech provider '{provider}' is blocked by LUCUS local-only policy.")


def list_audio_devices() -> Dict[str, Any]:
    """Query real local audio input/output devices via sounddevice when available."""
    if not _has_module("sounddevice"):
        return {"available": False, "reason": "sounddevice not installed", "inputs": [], "outputs": []}
    try:
        import sounddevice as sd  # type: ignore[import-not-found]

        devices = sd.query_devices()
        inputs: List[Dict[str, Any]] = []
        outputs: List[Dict[str, Any]] = []
        for idx, dev in enumerate(devices):
            entry = {
                "id": idx,
                "name": str(dev.get("name", f"Device {idx}")),
                "maxInputChannels": int(dev.get("max_input_channels", 0)),
                "maxOutputChannels": int(dev.get("max_output_channels", 0)),
                "defaultSampleRate": float(dev.get("default_samplerate", 0.0)),
            }
            if entry["maxInputChannels"] > 0:
                inputs.append(entry)
            if entry["maxOutputChannels"] > 0:
                outputs.append(entry)
        return {"available": True, "reason": "", "inputs": inputs, "outputs": outputs}
    except Exception as exc:
        return {"available": False, "reason": str(exc), "inputs": [], "outputs": []}


@dataclass
class VoicePipelineManager:
    """Thread-safe coordinator for local voice state, config, and interruption."""

    config: VoiceConfig = field(default_factory=VoiceConfig)
    _lock: threading.RLock = field(default_factory=threading.RLock, init=False, repr=False)
    _cancel_event: threading.Event = field(default_factory=threading.Event, init=False, repr=False)
    _speaking: bool = field(default=False, init=False)
    _recording: bool = field(default=False, init=False)
    _interrupt_count: int = field(default=0, init=False)

    def status(self) -> Dict[str, Any]:
        stt_ready = _has_module("faster_whisper")
        tts_ready = _has_module("kokoro") or _has_module("piper") or _has_module("pyttsx3")
        with self._lock:
            return {
                "mode": "push_to_talk",
                "localOnly": True,
                "cloudFallbackAllowed": False,
                "wakeWordEnabled": self.config.wake_word_enabled,
                "persistRawAudio": False,
                "speaking": self._speaking,
                "recording": self._recording,
                "interruptCount": self._interrupt_count,
                "stt": {
                    "ready": stt_ready,
                    "preferredBackend": "faster_whisper",
                    "missingDependencies": [] if stt_ready else ["faster-whisper"],
                    "languagesVerified": False,
                },
                "tts": {
                    "ready": tts_ready,
                    "preferredBackend": "kokoro",
                    "missingDependencies": [] if tts_ready else ["kokoro", "piper", "pyttsx3"],
                    "cloudBlocked": ["edge_tts", "deepgram", "elevenlabs", "openai_tts", "cartesia_tts"],
                    "languagesVerified": False,
                },
                "config": self.config.to_dict(),
            }

    def update_config(
        self,
        *,
        language: Optional[str] = None,
        speed: Optional[float] = None,
        volume: Optional[float] = None,
        input_device_id: Optional[int] = None,
        output_device_id: Optional[int] = None,
        wake_word_enabled: Optional[bool] = None,
    ) -> VoiceConfig:
        with self._lock:
            if language is not None:
                low = language.strip().lower()
                if low not in SUPPORTED_LANGUAGES:
                    raise ValueError(f"Unsupported language preference: {language!r}")
                self.config.language = low
            if speed is not None:
                if not (0.5 <= float(speed) <= 2.0):
                    raise ValueError("speed must be between 0.5 and 2.0")
                self.config.speed = float(speed)
            if volume is not None:
                if not (0.0 <= float(volume) <= 1.0):
                    raise ValueError("volume must be between 0.0 and 1.0")
                self.config.volume = float(volume)
            if input_device_id is not None:
                self.config.input_device_id = int(input_device_id)
            if output_device_id is not None:
                self.config.output_device_id = int(output_device_id)
            if wake_word_enabled is not None:
                self.config.wake_word_enabled = bool(wake_word_enabled)
            # Raw audio persistence is always disabled by default.
            self.config.persist_raw_audio = False
            return self.config

    def interrupt(self) -> Dict[str, Any]:
        """Cancel active TTS playback or ongoing voice work immediately."""
        with self._lock:
            self._cancel_event.set()
            was_speaking = self._speaking
            was_recording = self._recording
            self._speaking = False
            self._recording = False
            self._interrupt_count += 1
            return {
                "interrupted": True,
                "wasSpeaking": was_speaking,
                "wasRecording": was_recording,
                "interruptCount": self._interrupt_count,
            }

    def clear_cancel(self) -> None:
        with self._lock:
            self._cancel_event.clear()

    @property
    def is_cancelled(self) -> bool:
        return self._cancel_event.is_set()


def list_local_tts_voices() -> Dict[str, Any]:
    """Enumerate installed offline Windows SAPI TTS voices via System.Speech."""
    import json
    import subprocess

    ps = (
        "Add-Type -AssemblyName System.Speech; "
        "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
        "$v = $s.GetInstalledVoices() | ForEach-Object { @{ name=$_.VoiceInfo.Name; culture=$_.VoiceInfo.Culture.Name; gender=$_.VoiceInfo.Gender.ToString() } }; "
        "$s.Dispose(); "
        "$v | ConvertTo-Json -Compress"
    )
    try:
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-Command", ps],
            capture_output=True,
            text=True,
            timeout=10,
            encoding="utf-8",
            errors="replace",
        )
        if proc.returncode != 0 or not proc.stdout.strip():
            return {"available": False, "engine": "windows_sapi", "voices": [], "reason": proc.stderr.strip()[:200]}
        parsed = json.loads(proc.stdout.strip())
        voices = parsed if isinstance(parsed, list) else [parsed]
        return {"available": len(voices) > 0, "engine": "windows_sapi", "voices": voices}
    except Exception as exc:
        return {"available": False, "engine": "windows_sapi", "voices": [], "reason": str(exc)}


def synthesize_sapi_wav_bytes(text: str, *, voice_name: Optional[str] = None, rate: int = 0) -> bytes:
    """Synthesize bounded English text to offline WAV bytes using Windows SAPI."""
    import os
    import subprocess
    import tempfile
    import uuid
    from pathlib import Path

    clean = (text or "").strip()[:1000]
    if not clean:
        raise ValueError("TTS text cannot be empty.")
    clamped_rate = max(-10, min(10, int(rate)))
    with tempfile.TemporaryDirectory(prefix="lucus_tts_") as td:
        out_wav = Path(td) / f"tts_{uuid.uuid4().hex}.wav"
        env = os.environ.copy()
        env["LUCUS_TTS_TEXT"] = clean
        env["LUCUS_TTS_OUT"] = str(out_wav)
        env["LUCUS_TTS_RATE"] = str(clamped_rate)
        env["LUCUS_TTS_VOICE"] = (voice_name or "").strip()
        ps = (
            "Add-Type -AssemblyName System.Speech; "
            "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
            "if ($env:LUCUS_TTS_VOICE) { $s.SelectVoice($env:LUCUS_TTS_VOICE) }; "
            "$s.Rate = [int]$env:LUCUS_TTS_RATE; "
            "$s.SetOutputToWaveFile($env:LUCUS_TTS_OUT); "
            "$s.Speak($env:LUCUS_TTS_TEXT); "
            "$s.Dispose()"
        )
        try:
            proc = subprocess.run(
                ["powershell", "-NoProfile", "-Command", ps],
                capture_output=True,
                text=True,
                timeout=20,
                encoding="utf-8",
                errors="replace",
                env=env,
            )
            if proc.returncode != 0 or not out_wav.is_file():
                raise RuntimeError(f"SAPI TTS synthesis failed: {proc.stderr.strip()[:200]}")
            return out_wav.read_bytes()
        finally:
            try:
                out_wav.unlink(missing_ok=True)
            except OSError:
                pass
