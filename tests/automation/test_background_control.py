"""Tests for Milestone 3.5 BackgroundAutomationManager (no SendInput / no silent fallback)."""

from __future__ import annotations

import unittest
from unittest.mock import MagicMock

from openjarvis.automation.background_control import (
    AutomationMode,
    BackgroundAutomationManager,
    BackgroundUnsupportedError,
    ForegroundPermissionError,
    SessionCancelledError,
    WindowMessageProvider,
)
from openjarvis.automation.pc_control import (
    ApprovalRequiredError,
    EmergencyStopError,
    PCControlManager,
)


class TestBackgroundAutomation(unittest.TestCase):
    def test_window_message_provider_declares_no_physical_interference(self) -> None:
        p = WindowMessageProvider()
        self.assertFalse(p.affects_cursor)
        self.assertFalse(p.affects_focus)
        self.assertFalse(p.affects_keyboard)
        with self.assertRaises(BackgroundUnsupportedError):
            p.send_text(0, "hello")

    def test_default_mode_is_background_and_never_falls_back(self) -> None:
        ctrl = PCControlManager()
        bg = MagicMock()
        bg.provider_id = "mock_bg"
        fg = MagicMock()
        fg.provider_id = "mock_fg"

        mgr = BackgroundAutomationManager(
            ctrl, background_provider=bg, foreground_provider=fg
        )
        session = mgr.create_session("notepad.exe", hwnd=12345)
        self.assertEqual(session.mode, AutomationMode.BACKGROUND)

        with self.assertRaises(ApprovalRequiredError):
            mgr.send_text(session.session_id, "hi")
        bg.send_text.assert_not_called()
        fg.send_text.assert_not_called()

        mgr.send_text(session.session_id, "hi", explicitly_approved=True)
        bg.send_text.assert_called_once_with(12345, "hi")
        fg.send_text.assert_not_called()

    def test_foreground_mode_requires_explicit_approval(self) -> None:
        ctrl = PCControlManager()
        fg = MagicMock()
        fg.provider_id = "mock_fg"
        mgr = BackgroundAutomationManager(ctrl, foreground_provider=fg)
        session = mgr.create_session(
            "notepad.exe", hwnd=12345, mode=AutomationMode.FOREGROUND
        )
        with self.assertRaises(ForegroundPermissionError):
            mgr.click(session.session_id, 10, 20, explicitly_approved=False)
        fg.click.assert_not_called()

    def test_cancel_and_emergency_stop_block_provider(self) -> None:
        ctrl = PCControlManager()
        bg = MagicMock()
        bg.provider_id = "mock_bg"
        mgr = BackgroundAutomationManager(ctrl, background_provider=bg)
        s = mgr.create_session("notepad.exe", hwnd=999)

        ctrl.emergency_stop.trigger()
        with self.assertRaises(EmergencyStopError):
            mgr.click(s.session_id, 5, 5, explicitly_approved=True)
        ctrl.emergency_stop.reset()

        mgr.cancel_session(s.session_id)
        with self.assertRaises(SessionCancelledError):
            mgr.send_text(s.session_id, "hi", explicitly_approved=True)
        bg.send_text.assert_not_called()


if __name__ == "__main__":
    unittest.main()
