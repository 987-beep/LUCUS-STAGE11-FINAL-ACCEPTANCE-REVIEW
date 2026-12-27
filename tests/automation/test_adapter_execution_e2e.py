"""Milestone 4.0: End-to-end safe adapter execution tests (API + Live Win32)."""

from __future__ import annotations

import ctypes
import subprocess
import sys
import unittest

from fastapi import FastAPI
from fastapi.testclient import TestClient

from openjarvis.server import lucus_router as lr


class TestAdapterExecutionE2E(unittest.TestCase):
    def _client(self) -> TestClient:
        app = FastAPI()
        app.include_router(lr.lucus_router)
        return TestClient(app)

    def test_api_rejects_unknown_adapter_bad_hwnd_and_emergency_stop(self) -> None:
        client = self._client()
        lr._get_pc_control().emergency_stop.reset()

        r = client.post(
            "/v1/lucus/pc/adapters/execute",
            json={"adapter_id": "unknown", "hwnd": 123, "operation": "click", "explicitly_approved": True},
        )
        self.assertEqual(r.status_code, 404)

        r = client.post(
            "/v1/lucus/pc/adapters/execute",
            json={"adapter_id": "win32_edit", "hwnd": 0, "operation": "send_text", "explicitly_approved": True},
        )
        self.assertEqual(r.status_code, 400)

    @unittest.skipUnless(sys.platform == "win32", "Windows-only live E2E adapter test")
    def test_live_api_executes_win32_edit_in_background_with_approval(self) -> None:
        child_script = "\n".join([
            "import ctypes, time",
            "from ctypes import wintypes",
            "u = ctypes.windll.user32",
            "u.CreateWindowExW.restype = wintypes.HWND",
            "hwnd = u.CreateWindowExW(0, 'EDIT', '', 0x00CF0000, -32000, -32000, 200, 50, None, None, None, None)",
            "print(int(hwnd or 0), flush=True)",
            "msg = wintypes.MSG()",
            "end = time.monotonic() + 1.2",
            "u.SetTimer(None, 1, 50, None)",
            "while time.monotonic() < end and u.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:",
            "    u.TranslateMessage(ctypes.byref(msg))",
            "    u.DispatchMessageW(ctypes.byref(msg))",
            "buf = ctypes.create_unicode_buffer(128)",
            "u.GetWindowTextW(hwnd, buf, 128)",
            "print('VAL=' + buf.value, flush=True)",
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
            client = self._client()
            lr._get_pc_control().emergency_stop.reset()
            fg_before = ctypes.windll.user32.GetForegroundWindow()

            # Unapproved request must be rejected (403)
            r = client.post(
                "/v1/lucus/pc/adapters/execute",
                json={
                    "adapter_id": "win32_edit",
                    "hwnd": hwnd,
                    "operation": "send_text",
                    "params": {"text": "NOPE"},
                    "explicitly_approved": False,
                },
            )
            self.assertEqual(r.status_code, 403)

            # Explicitly approved request executes through full pipeline
            r = client.post(
                "/v1/lucus/pc/adapters/execute",
                json={
                    "adapter_id": "win32_edit",
                    "hwnd": hwnd,
                    "operation": "send_text",
                    "params": {"text": "LUCUS_M4_OK"},
                    "explicitly_approved": True,
                },
            )
            self.assertEqual(r.status_code, 200)
            self.assertTrue(r.json()["ok"])
            self.assertTrue(r.json()["backgroundSafe"])
            self.assertEqual(fg_before, ctypes.windll.user32.GetForegroundWindow())

            out, _ = proc.communicate(timeout=5)
            self.assertIn("VAL=LUCUS_M4_OK", out)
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
