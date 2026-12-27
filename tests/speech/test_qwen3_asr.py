"""Milestone 6.0B tests for Qwen3ASRProvider path validation, command building, and cancellation."""

from __future__ import annotations

import tempfile
import threading
import unittest
from pathlib import Path

from openjarvis.speech.qwen3_asr import (
    DEFAULT_ASR_MMPROJ,
    DEFAULT_ASR_MODEL,
    DEFAULT_MTMD_BIN,
    Qwen3ASRConfig,
    Qwen3ASRError,
    Qwen3ASRProvider,
)


class TestQwen3ASRProvider(unittest.TestCase):
    def test_status_detects_installed_local_assets(self) -> None:
        prov = Qwen3ASRProvider()
        st = prov.status()
        self.assertTrue(st["localOnly"])
        self.assertFalse(st["cloudFallbackAllowed"])
        self.assertEqual(st["binaryPath"], str(DEFAULT_MTMD_BIN))
        self.assertEqual(st["modelPath"], str(DEFAULT_ASR_MODEL))
        self.assertEqual(st["mmprojPath"], str(DEFAULT_ASR_MMPROJ))
        if DEFAULT_MTMD_BIN.is_file() and DEFAULT_ASR_MODEL.is_file() and DEFAULT_ASR_MMPROJ.is_file():
            self.assertTrue(st["ready"])

    def test_missing_model_and_invalid_audio_rejected(self) -> None:
        prov = Qwen3ASRProvider(Qwen3ASRConfig(model_path=Path(r"A:\L\Models\does_not_exist.gguf")))
        self.assertFalse(prov.status()["ready"])
        with tempfile.TemporaryDirectory() as tmp:
            wav = Path(tmp) / "a.wav"
            wav.write_bytes(b"RIFF" + b"\x00" * 40)
            with self.assertRaises(Qwen3ASRError):
                prov.build_command(wav)

            bad = Path(tmp) / "evil.exe"
            bad.write_bytes(b"MZ")
            with self.assertRaises(Qwen3ASRError):
                prov.validate_audio_path(bad)

            empty = Path(tmp) / "empty.wav"
            empty.write_bytes(b"")
            with self.assertRaises(Qwen3ASRError):
                prov.validate_audio_path(empty)

    def test_build_command_uses_local_flags_only_and_cancel_before_start(self) -> None:
        prov = Qwen3ASRProvider()
        if not prov.status()["ready"]:
            self.skipTest("Local Qwen3-ASR assets or llama-mtmd-cli.exe not present.")
        with tempfile.TemporaryDirectory() as tmp:
            wav = Path(tmp) / "test.wav"
            wav.write_bytes(b"RIFF" + b"\x00" * 40)
            cmd = prov.build_command(wav, language="en")
            self.assertIn("-m", cmd)
            self.assertIn("--mmproj", cmd)
            self.assertIn("--audio", cmd)
            self.assertIn("--no-mmproj-offload", cmd)
            self.assertNotIn("-hf", cmd)
            self.assertNotIn("--mmproj-url", cmd)

            ev = threading.Event()
            ev.set()
            res = prov.transcribe(wav, cancel_event=ev)
            self.assertFalse(res["ok"])
            self.assertTrue(res["cancelled"])

    def test_m60cr_upload_security_and_arbitrary_path_removed(self) -> None:
        from fastapi import FastAPI
        from fastapi.testclient import TestClient
        from openjarvis.server import lucus_router as lr

        app = FastAPI()
        app.include_router(lr.lucus_router)
        client = TestClient(app)

        # Arbitrary path endpoint must no longer exist.
        r_old = client.post("/v1/lucus/voice/transcribe-file", json={"audio_path": r"C:\Windows\win.ini"})
        self.assertEqual(r_old.status_code, 404)

        # Invalid magic bytes disguised as .wav must be rejected (400).
        r_bad = client.post(
            "/v1/lucus/voice/transcribe-upload",
            files={"file": ("fake.wav", b"MZ\x90\x00not_real_audio", "audio/wav")},
        )
        self.assertEqual(r_bad.status_code, 400)

        # Empty upload rejected (400).
        r_empty = client.post(
            "/v1/lucus/voice/transcribe-upload",
            files={"file": ("empty.wav", b"", "audio/wav")},
        )
        self.assertEqual(r_empty.status_code, 400)

    def test_m60dr_wav_decode_duration_and_channel_validation(self) -> None:
        import io
        import wave
        from fastapi import FastAPI
        from fastapi.testclient import TestClient
        from openjarvis.server import lucus_router as lr

        app = FastAPI()
        app.include_router(lr.lucus_router)
        client = TestClient(app)

        # Truncated RIFF/WAVE rejected by stdlib wave decoder
        r_trunc = client.post(
            "/v1/lucus/voice/transcribe-upload",
            files={"file": ("trunc.wav", b"RIFF\x24\x00\x00\x00WAVEfmt ", "audio/wav")},
        )
        self.assertEqual(r_trunc.status_code, 400)

        # Invalid channel count (3 channels) rejected
        buf = io.BytesIO()
        with wave.open(buf, "wb") as wf:
            wf.setnchannels(3)
            wf.setsampwidth(2)
            wf.setframerate(16000)
            wf.writeframes(b"\x00\x00" * 300)
        r_ch = client.post(
            "/v1/lucus/voice/transcribe-upload",
            files={"file": ("ch3.wav", buf.getvalue(), "audio/wav")},
        )
        self.assertEqual(r_ch.status_code, 400)


if __name__ == "__main__":
    unittest.main()
