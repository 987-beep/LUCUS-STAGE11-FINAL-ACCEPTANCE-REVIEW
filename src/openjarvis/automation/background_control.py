"""Milestone 3.5: Independent Background PC Control architecture.

Strictly separates:
- **Background mode (default):** targeted Win32 window messages (``PostMessageW``)
  to an explicit ``hwnd``. Never calls ``SetCursorPos``, ``mouse_event``,
  ``keybd_event``, or ``SendInput`` and never steals foreground focus.
- **Foreground mode (explicit opt-in only):** wraps the legacy ``ActionExecutor``
  and requires both ``mode == AutomationMode.FOREGROUND`` and
  ``explicitly_approved=True``.

Never silently falls back from background automation to foreground input.
"""

from __future__ import annotations

import ctypes
import enum
import sys
import threading
import time
import uuid
from abc import ABC, abstractmethod
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable, Deque, Dict, List, Optional

from openjarvis.automation.pc_control import (
    TIER_MEDIUM,
    AutomationAction,
    EmergencyStopError,
    PCControlManager,
)

# Win32 window message constants
WM_KEYDOWN = 0x0100
WM_KEYUP = 0x0101
WM_CHAR = 0x0102
WM_LBUTTONDOWN = 0x0201
WM_LBUTTONUP = 0x0202
MK_LBUTTON = 0x0001


class AutomationMode(str, enum.Enum):
    BACKGROUND = "background"
    FOREGROUND = "foreground"


class OperationState(str, enum.Enum):
    QUEUED = "queued"
    RUNNING = "running"
    CANCELLATION_REQUESTED = "cancellation_requested"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"
    TIMED_OUT = "timed_out"
    INTERRUPTED = "interrupted"


TERMINAL_OPERATION_STATES = {
    OperationState.COMPLETED,
    OperationState.FAILED,
    OperationState.CANCELLED,
    OperationState.TIMED_OUT,
    OperationState.INTERRUPTED,
}


class BackgroundUnsupportedError(RuntimeError):
    """Raised when a target window/app cannot be automated in background mode."""


class ForegroundPermissionError(PermissionError):
    """Raised when foreground input is attempted without explicit opt-in & approval."""


class SessionCancelledError(RuntimeError):
    """Raised when an automation session has been cancelled."""


class OperationTimeoutError(TimeoutError):
    """Raised when an operation exceeds its execution deadline."""


class QueueFullError(RuntimeError):
    """Raised when the bounded automation waiting queue is full."""


class DuplicateOperationError(RuntimeError):
    """Raised when a duplicate operation idempotency key is submitted."""


class OperationInterruptedError(RuntimeError):
    """Raised when an in-flight operation is interrupted after partial OS dispatch."""

    def __init__(self, message: str, *, dispatched_to_os: bool = False) -> None:
        super().__init__(message)
        self.dispatched_to_os = dispatched_to_os


class AutomationProvider(ABC):
    provider_id: str
    affects_cursor: bool
    affects_focus: bool
    affects_keyboard: bool

    @abstractmethod
    def send_text(self, hwnd: int, text: str) -> None:
        """Send text to target window."""

    @abstractmethod
    def click(self, hwnd: int, x: int, y: int) -> None:
        """Click client coordinates in target window."""


class WindowMessageProvider(AutomationProvider):
    """Targets a specific HWND via Win32 ``PostMessageW``.

    Does NOT move the physical cursor, does NOT steal foreground focus, and
    does NOT call ``SendInput``, ``mouse_event``, or ``keybd_event``.
    """

    provider_id = "win32_post_message"
    affects_cursor = False
    affects_focus = False
    affects_keyboard = False

    def _check_hwnd(self, hwnd: int) -> None:
        if hwnd <= 0:
            raise BackgroundUnsupportedError(
                "No valid target HWND provided; refusing to fall back to foreground input."
            )

    def send_text(
        self,
        hwnd: int,
        text: str,
        *,
        cancel_event: Optional[threading.Event] = None,
        deadline: Optional[float] = None,
        step_check: Optional[Callable[[], None]] = None,
        char_delay_s: float = 0.0,
        on_dispatch: Optional[Callable[[], None]] = None,
    ) -> int:
        """Post WM_CHAR messages; returns number of characters actually posted to OS."""
        self._check_hwnd(hwnd)
        if sys.platform != "win32":
            raise BackgroundUnsupportedError("WindowMessageProvider requires Windows.")
        post = ctypes.windll.user32.PostMessageW
        posted = 0
        for ch in text:
            if cancel_event is not None and cancel_event.is_set():
                if posted > 0:
                    raise OperationInterruptedError(
                        f"Cancelled after {posted}/{len(text)} chars were already posted to OS; "
                        "already-posted WM_CHAR messages cannot be retracted.",
                        dispatched_to_os=True,
                    )
                raise SessionCancelledError("Operation cancelled before any WM_CHAR was posted.")
            if deadline is not None and time.monotonic() > deadline:
                if posted > 0:
                    raise OperationTimeoutError(
                        f"Timed out after {posted}/{len(text)} chars were posted to OS."
                    )
                raise OperationTimeoutError("Operation timed out before dispatch.")
            if step_check is not None:
                step_check()
            ok = post(hwnd, WM_CHAR, ord(ch), 0)
            if not ok:
                raise BackgroundUnsupportedError(
                    f"PostMessageW failed for HWND {hwnd} after {posted} chars."
                )
            posted += 1
            if on_dispatch is not None and posted == 1:
                on_dispatch()
            if char_delay_s > 0.0:
                time.sleep(char_delay_s)
        return posted

    def click(
        self,
        hwnd: int,
        x: int,
        y: int,
        *,
        cancel_event: Optional[threading.Event] = None,
        deadline: Optional[float] = None,
        step_check: Optional[Callable[[], None]] = None,
        on_dispatch: Optional[Callable[[], None]] = None,
    ) -> None:
        self._check_hwnd(hwnd)
        if sys.platform != "win32":
            raise BackgroundUnsupportedError("WindowMessageProvider requires Windows.")
        if cancel_event is not None and cancel_event.is_set():
            raise SessionCancelledError("Operation cancelled before click was posted.")
        if deadline is not None and time.monotonic() > deadline:
            raise OperationTimeoutError("Operation timed out before click was posted.")
        if step_check is not None:
            step_check()
        lparam = ((y & 0xFFFF) << 16) | (x & 0xFFFF)
        post = ctypes.windll.user32.PostMessageW
        if not post(hwnd, WM_LBUTTONDOWN, MK_LBUTTON, lparam):
            raise BackgroundUnsupportedError(f"PostMessageW WM_LBUTTONDOWN failed for HWND {hwnd}.")
        if on_dispatch is not None:
            on_dispatch()
        post(hwnd, WM_LBUTTONUP, 0, lparam)


class SessionExpiredError(RuntimeError):
    """Raised when an automation session has expired."""


class TargetOwnershipError(PermissionError):
    """Raised when a target HWND does not match the session's bound HWND or PID."""


def _window_pid(hwnd: int) -> int:
    if sys.platform != "win32" or hwnd <= 0:
        return 0
    import ctypes.wintypes as wintypes

    fn = ctypes.windll.user32.GetWindowThreadProcessId
    fn.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    fn.restype = wintypes.DWORD
    pid = wintypes.DWORD(0)
    fn(wintypes.HWND(hwnd), ctypes.byref(pid))
    return int(pid.value)


@dataclass(slots=True)
class AutomationSession:
    session_id: str
    target_app: str
    hwnd: int
    owner_pid: int = 0
    mode: AutomationMode = AutomationMode.BACKGROUND
    cancelled: bool = False
    expires_at: float = field(default_factory=lambda: time.monotonic() + 300.0)
    history: Deque[str] = field(default_factory=lambda: deque(maxlen=100))
    _op_lock: threading.Lock = field(default_factory=threading.Lock)

    def cancel(self) -> None:
        self.cancelled = True

    def is_expired(self) -> bool:
        return time.monotonic() > self.expires_at

    def validate_target(self, hwnd: int) -> None:
        if self.cancelled:
            raise SessionCancelledError(f"Session '{self.session_id}' was cancelled.")
        if self.is_expired():
            raise SessionExpiredError(f"Session '{self.session_id}' has expired.")
        if hwnd != self.hwnd:
            raise TargetOwnershipError(
                f"Cross-session target substitution blocked: expected HWND {self.hwnd}, got {hwnd}."
            )
        if self.owner_pid > 0 and sys.platform == "win32":
            if not ctypes.windll.user32.IsWindow(self.hwnd):
                raise BackgroundUnsupportedError(f"Target HWND {self.hwnd} no longer exists.")
            current_pid = _window_pid(self.hwnd)
            if current_pid != self.owner_pid:
                raise TargetOwnershipError(
                    f"Target HWND {self.hwnd} PID changed ({self.owner_pid} -> {current_pid})."
                )


@dataclass(slots=True)
class OperationRecord:
    operation_id: str
    session_id: Optional[str]
    adapter_id: str
    hwnd: int
    operation: str
    state: OperationState = OperationState.QUEUED
    dispatched_to_os: bool = False
    detail: str = ""
    error_code: Optional[str] = None
    idempotency_key: Optional[str] = None
    deadline: float = 0.0
    created_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    updated_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    cancel_event: threading.Event = field(default_factory=threading.Event, repr=False)

    @property
    def is_terminal(self) -> bool:
        return self.state in TERMINAL_OPERATION_STATES

    @property
    def cancellable(self) -> bool:
        return self.state in {OperationState.QUEUED, OperationState.RUNNING}

    def to_dict(self) -> Dict[str, Any]:
        return {
            "operationId": self.operation_id,
            "sessionId": self.session_id,
            "adapterId": self.adapter_id,
            "hwnd": self.hwnd,
            "operation": self.operation,
            "state": self.state.value,
            "dispatchedToOs": self.dispatched_to_os,
            "cancellable": self.cancellable,
            "detail": self.detail,
            "errorCode": self.error_code,
            "createdAt": self.created_at,
            "updatedAt": self.updated_at,
        }


class BackgroundAutomationManager:
    """Manages isolated automation sessions with bounded concurrency, deadlines, and cancellation."""

    def __init__(
        self,
        control: PCControlManager,
        *,
        background_provider: Optional[AutomationProvider] = None,
        foreground_provider: Optional[AutomationProvider] = None,
        max_concurrent_ops: int = 4,
        max_queued_ops: int = 16,
    ) -> None:
        self.control = control
        self.background_provider: AutomationProvider = (
            background_provider or WindowMessageProvider()
        )
        self.foreground_provider = foreground_provider
        self._sessions: Dict[str, AutomationSession] = {}
        self._operations: Dict[str, OperationRecord] = {}
        self._operation_order: Deque[str] = deque(maxlen=200)
        self._idempotency_keys: Dict[str, str] = {}
        self._state_lock = threading.Lock()
        self._global_sem = threading.Semaphore(max(1, max_concurrent_ops))
        self._max_queued_ops = max(1, max_queued_ops)
        self._waiting_count = 0
        self.control.emergency_stop.add_listener(self._on_emergency_stop)

    def _on_emergency_stop(self) -> None:
        with self._state_lock:
            now = datetime.now(timezone.utc).isoformat()
            for rec in self._operations.values():
                if rec.state == OperationState.QUEUED:
                    rec.state = OperationState.INTERRUPTED
                    rec.error_code = "emergency_stop"
                    rec.detail = "Aborted in queue due to EmergencyStop."
                    rec.updated_at = now
                    rec.cancel_event.set()
                elif rec.state in {OperationState.RUNNING, OperationState.CANCELLATION_REQUESTED}:
                    rec.cancel_event.set()
                    rec.updated_at = now

    def create_session(
        self,
        target_app: str,
        *,
        hwnd: int,
        mode: AutomationMode = AutomationMode.BACKGROUND,
        ttl_s: float = 300.0,
    ) -> AutomationSession:
        self.cleanup_expired()
        sid = uuid.uuid4().hex[:12]
        session = AutomationSession(
            session_id=sid,
            target_app=target_app,
            hwnd=hwnd,
            owner_pid=_window_pid(hwnd),
            mode=mode,
            expires_at=time.monotonic() + max(1.0, ttl_s),
        )
        self._sessions[sid] = session
        return session

    def get_session(self, session_id: str) -> AutomationSession:
        if session_id not in self._sessions:
            raise KeyError(f"Unknown session: {session_id}")
        return self._sessions[session_id]

    def cleanup_expired(self) -> int:
        expired = [k for k, s in self._sessions.items() if s.is_expired()]
        for k in expired:
            del self._sessions[k]
        return len(expired)

    def list_sessions(self) -> List[AutomationSession]:
        self.cleanup_expired()
        return list(self._sessions.values())

    def cancel_session(self, session_id: str) -> None:
        if session_id in self._sessions:
            self._sessions[session_id].cancel()
        with self._state_lock:
            now = datetime.now(timezone.utc).isoformat()
            for rec in self._operations.values():
                if rec.session_id == session_id and not rec.is_terminal:
                    rec.cancel_event.set()
                    if rec.state == OperationState.QUEUED:
                        rec.state = OperationState.CANCELLED
                        rec.error_code = "session_cancelled"
                        rec.detail = "Cancelled in queue because session was cancelled."
                    elif rec.state == OperationState.RUNNING:
                        rec.state = OperationState.CANCELLATION_REQUESTED
                    rec.updated_at = now

    def get_operation(self, operation_id: str) -> OperationRecord:
        with self._state_lock:
            if operation_id not in self._operations:
                raise KeyError(f"Unknown operation: {operation_id}")
            return self._operations[operation_id]

    def list_operations(self) -> List[OperationRecord]:
        with self._state_lock:
            return [self._operations[oid] for oid in self._operation_order if oid in self._operations]

    def cancel_operation(self, operation_id: str) -> OperationRecord:
        with self._state_lock:
            if operation_id not in self._operations:
                raise KeyError(f"Unknown operation: {operation_id}")
            rec = self._operations[operation_id]
            if rec.is_terminal:
                return rec
            rec.cancel_event.set()
            now = datetime.now(timezone.utc).isoformat()
            if rec.state == OperationState.QUEUED:
                rec.state = OperationState.CANCELLED
                rec.error_code = "cancelled"
                rec.detail = "Cancelled while queued before dispatch."
            elif rec.state == OperationState.RUNNING:
                rec.state = OperationState.CANCELLATION_REQUESTED
                rec.detail = "Cancellation requested while running."
            rec.updated_at = now
            return rec

    def _register_operation(
        self,
        *,
        session_id: Optional[str],
        adapter_id: str,
        hwnd: int,
        operation: str,
        timeout_s: float,
        idempotency_key: Optional[str],
    ) -> OperationRecord:
        self.control.emergency_stop.check()
        with self._state_lock:
            if idempotency_key:
                dedup_key = f"{session_id or 'global'}:{idempotency_key}"
                if dedup_key in self._idempotency_keys:
                    raise DuplicateOperationError(
                        f"Duplicate operation rejected for idempotency_key '{idempotency_key}'."
                    )
            if self._waiting_count >= self._max_queued_ops:
                raise QueueFullError(
                    f"Automation queue is full ({self._max_queued_ops} waiting operations)."
                )
            oid = uuid.uuid4().hex[:12]
            rec = OperationRecord(
                operation_id=oid,
                session_id=session_id,
                adapter_id=adapter_id,
                hwnd=hwnd,
                operation=operation,
                state=OperationState.QUEUED,
                deadline=time.monotonic() + max(0.05, timeout_s),
                idempotency_key=idempotency_key,
            )
            if idempotency_key:
                self._idempotency_keys[f"{session_id or 'global'}:{idempotency_key}"] = oid
            self._operations[oid] = rec
            self._operation_order.append(oid)
            self._waiting_count += 1
            return rec

    def _set_op_state(
        self,
        rec: OperationRecord,
        state: OperationState,
        *,
        detail: Optional[str] = None,
        error_code: Optional[str] = None,
    ) -> None:
        with self._state_lock:
            rec.state = state
            if detail is not None:
                rec.detail = detail
            if error_code is not None:
                rec.error_code = error_code
            rec.updated_at = datetime.now(timezone.utc).isoformat()

    def execute_guarded_operation(
        self,
        *,
        session_id: Optional[str],
        adapter_id: str,
        hwnd: int,
        operation: str,
        runner: Callable[[OperationRecord], str],
        timeout_s: float = 10.0,
        idempotency_key: Optional[str] = None,
        _pre_start_hook: Optional[Callable[[OperationRecord], None]] = None,
    ) -> OperationRecord:
        """Execute an operation with bounded queueing, per-session lock, deadline, and cancellation."""
        session: Optional[AutomationSession] = None
        if session_id is not None:
            session = self.get_session(session_id)
            session.validate_target(hwnd)

        rec = self._register_operation(
            session_id=session_id,
            adapter_id=adapter_id,
            hwnd=hwnd,
            operation=operation,
            timeout_s=timeout_s,
            idempotency_key=idempotency_key,
        )

        acquired_sem = False
        acquired_session_lock = False
        decremented_wait = False

        def _release_wait() -> None:
            nonlocal decremented_wait
            if not decremented_wait:
                with self._state_lock:
                    self._waiting_count = max(0, self._waiting_count - 1)
                decremented_wait = True

        try:
            if _pre_start_hook is not None:
                _pre_start_hook(rec)

            # Wait for global capacity with deadline and cancellation polling
            while not acquired_sem:
                if self.control.emergency_stop.is_triggered:
                    self._set_op_state(
                        rec,
                        OperationState.INTERRUPTED,
                        detail="Aborted before dispatch due to EmergencyStop.",
                        error_code="emergency_stop",
                    )
                    raise EmergencyStopError(rec.detail)
                if rec.cancel_event.is_set() or (session and session.cancelled):
                    self._set_op_state(
                        rec,
                        OperationState.CANCELLED,
                        detail="Cancelled in queue before dispatch.",
                        error_code="cancelled",
                    )
                    raise SessionCancelledError(rec.detail)
                if session and session.is_expired():
                    self._set_op_state(
                        rec,
                        OperationState.FAILED,
                        detail="Session expired while queued.",
                        error_code="session_expired",
                    )
                    raise SessionExpiredError(rec.detail)
                remaining = rec.deadline - time.monotonic()
                if remaining <= 0:
                    self._set_op_state(
                        rec,
                        OperationState.TIMED_OUT,
                        detail="Timed out while waiting in queue.",
                        error_code="timeout",
                    )
                    raise OperationTimeoutError(rec.detail)
                acquired_sem = self._global_sem.acquire(timeout=min(0.02, remaining))

            # Acquire per-session lock if bound to a session
            if session is not None:
                while not acquired_session_lock:
                    if self.control.emergency_stop.is_triggered:
                        self._set_op_state(
                            rec,
                            OperationState.INTERRUPTED,
                            detail="Aborted before dispatch due to EmergencyStop.",
                            error_code="emergency_stop",
                        )
                        raise EmergencyStopError(rec.detail)
                    if rec.cancel_event.is_set() or session.cancelled:
                        self._set_op_state(
                            rec,
                            OperationState.CANCELLED,
                            detail="Cancelled while waiting for session lock.",
                            error_code="cancelled",
                        )
                        raise SessionCancelledError(rec.detail)
                    if session.is_expired():
                        self._set_op_state(
                            rec,
                            OperationState.FAILED,
                            detail="Session expired while waiting for session lock.",
                            error_code="session_expired",
                        )
                        raise SessionExpiredError(rec.detail)
                    remaining = rec.deadline - time.monotonic()
                    if remaining <= 0:
                        self._set_op_state(
                            rec,
                            OperationState.TIMED_OUT,
                            detail="Timed out waiting for session lock.",
                            error_code="timeout",
                        )
                        raise OperationTimeoutError(rec.detail)
                    acquired_session_lock = session._op_lock.acquire(timeout=min(0.02, remaining))

            _release_wait()

            # Pre-dispatch validation
            self.control.emergency_stop.check()
            if rec.cancel_event.is_set() or (session and session.cancelled):
                self._set_op_state(
                    rec,
                    OperationState.CANCELLED,
                    detail="Cancelled immediately before dispatch.",
                    error_code="cancelled",
                )
                raise SessionCancelledError(rec.detail)
            if time.monotonic() > rec.deadline:
                self._set_op_state(
                    rec,
                    OperationState.TIMED_OUT,
                    detail="Timed out immediately before dispatch.",
                    error_code="timeout",
                )
                raise OperationTimeoutError(rec.detail)
            if session is not None:
                session.validate_target(hwnd)

            self._set_op_state(rec, OperationState.RUNNING, detail="Executing.")
            detail = runner(rec)
            # If cancellation was requested after OS dispatch completed atomically,
            # report COMPLETED honestly rather than falsely claiming retraction.
            if rec.cancel_event.is_set() and rec.dispatched_to_os:
                detail = (
                    f"{detail} (Cancellation requested after OS dispatch; "
                    "already-posted message cannot be retracted.)"
                )
            self._set_op_state(rec, OperationState.COMPLETED, detail=detail)
            return rec

        except OperationTimeoutError as exc:
            self._set_op_state(
                rec,
                OperationState.TIMED_OUT,
                detail=str(exc),
                error_code="timeout",
            )
            raise
        except OperationInterruptedError as exc:
            rec.dispatched_to_os = rec.dispatched_to_os or exc.dispatched_to_os
            self._set_op_state(
                rec,
                OperationState.INTERRUPTED,
                detail=str(exc),
                error_code="interrupted",
            )
            raise
        except SessionCancelledError as exc:
            if rec.dispatched_to_os:
                self._set_op_state(
                    rec,
                    OperationState.INTERRUPTED,
                    detail=f"{exc} (partial OS dispatch occurred)",
                    error_code="interrupted",
                )
            else:
                self._set_op_state(
                    rec,
                    OperationState.CANCELLED,
                    detail=str(exc),
                    error_code="cancelled",
                )
            raise
        except EmergencyStopError as exc:
            self._set_op_state(
                rec,
                OperationState.INTERRUPTED,
                detail=str(exc),
                error_code="emergency_stop",
            )
            raise
        except Exception as exc:
            if not rec.is_terminal:
                self._set_op_state(
                    rec,
                    OperationState.FAILED,
                    detail=str(exc),
                    error_code=type(exc).__name__,
                )
            raise
        finally:
            _release_wait()
            if acquired_session_lock and session is not None:
                session._op_lock.release()
            if acquired_sem:
                self._global_sem.release()

    def _resolve_provider(
        self,
        session: AutomationSession,
        *,
        explicitly_approved: bool,
    ) -> AutomationProvider:
        if session.cancelled:
            raise SessionCancelledError(f"Session '{session.session_id}' was cancelled.")
        if session.mode == AutomationMode.BACKGROUND:
            return self.background_provider
        if not explicitly_approved:
            raise ForegroundPermissionError(
                "Foreground input affects physical mouse/keyboard/focus and requires "
                "explicit user approval. Automatic fallback is disabled."
            )
        if self.foreground_provider is None:
            raise BackgroundUnsupportedError("No foreground provider configured.")
        return self.foreground_provider

    def send_text(
        self,
        session_id: str,
        text: str,
        *,
        explicitly_approved: bool = False,
    ) -> None:
        session = self._sessions[session_id]
        provider = self._resolve_provider(session, explicitly_approved=explicitly_approved)
        self.control.validate_action(
            AutomationAction("bg_send_text", session.target_app, tier=TIER_MEDIUM),
            explicitly_approved=explicitly_approved,
        )
        provider.send_text(session.hwnd, text)
        session.history.append(f"{provider.provider_id}:send_text")

    def click(
        self,
        session_id: str,
        x: int,
        y: int,
        *,
        explicitly_approved: bool = False,
    ) -> None:
        session = self._sessions[session_id]
        provider = self._resolve_provider(session, explicitly_approved=explicitly_approved)
        self.control.validate_action(
            AutomationAction("bg_click", f"{session.target_app}:{x},{y}", tier=TIER_MEDIUM),
            explicitly_approved=explicitly_approved,
        )
        provider.click(session.hwnd, x, y)
        session.history.append(f"{provider.provider_id}:click:{x},{y}")
