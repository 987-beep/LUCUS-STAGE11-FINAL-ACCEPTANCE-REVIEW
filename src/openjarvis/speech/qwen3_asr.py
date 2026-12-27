"""Milestone 6.0B: Local Qwen3-ASR provider via llama.cpp llama-mtmd-cli.exe.

Uses strictly local model and projector GGUF files from A:\\L\\Models.
Never downloads models, never uses cloud fallbacks, never persists raw audio.
"""

from __future__ import annotations

import subprocess
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional

DEFAULT_MTMD_BIN = Path(r"A:\L\LUCUS\runtime\llama.cpp\llama-mtmd-cli.exe")
DEFAULT_ASR_MODEL = Path(r"A:\L\Models\Qwen3-ASR-0.6B-Q8_0.gguf")
DEFAULT_ASR_MMPROJ = Path(r"A:\L\Models\mmproj-Qwen3-ASR-0.6B-Q8_0.gguf")
ALLOWED_AUDIO_EXTS = frozenset({".wav", ".mp3", ".flac", ".ogg"})
MAX_AUDIO_BYTES = 25 * 1024 * 1024  # 25 MiB bound


class Qwen3ASRError(RuntimeError):
    """Raised when Qwen3-ASR validation or execution fails."""


@dataclass
class Qwen3ASRConfig:
    binary_path: Path = DEFAULT_MTMD_BIN
    model_path: Path = DEFAULT_ASR_MODEL
    mmproj_path: Path = DEFAULT_ASR_MMPROJ
    threads: int = 2
    ctx_size: int = 1024
    timeout_s: float = 60.0
    max_audio_bytes: int = MAX_AUDIO_BYTES


class Qwen3ASRProvider:
    """Thread-safe local ASR provider wrapping llama-mtmd-cli.exe."""

    def __init__(self, config: Optional[Qwen3ASRConfig] = None) -> None:
        self.config = config or Qwen3ASRConfig()
        self._lock = threading.Lock()

    def status(self) -> Dict[str, Any]:
        bin_ok = self.config.binary_path.is_file()
        model_ok = self.config.model_path.is_file()
        mmproj_ok = self.config.mmproj_path.is_file()
        ready = bin_ok and model_ok and mmproj_ok
        missing = []
        if not bin_ok:
            missing.append(str(self.config.binary_path))
        if not model_ok:
            missing.append(str(self.config.model_path))
        if not mmproj_ok:
            missing.append(str(self.config.mmproj_path))
        return {
            "provider": "qwen3_asr_llama_mtmd",
            "localOnly": True,
            "cloudFallbackAllowed": False,
            "ready": ready,
            "binaryPath": str(self.config.binary_path),
            "modelPath": str(self.config.model_path),
            "mmprojPath": str(self.config.mmproj_path),
            "missingPaths": missing,
        }

    def validate_audio_path(self, audio_path: Path) -> Path:
        p = Path(audio_path)
        if not p.is_file():
            raise Qwen3ASRError(f"Audio file not found: {p}")
        if p.suffix.lower() not in ALLOWED_AUDIO_EXTS:
            raise Qwen3ASRError(f"Unsupported audio format: {p.suffix!r}")
        size = p.stat().st_size
        if size <= 0:
            raise Qwen3ASRError("Audio file is empty.")
        if size > self.config.max_audio_bytes:
            raise Qwen3ASRError(f"Audio file exceeds {self.config.max_audio_bytes} byte limit.")
        return p.resolve()

    def build_command(self, audio_path: Path, *, language: str = "auto") -> List[str]:
        st = self.status()
        if not st["ready"]:
            raise Qwen3ASRError(f"Qwen3-ASR runtime/assets missing: {st['missingPaths']}")
        resolved_audio = self.validate_audio_path(audio_path)
        prompt = "Transcribe the audio accurately."
        if language and language.lower() in {"en", "hi", "hinglish"}:
            prompt = f"Transcribe the audio accurately in {language}."
        return [
            str(self.config.binary_path),
            "-m",
            str(self.config.model_path),
            "--mmproj",
            str(self.config.mmproj_path),
            "--audio",
            str(resolved_audio),
            "-p",
            prompt,
            "--no-mmproj-offload",
            "-t",
            str(max(1, int(self.config.threads))),
            "-c",
            str(max(256, int(self.config.ctx_size))),
        ]

    def transcribe(
        self,
        audio_path: Path,
        *,
        language: str = "auto",
        cancel_event: Optional[threading.Event] = None,
    ) -> Dict[str, Any]:
        cmd = self.build_command(audio_path, language=language)
        if cancel_event is not None and cancel_event.is_set():
            return {"ok": False, "cancelled": True, "transcript": "", "detail": "Cancelled before start."}
        t0 = time.monotonic()
        with self._lock:
            proc = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                errors="replace",
            )
            try:
                deadline = t0 + self.config.timeout_s
                while proc.poll() is None:
                    if cancel_event is not None and cancel_event.is_set():
                        proc.terminate()
                        proc.wait(timeout=5)
                        return {"ok": False, "cancelled": True, "transcript": "", "detail": "Cancelled."}
                    if time.monotonic() > deadline:
                        proc.kill()
                        proc.wait(timeout=5)
                        return {"ok": False, "cancelled": False, "transcript": "", "detail": "Timed out."}
                    time.sleep(0.05)
                out, err = proc.communicate(timeout=2)
                elapsed_ms = round((time.monotonic() - t0) * 1000, 1)
                if proc.returncode != 0:
                    return {
                        "ok": False,
                        "cancelled": False,
                        "transcript": "",
                        "elapsedMs": elapsed_ms,
                        "detail": (err or out).strip()[:400],
                    }
                return {
                    "ok": True,
                    "cancelled": False,
                    "transcript": out.strip(),
                    "elapsedMs": elapsed_ms,
                    "provider": "qwen3_asr_llama_mtmd",
                }
            finally:
                if proc.poll() is None:
                    proc.kill()
                    proc.wait(timeout=2)
