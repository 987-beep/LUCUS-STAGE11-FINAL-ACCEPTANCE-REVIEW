"""Milestone 4.1: Session lifecycle, cross-session isolation & live BUTTON E2E tests."""

from __future__ import annotations

import ctypes
import subprocess
import sys
import unittest

from fastapi import FastAPI
from fastapi.testclient import TestClient

from openjarvis.automation.background_control import (
    BackgroundAutomationManager,
    SessionExpiredError,
    TargetOwnershipError,
)
from openjarvis.automation.pc_control import PCControlManager
from openjarvis.server import lucus_router as lr


class TestSessionLifecycle(unittest.TestCase):
    def test_cross_session_substitution_and_expiration(self) -> None:
        mgr = BackgroundAutomationManager(PCControlManager())
        s = mgr.create_session("edit", hwnd=1111, ttl_s=10.0)
        with self.assertRaises(TargetOwnershipError):
            s.validate_target(2222)

        s.expires_at -= 20.0
        with self.assertRaises(SessionExpiredError):
            s.validate_target(1111)
        self.assertEqual(mgr.cleanup_expired(), 1)

    @unittest.skipUnless(sys.platform == "win32", "Windows-only live BUTTON E2E test")
    def test_live_session_button_click_cancel_and_process_termination(self) -> None:
        child_script = "\n".join([
            "import ctypes, time",
            "from ctypes import wintypes",
            "u = ctypes.windll.user32",
            "u.CreateWindowExW.restype = wintypes.HWND",
            "hwnd = u.CreateWindowExW(0, 'BUTTON', 'Go', 0x00CF0000, -32000, -32000, 120, 40, None, None, None, None)",
            "print(int(hwnd or 0), flush=True)",
            "msg = wintypes.MSG()",
            "end = time.monotonic() + 1.2",
            "clicked = 0",
            "u.SetTimer(None, 1, 50, None)",
            "while time.monotonic() < end and u.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:",
            "    if msg.message == 0x0202:",
            "        clicked += 1",
            "    u.TranslateMessage(ctypes.byref(msg))",
            "    u.DispatchMessageW(ctypes.byref(msg))",
            "print(f'CLICKED={clicked}', flush=True)",
            "u.DestroyWindow(hwnd)",
        ])
        proc = subprocess.Popen(
            [sys.executable, "-c", child_script],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        try:
            assert proc.stdout is not None
            hwnd = int(proc.stdout.readline().strip())
            app = FastAPI()
            app.include_router(lr.lucus_router)
            client = TestClient(app)
            lr._get_pc_control().emergency_stop.reset()

            # Create session bound to HWND + PID
            s = client.post(
                "/v1/lucus/pc/sessions",
                json={"target_app": "isolated_button", "hwnd": hwnd},
            )
            self.assertEqual(s.status_code, 200)
            sid = s.json()["sessionId"]
            self.assertEqual(s.json()["ownerPid"], proc.pid)

            # Cross-session substitution rejected (403)
            bad = client.post(
                "/v1/lucus/pc/adapters/execute",
                json={
                    "adapter_id": "win32_button",
                    "hwnd": hwnd + 1,
                    "operation": "click",
                    "explicitly_approved": True,
                    "session_id": sid,
                },
            )
            self.assertEqual(bad.status_code, 403)

            # Valid session + approval executes click
            ok = client.post(
                "/v1/lucus/pc/adapters/execute",
                json={
                    "adapter_id": "win32_button",
                    "hwnd": hwnd,
                    "operation": "click",
                    "explicitly_approved": True,
                    "session_id": sid,
                },
            )
            self.assertEqual(ok.status_code, 200)
            self.assertTrue(ok.json()["ok"])

            # Cancel session -> subsequent execution rejected (400)
            c = client.post(f"/v1/lucus/pc/sessions/{sid}/cancel")
            self.assertEqual(c.status_code, 200)
            after_cancel = client.post(
                "/v1/lucus/pc/adapters/execute",
                json={
                    "adapter_id": "win32_button",
                    "hwnd": hwnd,
                    "operation": "click",
                    "explicitly_approved": True,
                    "session_id": sid,
                },
            )
            self.assertEqual(after_cancel.status_code, 400)

            out, _ = proc.communicate(timeout=5)
            self.assertIn("CLICKED=1", out)
        finally:
            if proc.stdout:
                proc.stdout.close()
            if proc.stderr:
                proc.stderr.close()
            if proc.poll() is None:
                proc.kill()
                proc.wait(timeout=2)


if __name__ == "__main__":
    unittest.main()
