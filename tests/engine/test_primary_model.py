"""Milestone 5.3: Persistent primary AI model config, validation, and switch tests."""

from __future__ import annotations

import asyncio
import os
import struct
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from openjarvis.engine.lifecycle import InsufficientMemoryError, ModelLifecycleManager
from openjarvis.engine.primary_model import (
    DEFAULT_PRIMARY_MODEL_ID,
    PrimaryModelError,
    PrimaryModelStore,
)
from openjarvis.server import lucus_router as lr


def _write_gguf(path: Path, arch: str) -> None:
    def _s(val: str) -> bytes:
        b = val.encode("utf-8")
        return struct.pack("<Q", len(b)) + b

    buf = bytearray(b"GGUF")
    buf += struct.pack("<IQQ", 3, 0, 1)
    buf += _s("general.architecture")
    buf += struct.pack("<I", 8)
    buf += _s(arch)
    path.write_bytes(bytes(buf))


class TestPrimaryModelConfig(unittest.TestCase):
    def test_persistence_validation_and_failed_switch_preserves_previous(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = Path(tmp) / "lucus_primary_model.json"
            store = PrimaryModelStore(cfg_path)
            default_cfg = store.load()
            self.assertEqual(default_cfg.model_id, DEFAULT_PRIMARY_MODEL_ID)
            self.assertFalse(default_cfg.enable_thinking)
            self.assertEqual(default_cfg.ctx_size, 1024)

            p_llm = Path(tmp) / "Qwen3-1.7B-Q4_K_M.gguf"
            _write_gguf(p_llm, "qwen3")
            p_clip = Path(tmp) / "mmproj-model-f16.gguf"
            _write_gguf(p_clip, "clip")
            p_missing = Path(tmp) / "does-not-exist.gguf"

            # Reject missing file & clip projector
            with self.assertRaises(PrimaryModelError):
                store.validate_candidate(p_missing, check_ram=False)
            with self.assertRaises(PrimaryModelError):
                store.validate_candidate(p_clip, check_ram=False)

            mgr = ModelLifecycleManager()
            with patch("openjarvis.engine.primary_model.psutil.virtual_memory") as pm_vm, \
                 patch("openjarvis.engine.lifecycle.psutil.virtual_memory") as lc_vm:
                pm_vm.return_value.available = 8 * 1024**3
                pm_vm.return_value.total = 16 * 1024**3
                lc_vm.return_value.available = 8 * 1024**3
                lc_vm.return_value.total = 16 * 1024**3
                switched = asyncio.run(store.switch_primary(mgr, p_llm, ctx_size=1024))
            self.assertEqual(switched.model_id, "Qwen3-1.7B-Q4_K_M.gguf")
            self.assertIsNotNone(switched.last_activated_at)

            # Simulate app restart: reload from disk
            reloaded = PrimaryModelStore(cfg_path).load()
            self.assertEqual(reloaded.model_id, "Qwen3-1.7B-Q4_K_M.gguf")
            self.assertEqual(reloaded.last_activated_at, switched.last_activated_at)

            # Insufficient RAM preserves previous config
            p_alt = Path(tmp) / "SmolLM3-Q4_K_M.gguf"
            _write_gguf(p_alt, "smollm3")
            with patch("openjarvis.engine.primary_model.psutil.virtual_memory") as pm_vm:
                pm_vm.return_value.available = 512 * 1024 * 1024
                pm_vm.return_value.total = 16 * 1024**3
                with self.assertRaises(InsufficientMemoryError):
                    asyncio.run(store.switch_primary(mgr, p_alt, ctx_size=1024))
            self.assertEqual(PrimaryModelStore(cfg_path).load().model_id, "Qwen3-1.7B-Q4_K_M.gguf")

    def test_primary_model_endpoints_and_path_traversal_blocked(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            lr._primary_store = PrimaryModelStore(Path(tmp) / "lucus_primary_model.json")
            app = FastAPI()
            app.include_router(lr.lucus_router)
            client = TestClient(app)

            r_get = client.get("/v1/lucus/models/primary")
            self.assertEqual(r_get.status_code, 200)
            self.assertEqual(r_get.json()["modelId"], "Qwen3-1.7B-Q4_K_M.gguf")

            r_bad = client.post("/v1/lucus/models/primary/switch", json={"model_id": "../evil.gguf"})
            self.assertEqual(r_bad.status_code, 400)
            lr._primary_store = None
