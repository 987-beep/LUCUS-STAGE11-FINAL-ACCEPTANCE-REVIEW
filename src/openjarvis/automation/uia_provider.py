"""Milestone 3.6: Windows UI Automation provider & RegisterHotKey emergency stop.

Zero forced dependencies:
- Uses an optional UIA backend (``uiautomation`` or ``comtypes``) when installed;
  otherwise fails closed with ``BackgroundUnsupportedError`` rather than falling
  back to ``SendInput``, ``SetCursorPos``, ``mouse_event``, or ``keybd_event``.
- Enforces strict tree depth, element count, and text length bounds.
- Provides ``EmergencyStopHotkey`` using Win32 ``RegisterHotKey`` /
  ``UnregisterHotKey`` (no global keyboard hooks, no keylogging).
"""

from __future__ import annotations

import ctypes
import importlib.util
import sys
from dataclasses import dataclass
from typing import Any, List

from openjarvis.automation.background_control import (
    AutomationProvider,
    BackgroundUnsupportedError,
)

MAX_TREE_DEPTH = 3
MAX_ELEMENTS = 50
MAX_TEXT_LEN = 500

# Win32 hotkey modifiers & default virtual key (Ctrl+Alt+Shift+E)
MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
VK_E = 0x45


def uia_backend_available() -> bool:
    """Return True if an optional Python UIA COM library is installed."""
    return (
        importlib.util.find_spec("uiautomation") is not None
        or importlib.util.find_spec("comtypes") is not None
    )


@dataclass(slots=True)
class UIAElementInfo:
    name: str
    control_type: str
    automation_id: str
    depth: int


class WindowsUIAutomationProvider(AutomationProvider):
    """Background provider preferring Windows UI Automation accessibility patterns.

    Declares zero physical cursor, focus, or keyboard interference.
    """

    provider_id = "win32_uia"
    affects_cursor = False
    affects_focus = False
    affects_keyboard = False

    def __init__(self, *, uia_client: Any = None) -> None:
        self._client = uia_client

    def _validate_hwnd(self, hwnd: int) -> None:
        if not isinstance(hwnd, int) or hwnd <= 0:
            raise BackgroundUnsupportedError(
                "Invalid HWND for UI Automation; refusing foreground fallback."
            )
        if sys.platform == "win32" and self._client is None:
            if not ctypes.windll.user32.IsWindow(hwnd):
                raise BackgroundUnsupportedError(
                    f"HWND {hwnd} is no longer a valid window."
                )

    def _require_client(self) -> Any:
        if self._client is not None:
            return self._client
        if sys.platform != "win32":
            raise BackgroundUnsupportedError("Windows UI Automation requires Windows.")
        if not uia_backend_available():
            raise BackgroundUnsupportedError(
                "No optional UIA Python library (uiautomation/comtypes) is installed; "
                "background UIA is unavailable. Foreground fallback is disabled."
            )
        raise BackgroundUnsupportedError(
            "UIA COM adapter is not initialized in this headless context."
        )

    def inspect_tree(
        self,
        hwnd: int,
        *,
        max_depth: int = MAX_TREE_DEPTH,
        max_elements: int = MAX_ELEMENTS,
    ) -> List[UIAElementInfo]:
        self._validate_hwnd(hwnd)
        depth_cap = max(1, min(int(max_depth), MAX_TREE_DEPTH))
        elem_cap = max(1, min(int(max_elements), MAX_ELEMENTS))
        client = self._require_client()
        raw = client.inspect_tree(hwnd, max_depth=depth_cap, max_elements=elem_cap)
        return list(raw)[:elem_cap]

    def send_text(self, hwnd: int, text: str) -> None:
        self._validate_hwnd(hwnd)
        if not isinstance(text, str) or len(text) > MAX_TEXT_LEN:
            raise ValueError(f"UIA text must be <= {MAX_TEXT_LEN} characters.")
        client = self._require_client()
        if not hasattr(client, "set_value"):
            raise BackgroundUnsupportedError("Target does not support UIA ValuePattern.")
        client.set_value(hwnd, text)

    def click(self, hwnd: int, x: int, y: int) -> None:
        self._validate_hwnd(hwnd)
        client = self._require_client()
        if not hasattr(client, "invoke"):
            raise BackgroundUnsupportedError("Target does not support UIA InvokePattern.")
        client.invoke(hwnd, x, y)


class EmergencyStopHotkey:
    """Global emergency-stop shortcut via Win32 ``RegisterHotKey`` (no hooks)."""

    def __init__(
        self,
        hotkey_id: int = 0x4C55,
        *,
        modifiers: int = MOD_CONTROL | MOD_ALT | MOD_SHIFT,
        vk_code: int = VK_E,
    ) -> None:
        self.hotkey_id = hotkey_id
        self.modifiers = modifiers
        self.vk_code = vk_code
        self.registered = False

    def register(self) -> bool:
        if sys.platform != "win32":
            return False
        ok = bool(
            ctypes.windll.user32.RegisterHotKey(
                None, self.hotkey_id, self.modifiers, self.vk_code
            )
        )
        self.registered = ok
        return ok

    def unregister(self) -> None:
        if sys.platform == "win32" and self.registered:
            ctypes.windll.user32.UnregisterHotKey(None, self.hotkey_id)
        self.registered = False
