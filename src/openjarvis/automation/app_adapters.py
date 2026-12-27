"""Milestone 3.9: Application-Specific Background Automation Adapters.

Every adapter:
- Declares exact ``adapter_id``, ``version``, ``window_class``,
  ``supported_operations``, ``required_permissions``, and ``background_safe``.
- Validates target HWND existence & class ownership (never guesses by exe name).
- Enforces ``PCControlManager`` (``EmergencyStop`` + ``ApprovalGate``).
- Rejects unknown operations without silent fallback to foreground input.
"""

from __future__ import annotations

import ctypes
import sys
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple

from openjarvis.automation.background_control import (
    BackgroundUnsupportedError,
    WindowMessageProvider,
)
from openjarvis.automation.compatibility import CompatStatus, CompatibilityRegistry
from openjarvis.automation.pc_control import (
    TIER_MEDIUM,
    AutomationAction,
    PCControlManager,
)


class UnsupportedAdapterOperationError(ValueError):
    """Raised when an operation is not supported by the selected adapter."""


@dataclass(slots=True)
class AdapterResult:
    ok: bool
    adapter_id: str
    operation: str
    detail: str
    background_safe: bool


def _win32_window_class(hwnd: int) -> str:
    if sys.platform != "win32":
        return ""
    if not ctypes.windll.user32.IsWindow(hwnd):
        raise BackgroundUnsupportedError(f"Stale or invalid HWND: {hwnd}")
    buf = ctypes.create_unicode_buffer(128)
    ctypes.windll.user32.GetClassNameW(hwnd, buf, 128)
    return buf.value


class ApplicationAdapter(ABC):
    adapter_id: str
    version: str = "1.0.0"
    window_class: str
    supported_operations: Tuple[str, ...]
    required_permissions: Tuple[str, ...] = ("pc_control",)
    background_safe: bool = True

    def __init__(
        self,
        control: PCControlManager,
        compatibility: Optional[CompatibilityRegistry] = None,
    ) -> None:
        self.control = control
        self.compatibility = compatibility or CompatibilityRegistry()

    def compat_status(self) -> CompatStatus:
        entry = self.compatibility.lookup_by_class(self.window_class)
        return entry.status if entry else CompatStatus.UNTESTED

    def health_check(self) -> bool:
        return sys.platform == "win32"

    def _validate_target(self, hwnd: int, operation: str) -> None:
        if operation not in self.supported_operations:
            raise UnsupportedAdapterOperationError(
                f"Adapter '{self.adapter_id}' does not support operation '{operation}'."
            )
        if hwnd <= 0:
            raise BackgroundUnsupportedError(f"Invalid HWND: {hwnd}")
        if sys.platform == "win32":
            actual_cls = _win32_window_class(hwnd)
            if actual_cls.lower() != self.window_class.lower():
                raise BackgroundUnsupportedError(
                    f"HWND {hwnd} class '{actual_cls}' does not match expected '{self.window_class}'."
                )

    @abstractmethod
    def execute(
        self,
        hwnd: int,
        operation: str,
        *,
        params: Optional[Dict[str, Any]] = None,
        explicitly_approved: bool = False,
    ) -> AdapterResult:
        """Execute a supported background operation."""


class Win32EditAdapter(ApplicationAdapter):
    adapter_id = "win32_edit"
    window_class = "Edit"
    supported_operations = ("send_text",)

    def __init__(
        self,
        control: PCControlManager,
        *,
        provider: Optional[WindowMessageProvider] = None,
        compatibility: Optional[CompatibilityRegistry] = None,
    ) -> None:
        super().__init__(control, compatibility)
        self._provider = provider or WindowMessageProvider()

    def execute(
        self,
        hwnd: int,
        operation: str,
        *,
        params: Optional[Dict[str, Any]] = None,
        explicitly_approved: bool = False,
        cancel_event: Optional[Any] = None,
        deadline: Optional[float] = None,
        step_check: Optional[Any] = None,
        on_dispatch: Optional[Any] = None,
    ) -> AdapterResult:
        self._validate_target(hwnd, operation)
        p = params or {}
        text = str(p.get("text", ""))
        char_delay_s = float(p.get("char_delay_s", 0.0))
        self.control.validate_action(
            AutomationAction("adapter:send_text", f"{self.adapter_id}:{hwnd}", tier=TIER_MEDIUM),
            explicitly_approved=explicitly_approved,
        )
        posted = self._provider.send_text(
            hwnd,
            text,
            cancel_event=cancel_event,
            deadline=deadline,
            step_check=step_check,
            char_delay_s=char_delay_s,
            on_dispatch=on_dispatch,
        )
        return AdapterResult(
            ok=True,
            adapter_id=self.adapter_id,
            operation=operation,
            detail=f"Sent {posted} chars to Edit HWND {hwnd}",
            background_safe=True,
        )


class Win32ButtonAdapter(ApplicationAdapter):
    adapter_id = "win32_button"
    window_class = "Button"
    supported_operations = ("click",)

    def __init__(
        self,
        control: PCControlManager,
        *,
        provider: Optional[WindowMessageProvider] = None,
        compatibility: Optional[CompatibilityRegistry] = None,
    ) -> None:
        super().__init__(control, compatibility)
        self._provider = provider or WindowMessageProvider()

    def execute(
        self,
        hwnd: int,
        operation: str,
        *,
        params: Optional[Dict[str, Any]] = None,
        explicitly_approved: bool = False,
        cancel_event: Optional[Any] = None,
        deadline: Optional[float] = None,
        step_check: Optional[Any] = None,
        on_dispatch: Optional[Any] = None,
    ) -> AdapterResult:
        self._validate_target(hwnd, operation)
        p = params or {}
        x = int(p.get("x", 10))
        y = int(p.get("y", 10))
        self.control.validate_action(
            AutomationAction("adapter:click", f"{self.adapter_id}:{hwnd}", tier=TIER_MEDIUM),
            explicitly_approved=explicitly_approved,
        )
        self._provider.click(
            hwnd,
            x,
            y,
            cancel_event=cancel_event,
            deadline=deadline,
            step_check=step_check,
            on_dispatch=on_dispatch,
        )
        return AdapterResult(
            ok=True,
            adapter_id=self.adapter_id,
            operation=operation,
            detail=f"Clicked Button HWND {hwnd} at ({x}, {y})",
            background_safe=True,
        )


class AdapterRegistry:
    def __init__(self, control: PCControlManager) -> None:
        self._adapters: Dict[str, ApplicationAdapter] = {}
        for adapter in (Win32EditAdapter(control), Win32ButtonAdapter(control)):
            self._adapters[adapter.adapter_id] = adapter

    def get(self, adapter_id: str) -> ApplicationAdapter:
        if adapter_id not in self._adapters:
            raise KeyError(f"Unknown adapter: {adapter_id}")
        return self._adapters[adapter_id]

    def list_all(self) -> List[ApplicationAdapter]:
        return list(self._adapters.values())
