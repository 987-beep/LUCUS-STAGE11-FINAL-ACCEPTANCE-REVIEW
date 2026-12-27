"""Tests for Stage 4.1 ModelLifecycleManager."""

from __future__ import annotations

import asyncio
import json
import unittest
from unittest.mock import MagicMock, patch

import httpx

from openjarvis.engine.lifecycle import (
    InsufficientMemoryError,
    ModelLifecycleError,
    ModelLifecycleManager,
    ModelLifecycleState,
)
from openjarvis.security.local_only import LocalOnlyViolationError


class TestModelLifecycleManager(unittest.TestCase):
    def test_rejects_non_loopback_host(self) -> None:
        with self.assertRaises(LocalOnlyViolationError):
            ModelLifecycleManager("https://api.openai.com")

    def test_insufficient_ram_fails_closed(self) -> None:
        mgr = ModelLifecycleManager("http://127.0.0.1:11434")
        fake_vm = MagicMock(available=512 * 1024 * 1024, total=16 * 1024**3)
        with patch("openjarvis.engine.lifecycle.psutil.virtual_memory", return_value=fake_vm):
            with self.assertRaises(InsufficientMemoryError):
                asyncio.run(
                    mgr.ensure_model_active(
                        "qwen2.5:1.5b",
                        model_footprint_bytes=2 * 1024**3,
                    )
                )
        self.assertEqual(mgr.state, ModelLifecycleState.FAILED)
        self.assertIsNone(mgr.active_model)

    def test_single_active_model_unload_verified_before_switch(self) -> None:
        calls: list[str] = []
        loaded = True

        def handler(request: httpx.Request) -> httpx.Response:
            nonlocal loaded
            calls.append(request.url.path)
            if request.url.path == "/api/generate":
                loaded = False
                return httpx.Response(200, json={"done": True})
            if request.url.path == "/api/ps":
                return httpx.Response(
                    200,
                    content=json.dumps({"models": [{"name": "m1"}] if loaded else []}).encode(),
                )
            return httpx.Response(404)

        transport = httpx.MockTransport(handler)
        mgr = ModelLifecycleManager(
            "http://127.0.0.1:11434",
            unload_timeout_s=1.0,
            poll_interval_s=0.01,
            transport=transport,
        )
        fake_vm = MagicMock(available=12 * 1024**3, total=16 * 1024**3)
        with patch("openjarvis.engine.lifecycle.psutil.virtual_memory", return_value=fake_vm):
            asyncio.run(mgr.ensure_model_active("m1", model_footprint_bytes=1 * 1024**3))
            self.assertEqual(mgr.active_model, "m1")
            asyncio.run(mgr.ensure_model_active("m2", model_footprint_bytes=1 * 1024**3))
            self.assertEqual(mgr.active_model, "m2")
        self.assertIn("/api/generate", calls)
        self.assertIn("/api/ps", calls)

    def test_unload_timeout_fails_closed(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            if request.url.path == "/api/generate":
                return httpx.Response(200, json={"done": True})
            return httpx.Response(200, json={"models": [{"name": "m1"}]})

        mgr = ModelLifecycleManager(
            "http://127.0.0.1:11434",
            unload_timeout_s=0.05,
            poll_interval_s=0.01,
            transport=httpx.MockTransport(handler),
        )
        mgr.active_model = "m1"
        mgr.state = ModelLifecycleState.ACTIVE
        with self.assertRaises(ModelLifecycleError):
            asyncio.run(mgr.unload_active_model())
        self.assertEqual(mgr.state, ModelLifecycleState.FAILED)


if __name__ == "__main__":
    unittest.main()
