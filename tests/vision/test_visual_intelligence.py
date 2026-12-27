"""Milestone 6.2 tests for Windows.Media.Ocr, UI understanding, and Error Intelligence."""

from __future__ import annotations

import io
import unittest

from fastapi import FastAPI
from fastapi.testclient import TestClient
from PIL import Image, ImageDraw, ImageFont

from openjarvis.server import lucus_router as lr
from openjarvis.vision.ocr_engine import OCRError, extract_text_from_image_bytes, list_ocr_languages


def _make_text_png(text: str = "LUCUS ERROR 404 NOT FOUND") -> bytes:
    img = Image.new("RGB", (640, 160), color=(255, 255, 255))
    draw = ImageDraw.Draw(img)
    try:
        font = ImageFont.truetype("arial.ttf", 36)
    except Exception:
        font = ImageFont.load_default()
    draw.text((24, 56), text, fill=(0, 0, 0), font=font)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


class TestVisualIntelligence(unittest.TestCase):
    def test_real_windows_ocr_ui_and_error_intelligence(self) -> None:
        langs = list_ocr_languages()
        if not langs.get("available"):
            self.skipTest("Windows.Media.Ocr unavailable on this host")

        png = _make_text_png("LUCUS ERROR 404 NOT FOUND")
        ocr = extract_text_from_image_bytes(png, language="en-US")
        self.assertTrue(ocr["ok"])
        self.assertTrue(ocr["untrustedContent"])
        self.assertIn("404", ocr["text"])

        # Unsupported Hindi pack rejected honestly
        with self.assertRaises(OCRError):
            extract_text_from_image_bytes(png, language="hi-IN")

        app = FastAPI()
        app.include_router(lr.lucus_router)
        client = TestClient(app)

        r_langs = client.get("/v1/lucus/vision/ocr/languages")
        self.assertEqual(r_langs.status_code, 200)
        self.assertFalse(r_langs.json()["hindiSupported"])

        r_ui = client.post(
            "/v1/lucus/vision/understand-ui",
            files={"file": ("ui.png", png, "image/png")},
        )
        self.assertEqual(r_ui.status_code, 200)
        self.assertTrue(r_ui.json()["readOnly"])
        self.assertGreaterEqual(len(r_ui.json()["elements"]), 1)

        r_err = client.post(
            "/v1/lucus/vision/explain-error",
            files={"file": ("err.png", png, "image/png")},
        )
        self.assertEqual(r_err.status_code, 200)
        self.assertIn("404", r_err.json()["confirmedFacts"]["detectedCodes"])


if __name__ == "__main__":
    unittest.main()
