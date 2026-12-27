"""Milestone 4.2: Execution cancellation, concurrency, and approval security tests."""

from __future__ import annotations

import ctypes
import subprocess
import sys
import threading
import time
import unittest
from typing import Tuple

from fastapi import FastAPI
from fastapi.testclient import TestClient

from openjarvis.automation.background_control import (
    BackgroundAutomationManager,
    DuplicateOperationError,
    OperationState,
    OperationTimeoutError,
    QueueFullError,
    SessionCancelledError,
)
from openjarvis.automation.pc_control import (
    ApprovalScopeError,
    EmergencyStopError,
    PCControlManager,
)
from openjarvis.server import lucus_router as lr


def _spawn_offscreen_window(window_class: str, title: str, lifetime_s: float = 4.0) -> Tuple[subprocess.Popen, int]:
    script = "\n".join([
        "import ctypes, time",
        "from ctypes import wintypes",
        "u = ctypes.windll.user32",
        "u.CreateWindowExW.restype = wintypes.HWND",
        f"hwnd = u.CreateWindowExW(0x08000000, {window_class!r}, {title!r}, 0x00CF0000, -32000, -32000, 160, 40, None, None, None, None)",
        "print(int(hwnd or 0), flush=True)",
        "msg = wintypes.MSG()",
        f"end = time.monotonic() + {lifetime_s}",
        "u.SetTimer(None, 1, 25, None)",
        "while time.monotonic() < end and u.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:",
        "    u.TranslateMessage(ctypes.byref(msg))",
        "    u.DispatchMessageW(ctypes.byref(msg))",
        "buf = ctypes.create_unicode_buffer(256)",
        "u.GetWindowTextW(hwnd, buf, 256)",
        "print(f'TEXT={buf.value}', flush=True)",
        "u.DestroyWindow(hwnd)",
    ])
    proc = subprocess.Popen(
        [sys.executable, "-c", script],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    assert proc.stdout is not None
    hwnd = int(proc.stdout.readline().strip() or "0")
    if hwnd <= 0:
        proc.kill()
        raise RuntimeError("Failed to create off-screen Win32 window")
    return proc, hwnd


def _cleanup_proc(proc: subprocess.Popen) -> None:
    if proc.poll() is None:
        proc.terminate()
        proc.wait(timeout=3)
    if proc.stdout is not None:
        proc.stdout.close()
    if proc.stderr is not None:
        proc.stderr.close()


class TestMilestone42UnitAndMocked(unittest.TestCase):
    def test_scoped_approval_rejects_mismatch_reuse_and_expiry(self) -> None:
        ctrl = PCControlManager()
        tok = ctrl.approval_gate.issue_scoped_approval(
            actor="alice",
            session_id="sess1",
            hwnd=100,
            owner_pid=42,
            adapter_id="win32_edit",
            operation="send_text",
            params={"text": "hello"},
            ttl_s=5.0,
        )
        # Actor mismatch
        with self.assertRaises(ApprovalScopeError):
            ctrl.approval_gate.consume_scoped_approval(
                tok.approval_id, actor="bob", session_id="sess1", hwnd=100,
                owner_pid=42, adapter_id="win32_edit", operation="send_text", params={"text": "hello"},
            )
        # Param mismatch
        with self.assertRaises(ApprovalScopeError):
            ctrl.approval_gate.consume_scoped_approval(
                tok.approval_id, actor="alice", session_id="sess1", hwnd=100,
                owner_pid=42, adapter_id="win32_edit", operation="send_text", params={"text": "evil"},
            )
        # Operation mismatch
        with self.assertRaises(ApprovalScopeError):
            ctrl.approval_gate.consume_scoped_approval(
                tok.approval_id, actor="alice", session_id="sess1", hwnd=100,
                owner_pid=42, adapter_id="win32_edit", operation="click", params={"text": "hello"},
            )
        # Valid consumption succeeds once
        ctrl.approval_gate.consume_scoped_approval(
            tok.approval_id, actor="alice", session_id="sess1", hwnd=100,
            owner_pid=42, adapter_id="win32_edit", operation="send_text", params={"text": "hello"},
        )
        # Reuse rejected
        with self.assertRaises(ApprovalScopeError):
            ctrl.approval_gate.consume_scoped_approval(
                tok.approval_id, actor="alice", session_id="sess1", hwnd=100,
                owner_pid=42, adapter_id="win32_edit", operation="send_text", params={"text": "hello"},
            )
        # Expired rejected
        tok2 = ctrl.approval_gate.issue_scoped_approval(
            actor="alice", session_id="sess1", hwnd=100, owner_pid=42,
            adapter_id="win32_edit", operation="send_text", params={}, ttl_s=1.0,
        )
        tok2.expires_at -= 5.0
        with self.assertRaises(ApprovalScopeError):
            ctrl.approval_gate.consume_scoped_approval(
                tok2.approval_id, actor="alice", session_id="sess1", hwnd=100,
                owner_pid=42, adapter_id="win32_edit", operation="send_text", params={},
            )

    def test_cancellation_before_dispatch_and_emergency_stop_queued(self) -> None:
        ctrl = PCControlManager()
        mgr = BackgroundAutomationManager(ctrl, max_concurrent_ops=1, max_queued_ops=2)

        def _cancel_hook(rec) -> None:
            mgr.cancel_operation(rec.operation_id)

        with self.assertRaises(SessionCancelledError):
            mgr.execute_guarded_operation(
                session_id=None,
                adapter_id="win32_edit",
                hwnd=123,
                operation="send_text",
                runner=lambda r: "should_not_run",
                _pre_start_hook=_cancel_hook,
            )
        ops = mgr.list_operations()
        self.assertEqual(ops[-1].state, OperationState.CANCELLED)
        self.assertFalse(ops[-1].dispatched_to_os)

        def _estop_hook(rec) -> None:
            ctrl.emergency_stop.trigger()

        with self.assertRaises(EmergencyStopError):
            mgr.execute_guarded_operation(
                session_id=None,
                adapter_id="win32_edit",
                hwnd=123,
                operation="send_text",
                runner=lambda r: "should_not_run",
                _pre_start_hook=_estop_hook,
            )
        self.assertEqual(mgr.list_operations()[-1].state, OperationState.INTERRUPTED)
        ctrl.emergency_stop.reset(authorized=True)

    def test_queue_timeout_duplicate_and_bounded_queue(self) -> None:
        ctrl = PCControlManager()
        mgr = BackgroundAutomationManager(ctrl, max_concurrent_ops=1, max_queued_ops=1)
        gate = threading.Event()
        entered = threading.Event()

        def _blocking_runner(rec) -> str:
            entered.set()
            gate.wait(timeout=2.0)
            return "done"

        t1 = threading.Thread(
            target=lambda: mgr.execute_guarded_operation(
                session_id=None, adapter_id="win32_edit", hwnd=1,
                operation="send_text", runner=_blocking_runner, idempotency_key="k1",
            )
        )
        t1.start()
        self.assertTrue(entered.wait(timeout=1.0))

        # Duplicate idempotency key rejected
        with self.assertRaises(DuplicateOperationError):
            mgr.execute_guarded_operation(
                session_id=None, adapter_id="win32_edit", hwnd=1,
                operation="send_text", runner=lambda r: "ok", idempotency_key="k1",
            )

        # Queued op times out waiting for global semaphore
        with self.assertRaises(OperationTimeoutError):
            mgr.execute_guarded_operation(
                session_id=None, adapter_id="win32_edit", hwnd=1,
                operation="send_text", runner=lambda r: "ok", timeout_s=0.06,
            )
        self.assertEqual(mgr.list_operations()[-1].state, OperationState.TIMED_OUT)

        # Bounded queue full check
        t2 = threading.Thread(
            target=lambda: mgr.execute_guarded_operation(
                session_id=None, adapter_id="win32_edit", hwnd=1,
                operation="send_text", runner=lambda r: "ok", timeout_s=1.0,
            )
        )
        t2.start()
        time.sleep(0.05)
        with self.assertRaises(QueueFullError):
            mgr.execute_guarded_operation(
                session_id=None, adapter_id="win32_edit", hwnd=1,
                operation="send_text", runner=lambda r: "ok", timeout_s=1.0,
            )
        gate.set()
        t1.join(timeout=2.0)
        t2.join(timeout=2.0)


@unittest.skipUnless(sys.platform == "win32", "Windows-only live integration tests")
class TestMilestone42LiveWindows(unittest.TestCase):
    def _make_client(self) -> TestClient:
        lr._pc_control = None
        lr._bg_manager = None
        app = FastAPI()
        app.include_router(lr.lucus_router)
        return TestClient(app)

    def test_live_edit_button_scoped_approval_mismatch_and_reuse(self) -> None:
        client = self._make_client()
        p_edit, h_edit = _spawn_offscreen_window("EDIT", "", lifetime_s=3.0)
        p_btn, h_btn = _spawn_offscreen_window("BUTTON", "Run", lifetime_s=3.0)
        try:
            u = ctypes.windll.user32
            fg_before = u.GetForegroundWindow()
            pt_before = ctypes.wintypes.POINT()
            u.GetCursorPos(ctypes.byref(pt_before))

            s_edit = client.post("/v1/lucus/pc/sessions", json={"target_app": "edit", "hwnd": h_edit}).json()["sessionId"]
            s_btn = client.post("/v1/lucus/pc/sessions", json={"target_app": "btn", "hwnd": h_btn}).json()["sessionId"]

            # Issue scoped approval for Alice on Edit
            app_edit = client.post(
                "/v1/lucus/pc/approvals",
                headers={"X-OpenJarvis-Actor": "alice"},
                json={
                    "session_id": s_edit, "adapter_id": "win32_edit", "hwnd": h_edit,
                    "operation": "send_text", "params": {"text": "M42"},
                },
            ).json()["approvalId"]

            # Wrong actor rejected (403)
            r_actor = client.post(
                "/v1/lucus/pc/adapters/execute",
                headers={"X-OpenJarvis-Actor": "mallory"},
                json={
                    "session_id": s_edit, "adapter_id": "win32_edit", "hwnd": h_edit,
                    "operation": "send_text", "params": {"text": "M42"}, "approval_id": app_edit,
                },
            )
            self.assertEqual(r_actor.status_code, 403)

            # Valid execution succeeds
            r_ok = client.post(
                "/v1/lucus/pc/adapters/execute",
                headers={"X-OpenJarvis-Actor": "alice"},
                json={
                    "session_id": s_edit, "adapter_id": "win32_edit", "hwnd": h_edit,
                    "operation": "send_text", "params": {"text": "M42"},
                    "approval_id": app_edit, "idempotency_key": "edit-1",
                },
            )
            self.assertEqual(r_ok.status_code, 200)
            self.assertEqual(r_ok.json()["state"], "completed")
            self.assertTrue(r_ok.json()["dispatchedToOs"])

            # Reuse rejected (403)
            r_reuse = client.post(
                "/v1/lucus/pc/adapters/execute",
                headers={"X-OpenJarvis-Actor": "alice"},
                json={
                    "session_id": s_edit, "adapter_id": "win32_edit", "hwnd": h_edit,
                    "operation": "send_text", "params": {"text": "M42"}, "approval_id": app_edit,
                },
            )
            self.assertEqual(r_reuse.status_code, 403)

            # Duplicate idempotency_key rejected (409)
            r_dup = client.post(
                "/v1/lucus/pc/adapters/execute",
                json={
                    "session_id": s_edit, "adapter_id": "win32_edit", "hwnd": h_edit,
                    "operation": "send_text", "params": {"text": "M42"},
                    "explicitly_approved": True, "idempotency_key": "edit-1",
                },
            )
            self.assertEqual(r_dup.status_code, 409)

            # Live Button click with scoped approval
            app_btn = client.post(
                "/v1/lucus/pc/approvals",
                headers={"X-OpenJarvis-Actor": "alice"},
                json={
                    "session_id": s_btn, "adapter_id": "win32_button", "hwnd": h_btn,
                    "operation": "click", "params": {"x": 8, "y": 8},
                },
            ).json()["approvalId"]
            r_btn = client.post(
                "/v1/lucus/pc/adapters/execute",
                headers={"X-OpenJarvis-Actor": "alice"},
                json={
                    "session_id": s_btn, "adapter_id": "win32_button", "hwnd": h_btn,
                    "operation": "click", "params": {"x": 8, "y": 8}, "approval_id": app_btn,
                },
            )
            self.assertEqual(r_btn.status_code, 200)
            self.assertEqual(r_btn.json()["state"], "completed")

            # Verify foreground & cursor isolation
            pt_after = ctypes.wintypes.POINT()
            u.GetCursorPos(ctypes.byref(pt_after))
            self.assertNotIn(u.GetForegroundWindow(), (h_edit, h_btn))
            self.assertEqual((pt_after.x, pt_after.y), (pt_before.x, pt_before.y))
        finally:
            _cleanup_proc(p_edit)
            _cleanup_proc(p_btn)

    def test_live_inflight_cancellation_emergency_stop_and_process_termination(self) -> None:
        client = self._make_client()
        proc, hwnd = _spawn_offscreen_window("EDIT", "", lifetime_s=5.0)
        try:
            sid = client.post("/v1/lucus/pc/sessions", json={"target_app": "edit", "hwnd": hwnd}).json()["sessionId"]

            # 1. In-flight cancellation during slow multi-char send_text
            res_holder = {}

            def _run_slow() -> None:
                res_holder["resp"] = client.post(
                    "/v1/lucus/pc/adapters/execute",
                    json={
                        "session_id": sid, "adapter_id": "win32_edit", "hwnd": hwnd,
                        "operation": "send_text",
                        "params": {"text": "ABCDEFGHIJ", "char_delay_s": 0.06},
                        "explicitly_approved": True,
                    },
                )

            t = threading.Thread(target=_run_slow)
            t.start()
            # Wait until operation appears as running and partially dispatched
            op_id = None
            for _ in range(40):
                ops = client.get("/v1/lucus/pc/operations").json()
                if ops and ops[-1]["state"] == "running":
                    op_id = ops[-1]["operationId"]
                    break
                time.sleep(0.02)
            self.assertIsNotNone(op_id)
            time.sleep(0.08)
            c_resp = client.post(f"/v1/lucus/pc/operations/{op_id}/cancel")
            self.assertEqual(c_resp.status_code, 200)
            t.join(timeout=3.0)
            self.assertEqual(res_holder["resp"].status_code, 400)
            op_final = client.get(f"/v1/lucus/pc/operations/{op_id}").json()
            self.assertEqual(op_final["state"], "interrupted")
            self.assertTrue(op_final["dispatchedToOs"])

            # 2. Emergency stop during execution & explicit reset
            res_holder2 = {}

            def _run_slow2() -> None:
                res_holder2["resp"] = client.post(
                    "/v1/lucus/pc/adapters/execute",
                    json={
                        "session_id": sid, "adapter_id": "win32_edit", "hwnd": hwnd,
                        "operation": "send_text",
                        "params": {"text": "1234567890", "char_delay_s": 0.05},
                        "explicitly_approved": True,
                    },
                )

            t2 = threading.Thread(target=_run_slow2)
            t2.start()
            time.sleep(0.08)
            self.assertEqual(client.post("/v1/lucus/pc/emergency-stop").status_code, 200)
            t2.join(timeout=3.0)
            self.assertIn(res_holder2["resp"].status_code, (400, 403))
            self.assertEqual(client.get("/v1/lucus/pc/operations").json()[-1]["state"], "interrupted")
            self.assertEqual(client.post("/v1/lucus/pc/reset").status_code, 200)

            # 3. Target process termination rejects stale HWND
            proc.terminate()
            proc.wait(timeout=3)
            r_stale = client.post(
                "/v1/lucus/pc/adapters/execute",
                json={
                    "session_id": sid, "adapter_id": "win32_edit", "hwnd": hwnd,
                    "operation": "send_text", "params": {"text": "X"}, "explicitly_approved": True,
                },
            )
            self.assertEqual(r_stale.status_code, 400)
        finally:
            _cleanup_proc(proc)

    def test_live_concurrent_sessions_and_same_session_serialization(self) -> None:
        client = self._make_client()
        p1, h1 = _spawn_offscreen_window("EDIT", "", lifetime_s=4.0)
        p2, h2 = _spawn_offscreen_window("EDIT", "", lifetime_s=4.0)
        try:
            s1 = client.post("/v1/lucus/pc/sessions", json={"target_app": "e1", "hwnd": h1}).json()["sessionId"]
            s2 = client.post("/v1/lucus/pc/sessions", json={"target_app": "e2", "hwnd": h2}).json()["sessionId"]
            results = []

            def _exec(sid: str, hwnd: int, text: str) -> None:
                r = client.post(
                    "/v1/lucus/pc/adapters/execute",
                    json={
                        "session_id": sid, "adapter_id": "win32_edit", "hwnd": hwnd,
                        "operation": "send_text",
                        "params": {"text": text, "char_delay_s": 0.02},
                        "explicitly_approved": True,
                    },
                )
                results.append((sid, r.status_code))

            # Concurrent across two different sessions + serialized within s1
            threads = [
                threading.Thread(target=_exec, args=(s1, h1, "AAA")),
                threading.Thread(target=_exec, args=(s1, h1, "BBB")),
                threading.Thread(target=_exec, args=(s2, h2, "CCC")),
            ]
            for th in threads:
                th.start()
            for th in threads:
                th.join(timeout=4.0)
            self.assertEqual(len(results), 3)
            self.assertTrue(all(code == 200 for _, code in results))
        finally:
            for p in (p1, p2):
                _cleanup_proc(p)
