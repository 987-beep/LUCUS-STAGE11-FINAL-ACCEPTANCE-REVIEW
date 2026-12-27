"""Milestone 3.8: Evidence-based Background Application Compatibility Registry.

Classifications:
- LIVE_VERIFIED: proven by live isolated Windows test against this window class.
- MOCK_VERIFIED: verified only under mocked providers.
- UNTESTED: not yet tested live on this host.
- UNSUPPORTED: known incompatible with the given background provider.

Never generalizes a Win32 control result to unrelated applications by name alone.
"""

from __future__ import annotations

import enum
from dataclasses import dataclass, field
from typing import Dict, List, Optional


class CompatStatus(str, enum.Enum):
    LIVE_VERIFIED = "LIVE_VERIFIED"
    MOCK_VERIFIED = "MOCK_VERIFIED"
    UNTESTED = "UNTESTED"
    UNSUPPORTED = "UNSUPPORTED"


@dataclass(slots=True)
class AppCompatibilityEntry:
    app_name: str
    window_class: str
    provider_id: str
    supported_operations: List[str] = field(default_factory=list)
    background_safe: bool = True
    affects_focus: bool = False
    status: CompatStatus = CompatStatus.UNTESTED
    evidence: str = ""


class CompatibilityRegistry:
    """Stores evidence-backed background compatibility records keyed by window class."""

    def __init__(self) -> None:
        self._entries: Dict[str, AppCompatibilityEntry] = {}
        self._seed_defaults()

    def _seed_defaults(self) -> None:
        defaults = [
            AppCompatibilityEntry(
                app_name="Native Win32 EDIT",
                window_class="Edit",
                provider_id="win32_post_message",
                supported_operations=["send_text"],
                background_safe=True,
                affects_focus=False,
                status=CompatStatus.LIVE_VERIFIED,
                evidence="Verified via isolated Win32 EDIT subprocess (GetCursorPos & GetForegroundWindow unchanged).",
            ),
            AppCompatibilityEntry(
                app_name="Native Win32 BUTTON",
                window_class="Button",
                provider_id="win32_post_message",
                supported_operations=["click"],
                background_safe=True,
                affects_focus=False,
                status=CompatStatus.LIVE_VERIFIED,
                evidence="Verified via isolated Win32 BUTTON subprocess (GetCursorPos & GetForegroundWindow unchanged).",
            ),
            AppCompatibilityEntry(
                app_name="Windows Notepad",
                window_class="Notepad",
                provider_id="win32_uia",
                supported_operations=[],
                background_safe=True,
                affects_focus=False,
                status=CompatStatus.UNTESTED,
                evidence="Requires optional UIA COM package (not installed) or child Edit HWND.",
            ),
            AppCompatibilityEntry(
                app_name="Chromium / Electron",
                window_class="Chrome_WidgetWin_1",
                provider_id="win32_post_message",
                supported_operations=[],
                background_safe=False,
                affects_focus=False,
                status=CompatStatus.UNSUPPORTED,
                evidence="Custom-rendered Chromium/Electron surfaces generally ignore background PostMessageW.",
            ),
        ]
        for entry in defaults:
            self._entries[entry.window_class.lower()] = entry

    def lookup_by_class(self, window_class: str) -> Optional[AppCompatibilityEntry]:
        return self._entries.get((window_class or "").strip().lower())

    def list_all(self) -> List[AppCompatibilityEntry]:
        return list(self._entries.values())
