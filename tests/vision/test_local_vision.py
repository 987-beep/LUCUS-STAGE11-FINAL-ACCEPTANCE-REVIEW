"""Milestone 6.1B tests for LocalVisionProvider, image validation, and Vision API."""

from __future__ import annotations

import io
import unittest
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient
from PIL import Image

from openjarvis.server import lucus_router as lr
from openjarvis.vision.local_vlm import (
    LocalVisionProvider,
    VisionConfig,
    VisionError,
    list_monitors,
    validate_and_resize_image,
)


def _make_png(w: int = 32, h: int = 32) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (w, h), color=(100, 150, 200)).save(buf, format="PNG")
    return buf.getvalue()


class TestLocalVision(unittest.TestCase):
    def test_status_and_local_command_flags(self) -> None:
        prov = LocalVisionProvider()
        st = prov.status()
        self.assertTrue(st["localOnly"])
        self.assertFalse(st["cloudFallbackAllowed"])
        self.assertIn("minicpm_v_1b", st["availablePairs"])
        self.assertIn("qwen25_vl_3b", st["availablePairs"])
        if st["ready"]:
            cmd = prov.build_command(Path("dummy.png"), "Describe screen")
            self.assertIn("-m", cmd)
            self.assertIn("--mmproj", cmd)
            self.assertIn("--image", cmd)
            self.assertIn("--no-mmproj-offload", cmd)
            self.assertNotIn("-hf", cmd)
            self.assertNotIn("--mmproj-url", cmd)

    def test_image_validation_and_rejection(self) -> None:
        ok_png = validate_and_resize_image(_make_png(1000, 500), max_dim=256)
        with Image.open(io.BytesIO(ok_png)) as im:
            self.assertLessEqual(max(im.size), 256)

        with self.assertRaises(VisionError):
            validate_and_resize_image(b"")
        with self.assertRaises(VisionError):
            validate_and_resize_image(b"MZ\x90\x00not_an_image")
        with self.assertRaises(VisionError):
            validate_and_resize_image(b"\x89PNG\r\n\x1a\ncorrupt")

    def test_missing_pair_rejected(self) -> None:
        prov = LocalVisionProvider(VisionConfig(pair_id="does_not_exist"))
        with self.assertRaises(VisionError):
            prov.status()

    def test_monitors_and_vision_api_endpoints(self) -> None:
        mons = list_monitors()
        self.assertIn("available", mons)
        self.assertIn("monitors", mons)

        app = FastAPI()
        app.include_router(lr.lucus_router)
        client = TestClient(app)

        self.assertEqual(client.get("/v1/lucus/vision/status").status_code, 200)
        self.assertEqual(client.get("/v1/lucus/vision/monitors").status_code, 200)
        self.assertEqual(client.post("/v1/lucus/vision/cancel").status_code, 200)

        # Bad image rejected (400)
        r_bad = client.post(
            "/v1/lucus/vision/analyze-upload",
            files={"file": ("bad.png", b"MZ\x90\x00fake", "image/png")},
        )
        self.assertEqual(r_bad.status_code, 400)

        # EmergencyStop blocks vision analysis (403)
        pc = lr._get_pc_control()
        pc.emergency_stop.trigger()
        try:
            r_es = client.post(
                "/v1/lucus/vision/analyze-upload",
                files={"file": ("ok.png", _make_png(), "image/png")},
            )
            self.assertEqual(r_es.status_code, 403)
        finally:
            pc.emergency_stop.reset()


if __name__ == "__main__":
    unittest.main()
