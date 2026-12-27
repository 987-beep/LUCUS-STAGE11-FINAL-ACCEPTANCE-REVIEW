"""Adversarial tests for LUCUS Stage 3 local-only security architecture."""

from __future__ import annotations

import asyncio
import json
import unittest
from pathlib import Path
from unittest.mock import MagicMock

from openjarvis.core.ollama_host import DEFAULT_OLLAMA_HOST, normalize_ollama_host
from openjarvis.security.local_only import (
    LOCAL_ONLY_INFERENCE,
    LocalOnlyViolationError,
    assert_cloud_router_disabled,
    assert_engine_allowed,
    assert_loopback_inference_url,
    assert_permission,
    assert_speech_backend_allowed,
    is_numeric_loopback_url,
)
from openjarvis.server import cloud_router
from openjarvis.tools.http_request import HttpRequestTool
from openjarvis.tools.image_tool import ImageGenerateTool
from openjarvis.tools.llm_tool import LLMTool


class TestLocalOnlyGuard(unittest.TestCase):
    def test_invariant_is_true(self) -> None:
        self.assertTrue(LOCAL_ONLY_INFERENCE)

    def test_default_ollama_host_is_numeric_loopback(self) -> None:
        self.assertEqual(DEFAULT_OLLAMA_HOST, "http://127.0.0.1:11434")
        self.assertTrue(is_numeric_loopback_url(DEFAULT_OLLAMA_HOST))
        self.assertEqual(normalize_ollama_host("127.0.0.1:11434"), "http://127.0.0.1:11434")

    def test_numeric_loopback_only(self) -> None:
        self.assertTrue(is_numeric_loopback_url("http://127.0.0.1:11434"))
        self.assertTrue(is_numeric_loopback_url("http://[::1]:11434"))
        # Hostnames, unspecified, LAN, and remote URLs MUST be rejected.
        for bad in (
            "http://localhost:11434",
            "http://0.0.0.0:11434",
            "http://[::]:11434",
            "http://192.168.1.10:11434",
            "https://api.openai.com/v1",
            "http://evil.example.com",
            "not-a-url",
            "",
        ):
            self.assertFalse(is_numeric_loopback_url(bad), f"Expected rejected: {bad}")
            with self.assertRaises(LocalOnlyViolationError):
                assert_loopback_inference_url(bad)

    def test_cloud_engines_blocked(self) -> None:
        for key in ("cloud", "litellm", "openai", "anthropic", "google", "openrouter"):
            with self.assertRaises(LocalOnlyViolationError):
                assert_engine_allowed(key)

    def test_local_engine_allows_numeric_loopback_only(self) -> None:
        assert_engine_allowed("ollama", endpoint="http://127.0.0.1:11434")
        with self.assertRaises(LocalOnlyViolationError):
            assert_engine_allowed("ollama", endpoint="https://api.openai.com")

    def test_cloud_router_ignores_keys_and_blocks(self) -> None:
        self.assertEqual(cloud_router._load_keys(), {})
        with self.assertRaises(LocalOnlyViolationError):
            assert_cloud_router_disabled()

        async def _run() -> None:
            async for _ in cloud_router.stream_cloud("gpt-4o", []):
                pass

        with self.assertRaises(LocalOnlyViolationError):
            asyncio.run(_run())

    def test_speech_backend_allowlist(self) -> None:
        assert_speech_backend_allowed("faster-whisper")
        assert_speech_backend_allowed("kokoro")
        for bad in ("deepgram", "elevenlabs", "openai_whisper", "cartesia"):
            with self.assertRaises(LocalOnlyViolationError):
                assert_speech_backend_allowed(bad)

    def test_permissions_default_false(self) -> None:
        with self.assertRaises(LocalOnlyViolationError):
            assert_permission(None, "allow_arbitrary_http")

    def test_image_tool_blocked(self) -> None:
        res = ImageGenerateTool().execute(prompt="a cat")
        self.assertFalse(res.success)
        self.assertIn("blocked", res.content.lower())

    def test_http_request_tool_blocked_without_permission(self) -> None:
        res = HttpRequestTool().execute(url="https://api.openai.com/v1/models")
        self.assertFalse(res.success)
        self.assertIn("allow_arbitrary_http", res.content)

    def test_llm_tool_blocks_cloud_engine(self) -> None:
        fake_engine = MagicMock()
        fake_engine.engine_id = "cloud"
        fake_engine._host = "https://api.openai.com"
        res = LLMTool(engine=fake_engine, model="gpt-4o").execute(prompt="hi")
        self.assertFalse(res.success)
        self.assertIn("blocked", res.content.lower())
        fake_engine.generate.assert_not_called()

    def test_tauri_config_updater_disabled_and_csp_restricted(self) -> None:
        cfg_path = Path("frontend/src-tauri/tauri.conf.json")
        data = json.loads(cfg_path.read_text(encoding="utf-8"))
        self.assertFalse(data["plugins"]["updater"]["active"])
        self.assertEqual(data["plugins"]["updater"]["endpoints"], [])
        csp = data["app"]["security"]["csp"]
        self.assertNotIn("https: ", csp)
        self.assertIn("http://127.0.0.1:11434", csp)


if __name__ == "__main__":
    unittest.main()
