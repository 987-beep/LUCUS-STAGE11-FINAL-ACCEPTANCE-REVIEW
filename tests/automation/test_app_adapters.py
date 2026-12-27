"""Tests for Milestone 3.9 ApplicationAdapter framework."""

from __future__ import annotations

import unittest
from unittest.mock import MagicMock

from fastapi import FastAPI
from fastapi.testclient import TestClient

from openjarvis.automation.app_adapters import (
    AdapterRegistry,
    UnsupportedAdapterOperationError,
    Win32ButtonAdapter,
    Win32EditAdapter,
)
from openjarvis.automation.background_control import BackgroundUnsupportedError
from openjarvis.automation.compatibility import CompatStatus
from openjarvis.automation.pc_control import (
    ApprovalRequiredError,
    EmergencyStopError,
    PCControlManager,
)
from openjarvis.server import lucus_router as lr


class TestApplicationAdapters(unittest.TestCase):
    def test_adapter_contracts_and_unsupported_operation(self) -> None:
        ctrl = PCControlManager()
        provider = MagicMock()
        edit = Win32EditAdapter(ctrl, provider=provider)
        btn = Win32ButtonAdapter(ctrl, provider=provider)

        self.assertEqual(edit.compat_status(), CompatStatus.LIVE_VERIFIED)
        self.assertEqual(btn.compat_status(), CompatStatus.LIVE_VERIFIED)
        self.assertTrue(edit.background_safe)
        self.assertTrue(btn.background_safe)

        with self.assertRaises(UnsupportedAdapterOperationError):
            edit.execute(12345, "click", explicitly_approved=True)
        with self.assertRaises(UnsupportedAdapterOperationError):
            btn.execute(12345, "send_text", explicitly_approved=True)

    def test_emergency_stop_approval_and_stale_hwnd(self) -> None:
        ctrl = PCControlManager()
        provider = MagicMock()
        edit = Win32EditAdapter(ctrl, provider=provider)

        with self.assertRaises(BackgroundUnsupportedError):
            edit.execute(0, "send_text", params={"text": "hi"}, explicitly_approved=True)

        # Invalid/non-existent HWND fails IsWindow() on Windows
        with self.assertRaises(BackgroundUnsupportedError):
            edit.execute(99999999, "send_text", params={"text": "hi"}, explicitly_approved=True)

        ctrl.emergency_stop.trigger()
        with self.assertRaises((EmergencyStopError, BackgroundUnsupportedError)):
            edit.execute(12345, "send_text", params={"text": "hi"}, explicitly_approved=True)
        ctrl.emergency_stop.reset()

        # ApprovalRequiredError when not explicitly approved (using mocked _validate_target)
        edit._validate_target = lambda hwnd, op: None  # type: ignore[method-assign]
        with self.assertRaises(ApprovalRequiredError):
            edit.execute(12345, "send_text", params={"text": "hi"}, explicitly_approved=False)
        provider.send_text.assert_not_called()

    def test_adapters_endpoint_and_registry(self) -> None:
        reg = AdapterRegistry(PCControlManager())
        self.assertEqual(len(reg.list_all()), 2)

        app = FastAPI()
        app.include_router(lr.lucus_router)
        r = TestClient(app).get("/v1/lucus/pc/adapters")
        self.assertEqual(r.status_code, 200)
        ids = {a["adapterId"] for a in r.json()}
        self.assertEqual(ids, {"win32_edit", "win32_button"})


if __name__ == "__main__":
    unittest.main()
