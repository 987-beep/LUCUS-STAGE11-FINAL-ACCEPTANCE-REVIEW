"""Milestone 6.0 tests for local-only VoicePipelineManager and voice endpoints."""

from __future__ import annotations

import unittest

from fastapi import FastAPI
from fastapi.testclient import TestClient

from openjarvis.server import lucus_router as lr
from openjarvis.speech.lucus_voice import (
    VoicePipelineManager,
    VoiceSecurityError,
    assert_local_speech_provider,
    list_audio_devices,
)


class TestLucusVoicePipeline(unittest.TestCase):
    def test_cloud_providers_strictly_blocked(self) -> None:
        for provider in ("edge_tts", "deepgram", "elevenlabs", "openai_tts", "cartesia_tts"):
            with self.assertRaises(VoiceSecurityError):
                assert_local_speech_provider(provider)
        # Local names pass the guard
        assert_local_speech_provider("faster_whisper")
        assert_local_speech_provider("kokoro")

    def test_status_defaults_config_and_interrupt(self) -> None:
        vm = VoicePipelineManager()
        st = vm.status()
        self.assertTrue(st["localOnly"])
        self.assertFalse(st["cloudFallbackAllowed"])
        self.assertFalse(st["wakeWordEnabled"])
        self.assertFalse(st["persistRawAudio"])
        self.assertEqual(st["mode"], "push_to_talk")

        vm.update_config(language="hinglish", speed=1.25, volume=0.8)
        self.assertEqual(vm.config.language, "hinglish")
        self.assertEqual(vm.config.speed, 1.25)
        self.assertEqual(vm.config.volume, 0.8)

        with self.assertRaises(ValueError):
            vm.update_config(speed=5.0)
        with self.assertRaises(ValueError):
            vm.update_config(language="klingon")

        res = vm.interrupt()
        self.assertTrue(res["interrupted"])
        self.assertTrue(vm.is_cancelled)
        vm.clear_cancel()
        self.assertFalse(vm.is_cancelled)

    def test_device_discovery_returns_structured_payload(self) -> None:
        devs = list_audio_devices()
        self.assertIn("available", devs)
        self.assertIn("inputs", devs)
        self.assertIn("outputs", devs)

    def test_voice_api_endpoints(self) -> None:
        app = FastAPI()
        app.include_router(lr.lucus_router)
        client = TestClient(app)

        self.assertEqual(client.get("/v1/lucus/voice/status").status_code, 200)
        self.assertEqual(client.get("/v1/lucus/voice/devices").status_code, 200)
        r_int = client.post("/v1/lucus/voice/interrupt")
        self.assertEqual(r_int.status_code, 200)
        self.assertTrue(r_int.json()["interrupted"])

        r_cfg = client.post(
            "/v1/lucus/voice/config",
            json={"language": "hi", "speed": 1.1, "volume": 0.9},
        )
        self.assertEqual(r_cfg.status_code, 200)
        self.assertEqual(r_cfg.json()["language"], "hi")

    def test_stage6_local_sapi_tts_voices_and_wav_synthesis(self) -> None:
        from openjarvis.speech.lucus_voice import list_local_tts_voices, synthesize_sapi_wav_bytes

        vinfo = list_local_tts_voices()
        if not vinfo.get("available"):
            self.skipTest("Windows SAPI TTS unavailable on this host")
        self.assertEqual(vinfo["engine"], "windows_sapi")
        self.assertGreaterEqual(len(vinfo["voices"]), 1)

        wav_bytes = synthesize_sapi_wav_bytes("LUCUS local voice test.")
        self.assertGreater(len(wav_bytes), 44)
        self.assertEqual(wav_bytes[:4], b"RIFF")
        self.assertEqual(wav_bytes[8:12], b"WAVE")


if __name__ == "__main__":
    unittest.main()
