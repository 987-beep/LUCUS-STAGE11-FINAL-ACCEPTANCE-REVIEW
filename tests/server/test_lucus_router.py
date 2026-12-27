"""Integration tests for Stage 4.5–4.9 FastAPI lucus_router."""

from __future__ import annotations

import io
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from openjarvis.memory.lucus_memory import LucusMemoryStore
from openjarvis.server import lucus_router as lr


class TestLucusRouter(unittest.TestCase):
    def _make_client(self, tmp: str) -> TestClient:
        lr._memory_store = LucusMemoryStore(Path(tmp) / "mem.db")
        app = FastAPI()
        app.include_router(lr.lucus_router)
        return TestClient(app)

    def test_status_and_memory_crud_and_export(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            client = self._make_client(tmp)
            try:
                r = client.get("/v1/lucus/status")
                self.assertEqual(r.status_code, 200)
                body = r.json()
                self.assertIn("availableRamMb", body)
                self.assertIn("queuedRequests", body)
                self.assertIn("voiceStatus", body)
                self.assertEqual(body["lifecycleState"], "IDLE")

                r = client.post("/v1/lucus/memory", json={"content": "Prefer local models"})
                self.assertEqual(r.status_code, 200)
                mid = r.json()["id"]

                # Secret rejection
                r = client.post("/v1/lucus/memory", json={"content": "sk-1234567890abcdef1234567890"})
                self.assertEqual(r.status_code, 400)

                # Edit
                r = client.put(f"/v1/lucus/memory/{mid}", json={"content": "Prefer Ollama models"})
                self.assertEqual(r.status_code, 200)
                self.assertEqual(client.get("/v1/lucus/memory").json()[0]["content"], "Prefer Ollama models")

                # Export
                r = client.get("/v1/lucus/memory/export")
                self.assertEqual(r.status_code, 200)
                self.assertEqual(len(r.json()), 1)

                # Delete
                r = client.delete(f"/v1/lucus/memory/{mid}")
                self.assertEqual(r.status_code, 200)
                self.assertEqual(client.get("/v1/lucus/memory").json(), [])
            finally:
                lr._memory_store = None

    def test_model_unload_endpoint(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            client = self._make_client(tmp)
            try:
                r = client.post("/v1/lucus/model/unload")
                self.assertEqual(r.status_code, 200)
                self.assertIsNone(r.json()["activeModel"])
                self.assertEqual(r.json()["lifecycleState"], "IDLE")
            finally:
                lr._memory_store = None

    def test_ptt_rejects_invalid_magic_bytes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            client = self._make_client(tmp)
            try:
                r = client.post(
                    "/v1/lucus/ptt/transcribe",
                    files={"file": ("bad.wav", io.BytesIO(b"NOT_AUDIO_DATA"), "audio/wav")},
                )
                self.assertEqual(r.status_code, 400)
            finally:
                lr._memory_store = None

    def test_ptt_rejects_oversized_upload(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            client = self._make_client(tmp)
            try:
                oversized = b"RIFF" + (b"\x00" * (10 * 1024 * 1024 + 64))
                r = client.post(
                    "/v1/lucus/ptt/transcribe",
                    files={"file": ("big.wav", io.BytesIO(oversized), "audio/wav")},
                )
                self.assertEqual(r.status_code, 413)
            finally:
                lr._memory_store = None

    def test_ptt_invokes_faster_whisper_cpu_int8_and_cleans_tempfile(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            client = self._make_client(tmp)
            seen_path: list[str] = []
            fake_backend = MagicMock()

            def _fake_transcribe(path: str):
                seen_path.append(path)
                return SimpleNamespace(text="hello from whisper")

            fake_backend.transcribe.side_effect = _fake_transcribe
            try:
                with patch(
                    "openjarvis.speech.faster_whisper.FasterWhisperBackend",
                    return_value=fake_backend,
                ) as cls_mock:
                    r = client.post(
                        "/v1/lucus/ptt/transcribe",
                        files={"file": ("clip.wav", io.BytesIO(b"RIFF\x00\x00\x00\x00WAVE"), "audio/wav")},
                    )
                self.assertEqual(r.status_code, 200)
                self.assertEqual(r.json(), {"text": "hello from whisper", "autoSubmitted": False})
                cls_mock.assert_called_once_with(device="cpu", compute_type="int8", cpu_threads=2)
                self.assertEqual(len(seen_path), 1)
                self.assertFalse(Path(seen_path[0]).exists(), "Temp audio file was not cleaned up")
            finally:
                lr._memory_store = None


if __name__ == "__main__":
    unittest.main()
