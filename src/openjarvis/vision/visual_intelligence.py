"""Milestone 6.2: Structured UI Understanding, Error Intelligence, and Read-Only Action Planning."""

from __future__ import annotations

import re
from typing import Any, Dict, List

from openjarvis.vision.ocr_engine import extract_text_from_image_bytes


def understand_ui_from_image(raw_bytes: bytes, *, language: str = "en-US") -> Dict[str, Any]:
    """Extract normalized UI text regions and read-only action-plan candidates."""
    ocr = extract_text_from_image_bytes(raw_bytes, language=language)
    w = max(1, int(ocr.get("imageWidth") or 1))
    h = max(1, int(ocr.get("imageHeight") or 1))
    elements: List[Dict[str, Any]] = []
    for line in ocr.get("lines", []):
        words = line.get("words") or []
        if not words:
            continue
        x0 = min(float(wd["x"]) for wd in words)
        y0 = min(float(wd["y"]) for wd in words)
        x1 = max(float(wd["x"]) + float(wd["width"]) for wd in words)
        y1 = max(float(wd["y"]) + float(wd["height"]) for wd in words)
        elements.append(
            {
                "text": str(line.get("text", "")),
                "source": "windows_media_ocr",
                "normalizedBox": {
                    "x": round(x0 / w, 4),
                    "y": round(y0 / h, 4),
                    "width": round((x1 - x0) / w, 4),
                    "height": round((y1 - y0) / h, 4),
                },
            }
        )
    return {
        "ok": True,
        "readOnly": True,
        "untrustedContent": True,
        "imageWidth": w,
        "imageHeight": h,
        "text": ocr.get("text", ""),
        "elements": elements[:100],
        "actionPlanNote": "Read-only observation; execution requires ApprovalGate, PCControlManager, and EmergencyStop.",
    }


def explain_error_from_image(raw_bytes: bytes, *, language: str = "en-US") -> Dict[str, Any]:
    """Extract visible error text/codes and separate confirmed facts from diagnostic steps."""
    ocr = extract_text_from_image_bytes(raw_bytes, language=language)
    text = str(ocr.get("text", "")).strip()
    codes = sorted(set(re.findall(r"\b(?:0x[0-9A-Fa-f]{4,8}|[45]\d{2}|ERR_[A-Z0-9_]+)\b", text)))
    keywords = [k for k in ("error", "failed", "exception", "denied", "not found", "timeout") if k in text.lower()]
    return {
        "ok": True,
        "untrustedContent": True,
        "confirmedFacts": {
            "extractedText": text[:2000],
            "detectedCodes": codes[:20],
            "matchedKeywords": keywords,
        },
        "safeDiagnosticSteps": [
            "Verify the exact error code or message shown in the extracted text.",
            "Check recent application logs without running destructive or admin commands.",
            "Confirm required local services or files exist before retrying.",
        ],
    }
