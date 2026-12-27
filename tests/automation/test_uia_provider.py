"""Tests for Milestone 3.6 WindowsUIAutomationProvider & EmergencyStopHotkey."""

from __future__ import annotations

import unittest
from unittest.mock import MagicMock

from fastapi import FastAPI
from fastapi.testclient import TestClient

from openjarvis.automation.background_control import BackgroundUnsupportedError
from openjarvis.automation.uia_provider import (
    MAX_TEXT_LEN,
    EmergencyStopHotkey,
    UIAElementInfo,
    WindowsUIAutomationProvider,
)
from openjarvis.server import lucus_router as lr


class TestUIAProvider(unittest.TestCase):
    def test_declares_no_physical_interference_and_rejects_bad_hwnd(self) -> None:
        p = WindowsUIAutomationProvider()
        self.assertFalse(p.affects_cursor)
        self.assertFalse(p.affects_focus)
        self.assertFalse(p.affects_keyboard)
        with self.assertRaises(BackgroundUnsupportedError):
            p.send_text(0, "hello")

    def test_mocked_uia_patterns_and_bounds(self) -> None:
        fake = MagicMock()
        fake.inspect_tree.return_value = [
            UIAElementInfo("Edit", "Edit", "15", 1),
        ]
        p = WindowsUIAutomationProvider(uia_client=fake)
        elems = p.inspect_tree(12345, max_depth=99, max_elements=999)
        self.assertEqual(len(elems), 1)
        fake.inspect_tree.assert_called_once_with(12345, max_depth=3, max_elements=50)

        p.send_text(12345, "hello")
        fake.set_value.assert_called_once_with(12345, "hello")

        with self.assertRaises(ValueError):
            p.send_text(12345, "a" * (MAX_TEXT_LEN + 1))

        p.click(12345, 10, 20)
        fake.invoke.assert_called_once_with(12345, 10, 20)

    def test_unsupported_pattern_fails_safely(self) -> None:
        p = WindowsUIAutomationProvider(uia_client=object())
        with self.assertRaises(BackgroundUnsupportedError):
            p.send_text(12345, "hi")
        with self.assertRaises(BackgroundUnsupportedError):
            p.click(12345, 1, 2)

    def test_hotkey_lifecycle_safe_unregister(self) -> None:
        hk = EmergencyStopHotkey(hotkey_id=0x4C59)
        hk.unregister()  # idempotent when not registered
        self.assertFalse(hk.registered)

    def test_providers_endpoint(self) -> None:
        app = FastAPI()
        app.include_router(lr.lucus_router)
        client = TestClient(app)
        r = client.get("/v1/lucus/pc/providers")
        self.assertEqual(r.status_code, 200)
        data = r.json()
        self.assertEqual(data["defaultMode"], "background")
        self.assertFalse(data["autoFallbackToForeground"])
        ids = {p["id"] for p in data["providers"]}
        self.assertIn("win32_uia", ids)
        self.assertIn("win32_post_message", ids)
        self.assertIn("foreground_input", ids)


if __name__ == "__main__":
    unittest.main()
