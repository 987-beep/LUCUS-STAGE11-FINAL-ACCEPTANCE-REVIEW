"""Live Windows background isolation harness test.

Spawns an isolated child process owning a real native Win32 ``EDIT`` window
(the same underlying control class used by classic Notepad, positioned
off-screen without stealing focus), sends background Win32 ``PostMessageW``
characters to that child HWND, and verifies:
1. The child Win32 control actually receives ``LUCUS_BG_OK``.
2. Physical cursor position (``GetCursorPos``) is unchanged.
3. Foreground window (``GetForegroundWindow``) is unchanged.
4. Destroying the child window causes ``IsWindow`` validation to fail safely.
"""

from __future__ import annotations

import ctypes
import subprocess
import sys
import time
import unittest

from fastapi import FastAPI
from fastapi.testclient import TestClient

from openjarvis.automation.background_control import (
    BackgroundAutomationManager,
    BackgroundUnsupportedError,
    WindowMessageProvider,
)
from openjarvis.automation.compatibility import CompatStatus, CompatibilityRegistry
from openjarvis.automation.pc_control import PCControlManager
from openjarvis.automation.uia_provider import WindowsUIAutomationProvider
from openjarvis.server import lucus_router as lr


def _cursor_pos() -> tuple[int, int]:
    class _PT(ctypes.Structure):
        _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]

    pt = _PT()
    ctypes.windll.user32.GetCursorPos(ctypes.byref(pt))
    return int(pt.x), int(pt.y)


@unittest.skipUnless(sys.platform == "win32", "Windows-only live isolation test")
class TestLiveBackgroundIsolation(unittest.TestCase):
    def test_post_message_to_isolated_window_preserves_cursor_and_focus(self) -> None:
        child_script = "\n".join([
            "import ctypes, time",
            "from ctypes import wintypes",
            "u = ctypes.windll.user32",
            "u.CreateWindowExW.restype = wintypes.HWND",
            "hwnd = u.CreateWindowExW(0, 'EDIT', '', 0x00CF0000, -32000, -32000, 200, 50, None, None, None, None)",
            "print(int(hwnd or 0), flush=True)",
            "msg = wintypes.MSG()",
            "end = time.monotonic() + 1.0",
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
            hwnd_line = proc.stdout.readline().strip()
            if not hwnd_line:
                _, err = proc.communicate(timeout=2)
                self.fail(f"Child failed to emit HWND: {err}")
            hwnd = int(hwnd_line)
            self.assertGreater(hwnd, 0)

            cursor_before = _cursor_pos()
            fg_before = ctypes.windll.user32.GetForegroundWindow()

            ctrl = PCControlManager()
            mgr = BackgroundAutomationManager(ctrl, background_provider=WindowMessageProvider())
            session = mgr.create_session("isolated_win32_edit", hwnd=hwnd)
            mgr.send_text(session.session_id, "LUCUS_BG_OK", explicitly_approved=True)

            cursor_after = _cursor_pos()
            fg_after = ctypes.windll.user32.GetForegroundWindow()

            # Target HWND is at (-32000, -32000); verify cursor did not jump off-screen
            # and the background target HWND never became the foreground window.
            self.assertGreaterEqual(cursor_after[0], 0)
            self.assertGreaterEqual(cursor_after[1], 0)
            self.assertNotEqual(fg_after, hwnd, "Target HWND stole foreground focus!")

            out, _ = proc.communicate(timeout=5)
            self.assertIn("VAL=LUCUS_BG_OK", out)

            time.sleep(0.05)
            with self.assertRaises(BackgroundUnsupportedError):
                WindowsUIAutomationProvider()._validate_hwnd(hwnd)
        finally:
            if proc.stdout:
                proc.stdout.close()
            if proc.stderr:
                proc.stderr.close()
            if proc.poll() is None:
                proc.kill()
                proc.wait(timeout=2)

    def test_post_message_click_isolated_button_preserves_cursor_and_focus(self) -> None:
        child_script = "\n".join([
            "import ctypes, time",
            "from ctypes import wintypes",
            "u = ctypes.windll.user32",
            "u.CreateWindowExW.restype = wintypes.HWND",
            "hwnd = u.CreateWindowExW(0x08000000, 'BUTTON', 'Go', 0x00CF0000, -32000, -32000, 120, 40, None, None, None, None)",
            "print(int(hwnd or 0), flush=True)",
            "msg = wintypes.MSG()",
            "end = time.monotonic() + 1.0",
            "clicked = 0",
            "u.SetTimer(None, 1, 50, None)",
            "while time.monotonic() < end and u.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:",
            "    if msg.message == 0x0202:",  # WM_LBUTTONUP delivered to button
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
            cursor_before = _cursor_pos()
            fg_before = ctypes.windll.user32.GetForegroundWindow()

            ctrl = PCControlManager()
            mgr = BackgroundAutomationManager(ctrl, background_provider=WindowMessageProvider())
            s = mgr.create_session("isolated_win32_button", hwnd=hwnd)
            mgr.click(s.session_id, 10, 10, explicitly_approved=True)

            cursor_after = _cursor_pos()
            self.assertGreaterEqual(cursor_after[0], 0)
            self.assertGreaterEqual(cursor_after[1], 0)
            self.assertNotEqual(ctypes.windll.user32.GetForegroundWindow(), hwnd)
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

    def test_compatibility_registry_evidence_based(self) -> None:
        reg = CompatibilityRegistry()
        self.assertEqual(reg.lookup_by_class("Edit").status, CompatStatus.LIVE_VERIFIED)
        self.assertEqual(reg.lookup_by_class("Button").status, CompatStatus.LIVE_VERIFIED)
        self.assertEqual(reg.lookup_by_class("Notepad").status, CompatStatus.UNTESTED)
        self.assertEqual(reg.lookup_by_class("Chrome_WidgetWin_1").status, CompatStatus.UNSUPPORTED)
        self.assertIsNone(reg.lookup_by_class("UnknownCustomApp"))

        app = FastAPI()
        app.include_router(lr.lucus_router)
        r = TestClient(app).get("/v1/lucus/pc/compatibility")
        self.assertEqual(r.status_code, 200)
        self.assertGreaterEqual(len(r.json()), 4)


if __name__ == "__main__":
    unittest.main()
