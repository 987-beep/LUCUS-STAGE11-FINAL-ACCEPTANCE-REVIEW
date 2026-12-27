"""Tests for Milestone 3 Win32 automation safety adapters (mocked OS calls)."""

from __future__ import annotations

import unittest
from unittest.mock import MagicMock

from fastapi import FastAPI
from fastapi.testclient import TestClient

from openjarvis.automation.pc_control import (
    ApprovalRequiredError,
    AutomationAction,
    DisallowedApplicationError,
    EmergencyStopError,
    PCControlManager,
)
from openjarvis.automation.windows_input import ActionExecutor, VirtualKeyboard
from openjarvis.server import lucus_router as lr


class TestWindowsAutomationSafety(unittest.TestCase):
    def test_window_allowlist_blocks_path_tricks(self) -> None:
        mgr = PCControlManager()
        for bad in (
            "C:\\Windows\\notepad.exe",
            "..\\notepad.exe",
            "/usr/bin/notepad.exe",
            "cmd.exe",
        ):
            with self.assertRaises(DisallowedApplicationError):
                mgr.validate_action(AutomationAction("launch_app", bad))

    def test_action_executor_gates_mouse_and_keyboard(self) -> None:
        ctrl = PCControlManager()
        mock_mouse = MagicMock()
        mock_kb = MagicMock()
        exec_ = ActionExecutor(ctrl, mouse=mock_mouse, keyboard=mock_kb)

        with self.assertRaises(ApprovalRequiredError):
            exec_.click_mouse(10, 20)
        mock_mouse.click.assert_not_called()

        exec_.click_mouse(10, 20, explicitly_approved=True)
        mock_mouse.click.assert_called_once_with(10, 20, button="left", double=False)

        ctrl.emergency_stop.trigger()
        with self.assertRaises(EmergencyStopError):
            exec_.move_mouse(50, 50, explicitly_approved=True)

        with self.assertRaises(ValueError):
            exec_.move_mouse(-1, 10, explicitly_approved=True)

        with self.assertRaises(ValueError):
            VirtualKeyboard().validate_text("x" * 201)

    def test_pc_status_endpoint(self) -> None:
        app = FastAPI()
        app.include_router(lr.lucus_router)
        client = TestClient(app)
        r = client.get("/v1/lucus/pc/status")
        self.assertEqual(r.status_code, 200)
        self.assertIn("emergencyStop", r.json())
        self.assertIn("history", r.json())


if __name__ == "__main__":
    unittest.main()
