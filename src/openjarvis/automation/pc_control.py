"""Milestone 1 (Phase 3): Permission-controlled Windows PC Control Safety Framework.

Separates planning from execution and enforces:
- Global ``EmergencyStop`` kill switch checked before every action.
- 4-tier ``ApprovalGate`` (``trivial``, ``low``, ``medium``, ``high`` — ``high`` always asks).
- Allowlisted application launches (default-deny for unapproved executables).
- Bounded action history (``deque(maxlen=200)``).
- Never bypasses UAC, OS permissions, or Stage 3 local-only controls.
"""

from __future__ import annotations

import hashlib
import json
import threading
import time
import uuid
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Deque, Dict, List, Optional, Set

TIER_TRIVIAL = "trivial"
TIER_LOW = "low"
TIER_MEDIUM = "medium"
TIER_HIGH = "high"


class EmergencyStopError(RuntimeError):
    """Raised when an automation action is blocked by the global emergency stop."""


class ApprovalRequiredError(PermissionError):
    """Raised when an action requires explicit user approval before execution."""


class ApprovalScopeError(PermissionError):
    """Raised when a scoped approval token is expired, reused, or mismatched."""


class DisallowedApplicationError(PermissionError):
    """Raised when attempting to launch an application outside the allowlist."""


@dataclass(slots=True)
class AutomationAction:
    action_type: str
    target: str
    tier: str = TIER_MEDIUM
    params: Dict[str, object] = field(default_factory=dict)


@dataclass(slots=True)
class ActionRecord:
    action_type: str
    target: str
    tier: str
    status: str
    reason: str
    timestamp: str


@dataclass(slots=True)
class ScopedApproval:
    approval_id: str
    actor: str
    session_id: str
    hwnd: int
    owner_pid: int
    adapter_id: str
    operation: str
    params_hash: str
    expires_at: float
    used: bool = False


def hash_operation_params(params: Optional[Dict[str, Any]]) -> str:
    """Return a deterministic SHA-256 digest of relevant operation parameters."""
    canonical = json.dumps(params or {}, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


class EmergencyStop:
    """Thread-safe global kill switch for all PC automation actions."""

    def __init__(self) -> None:
        self._event = threading.Event()
        self._lock = threading.Lock()
        self._listeners: List[Any] = []

    def add_listener(self, callback: Any) -> None:
        with self._lock:
            self._listeners.append(callback)

    def trigger(self) -> None:
        self._event.set()
        with self._lock:
            listeners = list(self._listeners)
        for cb in listeners:
            try:
                cb()
            except Exception:
                pass

    def reset(self, *, authorized: bool = True) -> None:
        if not authorized:
            raise ApprovalRequiredError("Authorized confirmation is required to reset EmergencyStop.")
        self._event.clear()

    @property
    def is_triggered(self) -> bool:
        return self._event.is_set()

    def check(self) -> None:
        if self._event.is_set():
            raise EmergencyStopError("Global emergency stop is active; action aborted.")


class ApprovalGate:
    """Enforces explicit user approval and scoped single-use tokens for PC automation."""

    def __init__(self) -> None:
        self._remembered: Set[str] = set()
        self._scoped: Dict[str, ScopedApproval] = {}
        self._lock = threading.Lock()

    def remember(self, action_key: str, *, tier: str) -> None:
        if tier == TIER_HIGH:
            raise ValueError("TIER_HIGH actions can never be auto-remembered.")
        self._remembered.add(action_key)

    def issue_scoped_approval(
        self,
        *,
        actor: str,
        session_id: str,
        hwnd: int,
        owner_pid: int,
        adapter_id: str,
        operation: str,
        params: Optional[Dict[str, Any]] = None,
        ttl_s: float = 60.0,
    ) -> ScopedApproval:
        if not actor.strip():
            raise ApprovalScopeError("Authenticated actor is required to issue scoped approval.")
        approval = ScopedApproval(
            approval_id=uuid.uuid4().hex[:16],
            actor=actor,
            session_id=session_id,
            hwnd=hwnd,
            owner_pid=owner_pid,
            adapter_id=adapter_id,
            operation=operation,
            params_hash=hash_operation_params(params),
            expires_at=time.monotonic() + max(1.0, ttl_s),
            used=False,
        )
        with self._lock:
            self._scoped[approval.approval_id] = approval
        return approval

    def consume_scoped_approval(
        self,
        approval_id: str,
        *,
        actor: str,
        session_id: str,
        hwnd: int,
        owner_pid: int,
        adapter_id: str,
        operation: str,
        params: Optional[Dict[str, Any]] = None,
    ) -> ScopedApproval:
        with self._lock:
            approval = self._scoped.get(approval_id)
            if approval is None:
                raise ApprovalScopeError(f"Unknown approval token: {approval_id}")
            if approval.used:
                raise ApprovalScopeError(f"Approval token '{approval_id}' has already been used.")
            if time.monotonic() > approval.expires_at:
                raise ApprovalScopeError(f"Approval token '{approval_id}' has expired.")
            if approval.actor != actor:
                raise ApprovalScopeError("Approval actor mismatch.")
            if approval.session_id != session_id:
                raise ApprovalScopeError("Approval session_id mismatch.")
            if approval.hwnd != hwnd or approval.owner_pid != owner_pid:
                raise ApprovalScopeError("Approval target HWND/PID mismatch.")
            if approval.adapter_id != adapter_id:
                raise ApprovalScopeError("Approval adapter_id mismatch.")
            if approval.operation != operation:
                raise ApprovalScopeError("Approval operation mismatch.")
            if approval.params_hash != hash_operation_params(params):
                raise ApprovalScopeError("Approval parameters mismatch.")
            approval.used = True
            return approval

    def check(self, action: AutomationAction, *, explicitly_approved: bool = False) -> None:
        if action.tier == TIER_TRIVIAL:
            return
        if explicitly_approved:
            return
        key = f"{action.action_type}:{action.target}"
        if action.tier != TIER_HIGH and key in self._remembered:
            return
        raise ApprovalRequiredError(
            f"Action '{action.action_type}' on '{action.target}' "
            f"(tier={action.tier}) requires explicit user approval."
        )


class WindowManager:
    """Allowlist-based application launch policy."""

    def __init__(self, allowed_apps: Optional[Set[str]] = None) -> None:
        self._allowed = {a.lower() for a in (allowed_apps or {"notepad.exe", "calc.exe"})}

    def validate_launch(self, executable: str) -> None:
        raw = (executable or "").strip()
        if any(sep in raw for sep in ("/", "\\", "..")) or raw.lower() not in self._allowed:
            raise DisallowedApplicationError(
                f"Application '{executable}' is not in the approved launch allowlist."
            )


class PCControlManager:
    """Coordinates planning, emergency-stop, approval gating, and bounded audit log."""

    def __init__(
        self,
        *,
        emergency_stop: Optional[EmergencyStop] = None,
        approval_gate: Optional[ApprovalGate] = None,
        window_manager: Optional[WindowManager] = None,
    ) -> None:
        self.emergency_stop = emergency_stop or EmergencyStop()
        self.approval_gate = approval_gate or ApprovalGate()
        self.window_manager = window_manager or WindowManager()
        self._history: Deque[ActionRecord] = deque(maxlen=200)

    def _record(self, action: AutomationAction, status: str, reason: str) -> None:
        self._history.append(
            ActionRecord(
                action_type=action.action_type,
                target=action.target,
                tier=action.tier,
                status=status,
                reason=reason,
                timestamp=datetime.now(timezone.utc).isoformat(),
            )
        )

    def validate_action(
        self,
        action: AutomationAction,
        *,
        explicitly_approved: bool = False,
    ) -> ActionRecord:
        """Validate an action against EmergencyStop, allowlist, and ApprovalGate."""
        try:
            self.emergency_stop.check()
            if action.action_type == "launch_app":
                self.window_manager.validate_launch(action.target)
            self.approval_gate.check(action, explicitly_approved=explicitly_approved)
        except (EmergencyStopError, ApprovalRequiredError, DisallowedApplicationError) as exc:
            self._record(action, "blocked", str(exc))
            raise
        rec = ActionRecord(
            action_type=action.action_type,
            target=action.target,
            tier=action.tier,
            status="approved",
            reason="Passed EmergencyStop, allowlist, and ApprovalGate.",
            timestamp=datetime.now(timezone.utc).isoformat(),
        )
        self._history.append(rec)
        return rec

    def history(self) -> List[ActionRecord]:
        return list(self._history)
