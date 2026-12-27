"""Milestone 5.1: Tests for llama.cpp runtime integration & lifecycle hooks."""

from __future__ import annotations

import asyncio
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from openjarvis.engine.lifecycle import (
    InsufficientMemoryError,
    ModelLifecycleManager,
    ModelLifecycleState,
)
from openjarvis.engine.llama_runtime import (
    LlamaRuntimeState,
    LlamaServerConfig,
    LlamaServerManager,
    PortConflictError,
    RuntimeAlreadyRunningError,
    RuntimeStartupError,
    build_llama_server_command,
)
from openjarvis.security.local_only import LocalOnlyViolationError
from openjarvis.server import lucus_router as lr


class TestLlamaRuntimeIntegration(unittest.TestCase):
    def test_build_command_enforces_loopback_and_ram_admission(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp) / "llama-server.exe"
            exe.write_bytes(b"MZ")
            model = Path(tmp) / "Qwen3-1.7B-Q4_K_M.gguf"
            model.write_bytes(b"GGUF" + b"\x00" * 1024)

            # Reject non-loopback host
            bad_cfg = LlamaServerConfig(executable=exe, model_path=model, host="0.0.0.0")
            with self.assertRaises(LocalOnlyViolationError):
                build_llama_server_command(bad_cfg)

            # Reject insufficient RAM
            ok_cfg = LlamaServerConfig(executable=exe, model_path=model, host="127.0.0.1", port=11435)
            with patch("openjarvis.engine.llama_runtime.psutil.virtual_memory") as vm_mock:
                vm_mock.return_value.available = 128 * 1024 * 1024
                vm_mock.return_value.total = 16 * 1024**3
                with self.assertRaises(InsufficientMemoryError):
                    build_llama_server_command(ok_cfg)

            # Valid build with sufficient RAM
            with patch("openjarvis.engine.llama_runtime.psutil.virtual_memory") as vm_mock:
                vm_mock.return_value.available = 6 * 1024**3
                vm_mock.return_value.total = 16 * 1024**3
                argv = build_llama_server_command(ok_cfg)
                self.assertIn("--host", argv)
                self.assertIn("127.0.0.1", argv)
                self.assertIn("--threads", argv)
                self.assertIn("2", argv)

    def test_lifecycle_manager_supports_runtime_unload_hook(self) -> None:
        mgr = ModelLifecycleManager()
        events = []

        async def _run() -> None:
            with patch("openjarvis.engine.lifecycle.psutil.virtual_memory") as vm_mock:
                vm_mock.return_value.available = 8 * 1024**3
                vm_mock.return_value.total = 16 * 1024**3
                await mgr.ensure_model_active(
                    "Qwen3-1.7B-Q4_K_M.gguf",
                    model_footprint_bytes=1200 * 1024 * 1024,
                    load_fn=lambda m: events.append(f"load:{m}"),
                )
                await mgr.ensure_model_active(
                    "SmolLM3-Q4_K_M.gguf",
                    model_footprint_bytes=1800 * 1024 * 1024,
                    load_fn=lambda m: events.append(f"load:{m}"),
                    unload_fn=lambda m: events.append(f"unload:{m}"),
                )

        asyncio.run(_run())
        self.assertEqual(
            events,
            [
                "load:Qwen3-1.7B-Q4_K_M.gguf",
                "unload:Qwen3-1.7B-Q4_K_M.gguf",
                "load:SmolLM3-Q4_K_M.gguf",
            ],
        )
        self.assertEqual(mgr.active_model, "SmolLM3-Q4_K_M.gguf")
        self.assertEqual(mgr.state, ModelLifecycleState.ACTIVE)

    def test_manager_port_conflict_duplicate_startup_timeout_and_crash(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp) / "llama-server.exe"
            exe.write_bytes(b"MZ")
            model = Path(tmp) / "Qwen3-1.7B-Q4_K_M.gguf"
            model.write_bytes(b"GGUF" + b"\x00" * 1024)
            cfg = LlamaServerConfig(executable=exe, model_path=model, host="127.0.0.1", port=11435)
            mgr = LlamaServerManager(runtime_dir=Path(tmp))
            self.assertEqual(mgr.status()["state"], LlamaRuntimeState.READY.value)

            # Port conflict
            with patch("openjarvis.engine.llama_runtime.is_port_available", return_value=False):
                with self.assertRaises(PortConflictError):
                    mgr.start(cfg, startup_timeout_s=0.5)
                self.assertEqual(mgr.status()["state"], LlamaRuntimeState.FAILED.value)

            # Startup timeout + cleanup
            class _FakeProc:
                def __init__(self, pid: int = 9999) -> None:
                    self.pid = pid
                    self.returncode = None
                    self.stdout = None
                    self.killed = False
                    self.terminated = False

                def poll(self):
                    return self.returncode

                def terminate(self):
                    self.terminated = True
                    self.returncode = 0

                def wait(self, timeout=None):
                    return 0

                def kill(self):
                    self.killed = True
                    self.returncode = -9

            with (
                patch("openjarvis.engine.llama_runtime.is_port_available", return_value=True),
                patch("openjarvis.engine.llama_runtime.psutil.virtual_memory") as vm_mock,
                patch("openjarvis.engine.llama_runtime.subprocess.Popen", return_value=_FakeProc()),
            ):
                vm_mock.return_value.available = 8 * 1024**3
                vm_mock.return_value.total = 16 * 1024**3
                with self.assertRaises(RuntimeStartupError):
                    mgr.start(cfg, startup_timeout_s=0.3, poll_interval_s=0.05)
                self.assertEqual(mgr.status()["state"], LlamaRuntimeState.FAILED.value)

            # Duplicate launch prevention + crash detection + graceful stop
            fake_proc = _FakeProc(pid=4321)
            with (
                patch("openjarvis.engine.llama_runtime.is_port_available", return_value=True),
                patch("openjarvis.engine.llama_runtime.psutil.virtual_memory") as vm_mock,
                patch("openjarvis.engine.llama_runtime.subprocess.Popen", return_value=fake_proc),
                patch("openjarvis.engine.llama_runtime.httpx.Client") as client_cls,
            ):
                vm_mock.return_value.available = 8 * 1024**3
                vm_mock.return_value.total = 16 * 1024**3
                client_cls.return_value.__enter__.return_value.get.return_value.status_code = 200
                pid = mgr.start(cfg, startup_timeout_s=1.0)
                self.assertEqual(pid, 4321)
                with self.assertRaises(RuntimeAlreadyRunningError):
                    mgr.start(cfg, startup_timeout_s=0.5)
                # Simulate unexpected crash
                fake_proc.returncode = 1
                self.assertFalse(mgr.health_check())
                self.assertEqual(mgr.status()["state"], LlamaRuntimeState.FAILED.value)

    def test_runtime_status_endpoint_not_installed(self) -> None:
        lr._llama_manager = None
        app = FastAPI()
        app.include_router(lr.lucus_router)
        client = TestClient(app)
        with patch("openjarvis.engine.llama_runtime.LlamaServerManager.is_installed", return_value=False):
            resp = client.get("/v1/lucus/runtime/status")
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertEqual(data["runtimeName"], "llama.cpp")
        self.assertFalse(data["installed"])
        self.assertEqual(data["state"], "not_installed")
