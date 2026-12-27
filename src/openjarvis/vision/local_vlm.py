"""Milestone 6.1B: Local-only Vision & Screen Understanding Provider.

Uses existing llama.cpp llama-mtmd-cli.exe and local GGUF VLM + projector pairs
in A:\\L\\Models. Never downloads models, never calls cloud vision APIs, never
captures the screen automatically, and marks all vision output as untrusted.
"""

from __future__ import annotations

import io
import subprocess
import tempfile
import threading
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional

DEFAULT_MTMD_BIN = Path(r"A:\L\LUCUS\runtime\llama.cpp\llama-mtmd-cli.exe")
MODEL_PAIRS: Dict[str, Dict[str, Path]] = {
    "minicpm_v_1b": {
        "model": Path(r"A:\L\Models\MiniCPM-V-4_7-1B-Q4_K_M.gguf"),
        "mmproj": Path(r"A:\L\Models\mmproj-model-f16.gguf"),
    },
    "qwen25_vl_3b": {
        "model": Path(r"A:\L\Models\Qwen2.5-VL-3B-Instruct-Q4_K_M.gguf"),
        "mmproj": Path(r"A:\L\Models\mmproj-Qwen2.5-VL-3B-Instruct-Q8_0.gguf"),
    },
}
MAX_IMAGE_BYTES = 15 * 1024 * 1024  # 15 MiB upload bound
MAX_RAW_DIM = 8192
MAX_MODEL_DIM = 768
MAX_QUESTION_LEN = 500


class VisionError(RuntimeError):
    """Raised when vision validation, capture, or inference fails."""


@dataclass
class VisionConfig:
    pair_id: str = "minicpm_v_1b"
    binary_path: Path = DEFAULT_MTMD_BIN
    threads: int = 2
    ctx_size: int = 1024
    timeout_s: float = 90.0
    max_model_dim: int = MAX_MODEL_DIM


def list_monitors() -> Dict[str, Any]:
    """Enumerate available local display monitors without capturing any pixels."""
    try:
        import mss  # type: ignore[import-not-found]

        with mss.mss() as sct:
            monitors = []
            for idx, mon in enumerate(sct.monitors):
                if idx == 0:
                    continue
                monitors.append(
                    {
                        "index": idx,
                        "width": int(mon.get("width", 0)),
                        "height": int(mon.get("height", 0)),
                        "left": int(mon.get("left", 0)),
                        "top": int(mon.get("top", 0)),
                    }
                )
            return {"available": True, "reason": "", "monitors": monitors}
    except Exception as exc:
        return {"available": False, "reason": str(exc), "monitors": []}


def capture_monitor_png(monitor_index: int = 1, *, max_dim: int = MAX_MODEL_DIM) -> Dict[str, Any]:
    """Explicit single-shot screenshot capture of one monitor via mss."""
    try:
        import mss  # type: ignore[import-not-found]
        from PIL import Image  # type: ignore[import-not-found]

        with mss.mss() as sct:
            if monitor_index < 1 or monitor_index >= len(sct.monitors):
                raise VisionError(f"Invalid monitor index: {monitor_index}")
            shot = sct.grab(sct.monitors[monitor_index])
            img = Image.frombytes("RGB", shot.size, shot.rgb)
            if max(img.size) > max_dim:
                img.thumbnail((max_dim, max_dim))
            buf = io.BytesIO()
            img.save(buf, format="PNG")
            return {
                "ok": True,
                "monitorIndex": monitor_index,
                "width": img.size[0],
                "height": img.size[1],
                "pngBytes": buf.getvalue(),
            }
    except VisionError:
        raise
    except Exception as exc:
        raise VisionError(f"Screen capture failed: {exc}") from exc


def validate_and_resize_image(data: bytes, *, max_dim: int = MAX_MODEL_DIM) -> bytes:
    """Validate uploaded image bytes with PIL and resize safely to bounded PNG."""
    if not data:
        raise VisionError("Empty image upload.")
    if len(data) > MAX_IMAGE_BYTES:
        raise VisionError(f"Image exceeds {MAX_IMAGE_BYTES} byte limit.")
    is_png = data[:8] == b"\x89PNG\r\n\x1a\n"
    is_jpeg = data[:3] == b"\xff\xd8\xff"
    is_webp = len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP"
    if not (is_png or is_jpeg or is_webp):
        raise VisionError("Unsupported image format (expected PNG, JPEG, or WEBP).")
    try:
        from PIL import Image  # type: ignore[import-not-found]

        with Image.open(io.BytesIO(data)) as img:
            w, h = img.size
            if w <= 0 or h <= 0:
                raise VisionError("Image has invalid dimensions.")
            if w > MAX_RAW_DIM or h > MAX_RAW_DIM:
                raise VisionError(f"Image dimensions ({w}x{h}) exceed {MAX_RAW_DIM}px limit.")
            rgb = img.convert("RGB")
            if max(rgb.size) > max_dim:
                rgb.thumbnail((max_dim, max_dim))
            out = io.BytesIO()
            rgb.save(out, format="PNG")
            return out.getvalue()
    except VisionError:
        raise
    except Exception as exc:
        raise VisionError("Malformed or unreadable image data.") from exc


class LocalVisionProvider:
    """Thread-safe local VLM provider wrapping llama-mtmd-cli.exe."""

    def __init__(self, config: Optional[VisionConfig] = None) -> None:
        self.config = config or VisionConfig()
        self._lock = threading.Lock()
        self._cancel_event = threading.Event()

    def _pair(self) -> Dict[str, Path]:
        if self.config.pair_id not in MODEL_PAIRS:
            raise VisionError(f"Unknown vision model pair: {self.config.pair_id!r}")
        return MODEL_PAIRS[self.config.pair_id]

    def status(self) -> Dict[str, Any]:
        pair = self._pair()
        bin_ok = self.config.binary_path.is_file()
        model_ok = pair["model"].is_file()
        mmproj_ok = pair["mmproj"].is_file()
        ready = bin_ok and model_ok and mmproj_ok
        missing: List[str] = []
        if not bin_ok:
            missing.append(str(self.config.binary_path))
        if not model_ok:
            missing.append(str(pair["model"]))
        if not mmproj_ok:
            missing.append(str(pair["mmproj"]))
        return {
            "provider": "llama_mtmd_local_vlm",
            "localOnly": True,
            "cloudFallbackAllowed": False,
            "selectedPair": self.config.pair_id,
            "availablePairs": list(MODEL_PAIRS.keys()),
            "ready": ready,
            "binaryPath": str(self.config.binary_path),
            "modelPath": str(pair["model"]),
            "mmprojPath": str(pair["mmproj"]),
            "missingPaths": missing,
        }

    def build_command(self, image_path: Path, prompt: str) -> List[str]:
        st = self.status()
        if not st["ready"]:
            raise VisionError(f"Vision runtime/assets missing: {st['missingPaths']}")
        clean_prompt = (prompt or "What is visible on this image?").strip()[:MAX_QUESTION_LEN]
        return [
            str(self.config.binary_path),
            "-m",
            st["modelPath"],
            "--mmproj",
            st["mmprojPath"],
            "--image",
            str(image_path),
            "-p",
            clean_prompt,
            "--no-mmproj-offload",
            "-t",
            str(max(1, int(self.config.threads))),
            "-c",
            str(max(256, int(self.config.ctx_size))),
        ]

    def cancel(self) -> Dict[str, Any]:
        self._cancel_event.set()
        return {"cancelled": True}

    def analyze_bytes(self, raw_image: bytes, prompt: str) -> Dict[str, Any]:
        png_bytes = validate_and_resize_image(raw_image, max_dim=self.config.max_model_dim)
        self._cancel_event.clear()
        with tempfile.TemporaryDirectory(prefix="lucus_vis_") as tmp_dir:
            img_path = Path(tmp_dir) / f"img_{uuid.uuid4().hex}.png"
            img_path.write_bytes(png_bytes)
            try:
                cmd = self.build_command(img_path, prompt)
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
                            if self._cancel_event.is_set():
                                proc.terminate()
                                proc.wait(timeout=5)
                                return {
                                    "ok": False,
                                    "cancelled": True,
                                    "untrustedContent": True,
                                    "response": "",
                                    "detail": "Vision analysis cancelled.",
                                }
                            if time.monotonic() > deadline:
                                proc.kill()
                                proc.wait(timeout=5)
                                return {
                                    "ok": False,
                                    "cancelled": False,
                                    "untrustedContent": True,
                                    "response": "",
                                    "detail": "Vision analysis timed out.",
                                }
                            time.sleep(0.05)
                        out, err = proc.communicate(timeout=2)
                        elapsed_ms = round((time.monotonic() - t0) * 1000, 1)
                        if proc.returncode != 0:
                            return {
                                "ok": False,
                                "cancelled": False,
                                "untrustedContent": True,
                                "response": "",
                                "elapsedMs": elapsed_ms,
                                "detail": (err or out).strip()[:400],
                            }
                        return {
                            "ok": True,
                            "cancelled": False,
                            "untrustedContent": True,
                            "response": out.strip()[:4000],
                            "elapsedMs": elapsed_ms,
                            "modelPair": self.config.pair_id,
                        }
                    finally:
                        if proc.poll() is None:
                            proc.kill()
                            proc.wait(timeout=2)
            finally:
                try:
                    img_path.unlink(missing_ok=True)
                except OSError:
                    pass
