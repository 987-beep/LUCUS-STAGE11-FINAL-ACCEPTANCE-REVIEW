"""Milestone 3: Zero-dependency Windows PC control adapters (ctypes Win32).

Every action executes ONLY through ``ActionExecutor``, which enforces
``PCControlManager.validate_action()`` (EmergencyStop + Allowlist + ApprovalGate)
before invoking any OS API.

No arbitrary shell execution is exposed here.
"""

from __future__ import annotations

import ctypes
import sys
from typing import Tuple

from openjarvis.automation.pc_control import (
    TIER_LOW,
    TIER_MEDIUM,
    TIER_TRIVIAL,
    AutomationAction,
    PCControlManager,
)

# Win32 mouse_event flags
_MOUSEEVENTF_LEFTDOWN = 0x0002
_MOUSEEVENTF_LEFTUP = 0x0004
_MOUSEEVENTF_RIGHTDOWN = 0x0008
_MOUSEEVENTF_RIGHTUP = 0x0010
_MOUSEEVENTF_WHEEL = 0x0800

_MAX_TYPE_CHARS = 200
_MAX_COORD = 16384


def _is_windows() -> bool:
    return sys.platform == "win32"


def _validate_coords(x: int, y: int) -> None:
    if not (0 <= x <= _MAX_COORD and 0 <= y <= _MAX_COORD):
        raise ValueError(f"Coordinates out of bounds: ({x}, {y})")


class VirtualMouse:
    """Win32 mouse wrapper using ctypes.windll.user32."""

    def get_position(self) -> Tuple[int, int]:
        if not _is_windows():
            raise RuntimeError("VirtualMouse is supported on Windows only.")

        class _POINT(ctypes.Structure):
            _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]

        pt = _POINT()
        ctypes.windll.user32.GetCursorPos(ctypes.byref(pt))
        return int(pt.x), int(pt.y)

    def move(self, x: int, y: int) -> None:
        _validate_coords(x, y)
        if not _is_windows():
            raise RuntimeError("VirtualMouse is supported on Windows only.")
        ctypes.windll.user32.SetCursorPos(int(x), int(y))

    def click(self, x: int, y: int, *, button: str = "left", double: bool = False) -> None:
        self.move(x, y)
        down, up = (
            (_MOUSEEVENTF_RIGHTDOWN, _MOUSEEVENTF_RIGHTUP)
            if button == "right"
            else (_MOUSEEVENTF_LEFTDOWN, _MOUSEEVENTF_LEFTUP)
        )
        clicks = 2 if double else 1
        for _ in range(clicks):
            ctypes.windll.user32.mouse_event(down, 0, 0, 0, 0)
            ctypes.windll.user32.mouse_event(up, 0, 0, 0, 0)

    def scroll(self, delta: int) -> None:
        if not _is_windows():
            raise RuntimeError("VirtualMouse is supported on Windows only.")
        clamped = max(-1200, min(1200, int(delta)))
        ctypes.windll.user32.mouse_event(_MOUSEEVENTF_WHEEL, 0, 0, clamped, 0)


class VirtualKeyboard:
    """Bounded Win32 keyboard wrapper using ctypes.windll.user32."""

    def press_vk(self, vk_code: int) -> None:
        if not (0 < vk_code < 256):
            raise ValueError(f"Invalid virtual key code: {vk_code}")
        if not _is_windows():
            raise RuntimeError("VirtualKeyboard is supported on Windows only.")
        ctypes.windll.user32.keybd_event(vk_code, 0, 0, 0)
        ctypes.windll.user32.keybd_event(vk_code, 0, 2, 0)  # KEYEVENTF_KEYUP

    def validate_text(self, text: str) -> str:
        if not isinstance(text, str) or len(text) > _MAX_TYPE_CHARS:
            raise ValueError(f"Text must be a string up to {_MAX_TYPE_CHARS} characters.")
        return text


class ActionExecutor:
    """Runs mouse/keyboard/window actions strictly behind PCControlManager."""

    def __init__(
        self,
        control: PCControlManager,
        *,
        mouse: VirtualMouse | None = None,
        keyboard: VirtualKeyboard | None = None,
    ) -> None:
        self.control = control
        self.mouse = mouse or VirtualMouse()
        self.keyboard = keyboard or VirtualKeyboard()

    def get_pointer(self) -> Tuple[int, int]:
        self.control.validate_action(
            AutomationAction("read_pointer", "screen", tier=TIER_TRIVIAL)
        )
        return self.mouse.get_position()

    def move_mouse(self, x: int, y: int, *, explicitly_approved: bool = False) -> None:
        _validate_coords(x, y)
        self.control.validate_action(
            AutomationAction("mouse_move", f"{x},{y}", tier=TIER_LOW),
            explicitly_approved=explicitly_approved,
        )
        self.mouse.move(x, y)

    def click_mouse(
        self,
        x: int,
        y: int,
        *,
        button: str = "left",
        double: bool = False,
        explicitly_approved: bool = False,
    ) -> None:
        _validate_coords(x, y)
        if button not in ("left", "right"):
            raise ValueError(f"Unsupported mouse button: {button}")
        self.control.validate_action(
            AutomationAction("mouse_click", f"{button}:{x},{y}", tier=TIER_MEDIUM),
            explicitly_approved=explicitly_approved,
        )
        self.mouse.click(x, y, button=button, double=double)

    def press_key(self, vk_code: int, *, explicitly_approved: bool = False) -> None:
        self.control.validate_action(
            AutomationAction("key_press", str(vk_code), tier=TIER_MEDIUM),
            explicitly_approved=explicitly_approved,
        )
        self.keyboard.press_vk(vk_code)
