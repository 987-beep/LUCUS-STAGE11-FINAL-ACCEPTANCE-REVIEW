"""Stage 7: Unified PC Intelligence, Application Discovery, Risk Classification,
Action Planning, and Bounded Multi-Step Workflows.

Reuses PCControlManager, ApprovalGate, EmergencyStop, AdapterRegistry, and
BackgroundAutomationManager without creating parallel security or control systems.
"""

from __future__ import annotations

import ctypes
import ctypes.wintypes
import os
import subprocess
import threading
import time
import uuid
from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List, Optional

ALLOWED_LAUNCH_APPS: Dict[str, str] = {
    "notepad": "notepad.exe",
    "calculator": "calc.exe",
    "explorer": "explorer.exe",
}

PROHIBITED_OPERATIONS = frozenset(
    {"dump_credentials", "extract_passwords", "keylog", "bypass_uac", "disable_security", "arbitrary_shell"}
)


class PCIntelligenceSecurityError(PermissionError):
    """Raised when an operation violates Stage 7 risk or launcher policy."""


def classify_risk(operation: str) -> Dict[str, Any]:
    """Classify an operation into Risk Levels 0 (read-only) through 4 (prohibited)."""
    op = (operation or "").strip().lower()
    if op in PROHIBITED_OPERATIONS:
        return {"level": 4, "label": "prohibited", "requiresApproval": False, "blocked": True}
    if op in {"send_message_external", "submit_form", "delete_important", "publish", "purchase"}:
        return {"level": 3, "label": "sensitive_external", "requiresApproval": True, "blocked": False}
    if op in {"send_text", "type_text", "edit_document", "create_file", "rename_file", "move_file"}:
        return {"level": 2, "label": "content_modification", "requiresApproval": True, "blocked": False}
    if op in {"open_app", "switch_window", "click", "select_tab", "expand_menu"}:
        return {"level": 1, "label": "low_risk_reversible", "requiresApproval": True, "blocked": False}
    return {"level": 0, "label": "read_only", "requiresApproval": False, "blocked": False}


def discover_running_windows(limit: int = 40) -> List[Dict[str, Any]]:
    """Enumerate visible top-level Windows applications using EnumWindows + psutil."""
    if os.name != "nt":
        return []
    import psutil

    user32 = ctypes.windll.user32
    results: List[Dict[str, Any]] = []
    enum_proc = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.wintypes.HWND, ctypes.wintypes.LPARAM)

    def _cb(hwnd: int, _lp: int) -> bool:
        if len(results) >= limit:
            return False
        if not user32.IsWindowVisible(hwnd):
            return True
        length = user32.GetWindowTextLengthW(hwnd)
        if length <= 0:
            return True
        buf = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buf, length + 1)
        title = buf.value.strip()
        if not title:
            return True
        pid = ctypes.wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        exe_name = ""
        try:
            exe_name = psutil.Process(pid.value).name()
        except Exception:
            exe_name = "unknown"
        results.append(
            {
                "hwnd": int(hwnd),
                "pid": int(pid.value),
                "exe": exe_name,
                "title": title[:160],
                "visible": True,
            }
        )
        return True

    user32.EnumWindows(enum_proc(_cb), 0)
    return results


def launch_allowlisted_app(app_key: str, *, emergency_stop_triggered: bool = False) -> Dict[str, Any]:
    """Launch only an explicitly allowlisted Windows built-in application."""
    if emergency_stop_triggered:
        raise PCIntelligenceSecurityError("EmergencyStop is active.")
    key = (app_key or "").strip().lower()
    if key not in ALLOWED_LAUNCH_APPS:
        raise PCIntelligenceSecurityError(
            f"Application '{app_key}' is not in the controlled launcher allowlist: {sorted(ALLOWED_LAUNCH_APPS)}."
        )
    exe = ALLOWED_LAUNCH_APPS[key]
    proc = subprocess.Popen([exe])
    return {"ok": True, "appKey": key, "exe": exe, "pid": proc.pid}


@dataclass
class ActionPlan:
    plan_id: str
    request: str
    target_app: str
    target_hwnd: int
    adapter_id: str
    operation: str
    params: Dict[str, Any]
    evidence: List[str]
    risk: Dict[str, Any]
    verification_strategy: str
    status: str = "planned"
    created_at: float = field(default_factory=time.time)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def build_action_plan(
    *,
    request: str,
    target_app: str,
    target_hwnd: int,
    adapter_id: str,
    operation: str,
    params: Optional[Dict[str, Any]] = None,
    evidence: Optional[List[str]] = None,
) -> ActionPlan:
    risk = classify_risk(operation)
    if risk["blocked"]:
        raise PCIntelligenceSecurityError(f"Operation '{operation}' is Level 4 prohibited.")
    return ActionPlan(
        plan_id=f"plan_{uuid.uuid4().hex[:12]}",
        request=request[:300],
        target_app=target_app[:80],
        target_hwnd=int(target_hwnd),
        adapter_id=adapter_id[:60],
        operation=operation[:60],
        params=dict(params or {}),
        evidence=list(evidence or ["user_request"]),
        risk=risk,
        verification_strategy="Verify target HWND validity and post-operation state before reporting success.",
        status="awaiting_approval" if risk["requiresApproval"] else "planned",
    )


class BoundedWorkflowManager:
    """Thread-safe bounded multi-step workflow engine with approval, execution,
    post-step verification, EmergencyStop, and cancellation.
    """

    def __init__(self, max_steps: int = 10, max_history: int = 100) -> None:
        self._lock = threading.RLock()
        self._max_steps = max_steps
        self._max_history = max_history
        self._workflows: Dict[str, Dict[str, Any]] = {}
        self._audit: List[Dict[str, Any]] = []

    def _record_audit(self, wf_id: str, actor: str, status: str, detail: str) -> None:
        self._audit.append(
            {
                "timestamp": time.time(),
                "workflowId": wf_id,
                "actor": actor,
                "status": status,
                "detail": detail[:240],
            }
        )
        if len(self._audit) > self._max_history:
            self._audit = self._audit[-self._max_history :]

    def create(self, name: str, steps: List[Dict[str, Any]], *, owner: str = "local-user") -> Dict[str, Any]:
        if not steps or len(steps) > self._max_steps:
            raise ValueError(f"Workflow must have 1-{self._max_steps} steps.")
        for st in steps:
            risk = classify_risk(str(st.get("operation", "")))
            if risk["blocked"]:
                raise PCIntelligenceSecurityError(f"Prohibited workflow step: {st.get('operation')}")
        wid = f"wf_{uuid.uuid4().hex[:10]}"
        wf = {
            "workflowId": wid,
            "name": name[:120],
            "owner": owner,
            "status": "planned",
            "currentStep": 0,
            "totalSteps": len(steps),
            "steps": [
                {
                    "index": idx,
                    "adapterId": str(s.get("adapter_id", "win32_button")),
                    "operation": str(s.get("operation", "")),
                    "targetHwnd": int(s.get("hwnd", 0)),
                    "params": dict(s.get("params") or {}),
                    "risk": classify_risk(str(s.get("operation", ""))),
                    "status": "pending",
                    "verificationStatus": "PENDING",
                    "detail": "",
                }
                for idx, s in enumerate(steps)
            ],
            "createdAt": time.time(),
        }
        with self._lock:
            self._workflows[wid] = wf
            if len(self._workflows) > self._max_history:
                oldest = next(iter(self._workflows))
                del self._workflows[oldest]
            self._record_audit(wid, owner, "planned", f"steps={len(steps)}")
        return wf

    def _verify_step(self, adapter_id: str, hwnd: int, operation: str, params: Dict[str, Any]) -> str:
        """Independently verify post-operation state where supported."""
        if os.name != "nt" or hwnd <= 0:
            return "UNKNOWN"
        user32 = ctypes.windll.user32
        if not user32.IsWindow(hwnd):
            return "FAILED"
        if adapter_id == "win32_edit" and operation == "send_text":
            expected = str(params.get("text", ""))
            # WM_GETTEXTLENGTH = 0x000E, WM_GETTEXT = 0x000D; allow brief PostMessageW pump
            for _ in range(6):
                length = user32.SendMessageW(hwnd, 0x000E, 0, 0)
                if length > 0:
                    buf = ctypes.create_unicode_buffer(length + 1)
                    user32.SendMessageW(hwnd, 0x000D, length + 1, buf)
                    if expected in buf.value:
                        return "SUCCEEDED"
                elif not expected:
                    return "SUCCEEDED"
                time.sleep(0.05)
            return "FAILED"
        return "UNKNOWN"

    def execute(
        self,
        wf_id: str,
        *,
        pc_control: Any,
        actor: str = "local-user",
        session_id: str = "",
        approval_ids: Optional[List[str]] = None,
        timeout_s: float = 30.0,
    ) -> Dict[str, Any]:
        from openjarvis.automation.app_adapters import AdapterRegistry

        with self._lock:
            if wf_id not in self._workflows:
                raise KeyError(f"Unknown workflow: {wf_id}")
            wf = self._workflows[wf_id]
            if wf["owner"] != actor:
                raise PCIntelligenceSecurityError("Workflow belongs to a different actor.")
            if wf["status"] in {"cancelled", "executing", "succeeded", "failed"}:
                raise ValueError(f"Workflow '{wf_id}' cannot execute in state '{wf['status']}'.")
            wf["status"] = "executing"

        reg = AdapterRegistry(pc_control)
        t0 = time.monotonic()
        approvals = list(approval_ids or [])

        for idx, step in enumerate(wf["steps"]):
            if wf["status"] == "cancelled":
                step["status"] = "cancelled"
                step["verificationStatus"] = "CANCELLED"
                break
            if time.monotonic() - t0 > timeout_s:
                step["status"] = "timed_out"
                step["verificationStatus"] = "FAILED"
                step["detail"] = "Workflow timeout exceeded."
                wf["status"] = "failed"
                break
            if pc_control.emergency_stop.is_triggered:
                step["status"] = "blocked"
                step["verificationStatus"] = "FAILED"
                step["detail"] = "EmergencyStop is active."
                wf["status"] = "blocked"
                break

            wf["currentStep"] = idx
            hwnd = int(step["targetHwnd"])
            adapter_id = step["adapterId"]
            op = step["operation"]
            params = dict(step.get("params") or {})

            if os.name == "nt" and hwnd > 0 and not ctypes.windll.user32.IsWindow(hwnd):
                step["status"] = "failed"
                step["verificationStatus"] = "FAILED"
                step["detail"] = f"Stale or closed target HWND {hwnd}."
                wf["status"] = "failed"
                break

            if step["risk"]["requiresApproval"]:
                if idx >= len(approvals) or not approvals[idx]:
                    step["status"] = "blocked"
                    step["verificationStatus"] = "FAILED"
                    step["detail"] = "Missing scoped approval_id."
                    wf["status"] = "blocked"
                    break
                owner_pid = 0
                if os.name == "nt" and hwnd > 0:
                    dw_pid = ctypes.wintypes.DWORD()
                    ctypes.windll.user32.GetWindowThreadProcessId(hwnd, ctypes.byref(dw_pid))
                    owner_pid = int(dw_pid.value)
                pc_control.approval_gate.consume_scoped_approval(
                    approvals[idx],
                    actor=actor,
                    session_id=session_id,
                    hwnd=hwnd,
                    owner_pid=owner_pid,
                    adapter_id=adapter_id,
                    operation=op,
                    params=params,
                )

            try:
                adapter = reg.get(adapter_id)
                res = adapter.execute(hwnd, op, params=params, explicitly_approved=True)
                if not res.ok:
                    step["status"] = "failed"
                    step["verificationStatus"] = "FAILED"
                    step["detail"] = res.detail
                    wf["status"] = "failed"
                    break
                ver = self._verify_step(adapter_id, hwnd, op, params)
                step["verificationStatus"] = ver
                step["status"] = "succeeded" if ver == "SUCCEEDED" else ("unverified" if ver == "UNKNOWN" else "failed")
                step["detail"] = res.detail
                if ver == "FAILED":
                    wf["status"] = "failed"
                    break
            except Exception as exc:
                step["status"] = "failed"
                step["verificationStatus"] = "FAILED"
                step["detail"] = str(exc)[:200]
                wf["status"] = "failed"
                break
        else:
            if wf["status"] == "executing":
                all_verified = all(s["verificationStatus"] == "SUCCEEDED" for s in wf["steps"])
                wf["status"] = "succeeded" if all_verified else "executed_unverified"

        with self._lock:
            self._record_audit(wf_id, actor, wf["status"], f"step={wf['currentStep']}")
        return wf

    def cancel(self, wf_id: str, *, actor: Optional[str] = None) -> Dict[str, Any]:
        with self._lock:
            if wf_id not in self._workflows:
                raise KeyError(f"Unknown workflow: {wf_id}")
            wf = self._workflows[wf_id]
            if actor is not None and wf["owner"] != actor:
                raise PCIntelligenceSecurityError("Cannot cancel another actor's workflow.")
            wf["status"] = "cancelled"
            for st in wf["steps"]:
                if st["status"] == "pending":
                    st["status"] = "cancelled"
                    st["verificationStatus"] = "CANCELLED"
            self._record_audit(wf_id, wf["owner"], "cancelled", "Cancelled by user/system.")
            return wf

    def list_all(self) -> List[Dict[str, Any]]:
        with self._lock:
            return list(self._workflows.values())

    def audit_history(self) -> List[Dict[str, Any]]:
        with self._lock:
            return list(self._audit)
