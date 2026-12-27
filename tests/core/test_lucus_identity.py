"""Milestone 5.4: Assistant identity & personality persistence, prompt, and API tests."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

from openjarvis.core.lucus_identity import (
    LucusIdentityConfig,
    LucusIdentityStore,
    build_identity_system_prompt,
)
from openjarvis.server import lucus_router as lr


class TestLucusIdentity(unittest.TestCase):
    def test_defaults_persistence_corrupt_recovery_and_secret_rejection(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "lucus_identity.json"
            store = LucusIdentityStore(path)

            # Default identity
            cfg = store.load()
            self.assertEqual(cfg.assistant_name, "LUCUS")
            self.assertEqual(cfg.tone, "friendly")
            self.assertEqual(cfg.emoji_level, "minimal")
            self.assertTrue(cfg.auto_match_language)

            # Valid update + restart reload
            updated = cfg.model_copy(
                update={
                    "assistant_name": "ARIA",
                    "display_name": "ARIA Assistant",
                    "tone": "calm",
                    "response_length": "concise",
                    "default_language": "hinglish",
                    "emoji_level": "disabled",
                }
            )
            store.save(updated)
            reloaded = LucusIdentityStore(path).load()
            self.assertEqual(reloaded.assistant_name, "ARIA")
            self.assertEqual(reloaded.default_language, "hinglish")
            self.assertEqual(reloaded.response_length, "concise")
            self.assertEqual(reloaded.emoji_level, "disabled")

            # Prompt reflects preferences and keeps security hierarchy
            prompt = build_identity_system_prompt(reloaded)
            self.assertIn("lower priority than system instructions, security policies", prompt)
            self.assertIn("ARIA", prompt)
            self.assertIn("hinglish", prompt)
            self.assertIn("concise", prompt)
            self.assertIn("Do not use emojis.", prompt)

            # Corrupt JSON recovers safely to defaults
            path.write_text("{corrupt-json", encoding="utf-8")
            self.assertEqual(LucusIdentityStore(path).load().assistant_name, "LUCUS")

            # Secret strings rejected
            with self.assertRaises(ValueError):
                LucusIdentityConfig(description="key sk-1234567890abcdef123456")

    def test_identity_api_get_put_invalid_and_reset(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            lr._identity_store = LucusIdentityStore(Path(tmp) / "lucus_identity.json")
            app = FastAPI()
            app.include_router(lr.lucus_router)
            client = TestClient(app)

            r0 = client.get("/v1/lucus/identity")
            self.assertEqual(r0.status_code, 200)
            self.assertEqual(r0.json()["assistantName"], "LUCUS")

            r_put = client.put(
                "/v1/lucus/identity",
                json={
                    "assistantName": "Nova",
                    "tone": "professional",
                    "defaultLanguage": "hindi",
                    "responseLength": "detailed",
                },
            )
            self.assertEqual(r_put.status_code, 200)
            self.assertEqual(r_put.json()["assistantName"], "Nova")
            self.assertEqual(r_put.json()["defaultLanguage"], "hindi")

            # Invalid enum rejected without overwriting saved config
            r_bad = client.put("/v1/lucus/identity", json={"tone": "chaotic"})
            self.assertEqual(r_bad.status_code, 400)
            self.assertEqual(client.get("/v1/lucus/identity").json()["assistantName"], "Nova")

            # Reset restores defaults
            r_rst = client.post("/v1/lucus/identity/reset")
            self.assertEqual(r_rst.status_code, 200)
            self.assertEqual(r_rst.json()["assistantName"], "LUCUS")
            lr._identity_store = None
