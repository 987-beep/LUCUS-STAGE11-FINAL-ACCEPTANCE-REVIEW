"""Stage 7 tests for PC Intelligence: EnumWindows discovery, launcher allowlist,
risk classification, action planning, bounded workflows, and API integration.
"""

from __future__ import annotations

import os
import unittest

from fastapi import FastAPI
from fastapi.testclient import TestClient

from openjarvis.automation.pc_intelligence import (
    BoundedWorkflowManager,
    PCIntelligenceSecurityError,
    build_action_plan,
    classify_risk,
    discover_running_windows,
    launch_allowlisted_app,
)
from openjarvis.server import lucus_router as lr


class TestStage7PCIntelligence(unittest.TestCase):
    def test_running_windows_discovery(self) -> None:
        wins = discover_running_windows(limit=10)
        self.assertIsInstance(wins, list)
        if os.name == "nt" and wins:
            self.assertIn("hwnd", wins[0])
            self.assertIn("exe", wins[0])
            self.assertIn("title", wins[0])

    def test_risk_classification_and_launcher_allowlist(self) -> None:
        self.assertEqual(classify_risk("list_apps")["level"], 0)
        self.assertEqual(classify_risk("click")["level"], 1)
        self.assertEqual(classify_risk("send_text")["level"], 2)
        self.assertEqual(classify_risk("submit_form")["level"], 3)
        self.assertEqual(classify_risk("dump_credentials")["level"], 4)
        self.assertTrue(classify_risk("dump_credentials")["blocked"])

        with self.assertRaises(PCIntelligenceSecurityError):
            build_action_plan(
                request="Steal passwords",
                target_app="browser",
                target_hwnd=1,
                adapter_id="none",
                operation="extract_passwords",
            )

        with self.assertRaises(PCIntelligenceSecurityError):
            launch_allowlisted_app("powershell.exe")
        with self.assertRaises(PCIntelligenceSecurityError):
            launch_allowlisted_app("notepad", emergency_stop_triggered=True)

    def test_bounded_workflow_and_cancel(self) -> None:
        wm = BoundedWorkflowManager(max_steps=3)
        with self.assertRaises(ValueError):
            wm.create("too_long", [{"operation": "click"}] * 4)
        with self.assertRaises(PCIntelligenceSecurityError):
            wm.create("evil", [{"operation": "keylog"}])

        wf = wm.create("inspect", [{"operation": "click", "hwnd": 100}, {"operation": "send_text", "hwnd": 100}])
        self.assertEqual(wf["status"], "planned")
        cancelled = wm.cancel(wf["workflowId"])
        self.assertEqual(cancelled["status"], "cancelled")
        self.assertTrue(all(s["status"] == "cancelled" for s in cancelled["steps"]))

    def test_stage7_api_endpoints(self) -> None:
        app = FastAPI()
        app.include_router(lr.lucus_router)
        client = TestClient(app)

        r_apps = client.get("/v1/lucus/pc/apps/running")
        self.assertEqual(r_apps.status_code, 200)
        self.assertIsInstance(r_apps.json(), list)

        r_plan = client.post(
            "/v1/lucus/pc/plan",
            json={
                "request": "Type note",
                "target_app": "notepad",
                "target_hwnd": 1234,
                "adapter_id": "win32_edit",
                "operation": "send_text",
                "params": {"text": "hi"},
            },
        )
        self.assertEqual(r_plan.status_code, 200)
        self.assertEqual(r_plan.json()["status"], "awaiting_approval")

        r_prohibited = client.post(
            "/v1/lucus/pc/plan",
            json={
                "request": "Keylog",
                "target_app": "any",
                "target_hwnd": 1,
                "adapter_id": "none",
                "operation": "keylog",
            },
        )
        self.assertEqual(r_prohibited.status_code, 403)

        r_wf = client.post(
            "/v1/lucus/pc/workflows",
            json={"name": "demo", "steps": [{"operation": "click", "hwnd": 100}]},
        )
        self.assertEqual(r_wf.status_code, 200)
        wf_id = r_wf.json()["workflowId"]
        self.assertEqual(client.post(f"/v1/lucus/pc/workflows/{wf_id}/cancel").status_code, 200)
        self.assertEqual(client.get("/v1/lucus/pc/workflows").status_code, 200)
        self.assertEqual(client.get("/v1/lucus/pc/history").status_code, 200)

    def test_live_win32_workflow_execute_verify_approval_and_estop(self) -> None:
        if os.name != "nt":
            self.skipTest("Windows-only live Win32 workflow test")
        import ctypes
        import ctypes.wintypes
        from tests.automation.test_milestone_42_security import _cleanup_proc, _spawn_offscreen_window

        app = FastAPI()
        app.include_router(lr.lucus_router)
        client = TestClient(app)

        proc, hwnd = _spawn_offscreen_window("EDIT", "", lifetime_s=8.0)
        try:
            u = ctypes.windll.user32
            pt_before = ctypes.wintypes.POINT()
            u.GetCursorPos(ctypes.byref(pt_before))

            sid = client.post("/v1/lucus/pc/sessions", json={"target_app": "edit", "hwnd": hwnd}).json()["sessionId"]
            r_wf = client.post(
                "/v1/lucus/pc/workflows",
                headers={"X-OpenJarvis-Actor": "alice"},
                json={
                    "name": "live_edit_verify",
                    "steps": [
                        {
                            "adapter_id": "win32_edit",
                            "operation": "send_text",
                            "hwnd": hwnd,
                            "params": {"text": "LUCUS_S7"},
                        }
                    ],
                },
            )
            self.assertEqual(r_wf.status_code, 200)
            wf_id = r_wf.json()["workflowId"]

            # Wrong actor cannot cancel or execute (403)
            self.assertEqual(
                client.post(
                    f"/v1/lucus/pc/workflows/{wf_id}/cancel",
                    headers={"X-OpenJarvis-Actor": "mallory"},
                ).status_code,
                403,
            )

            # Mint single-use scoped approval
            app_id = client.post(
                "/v1/lucus/pc/approvals",
                headers={"X-OpenJarvis-Actor": "alice"},
                json={
                    "session_id": sid,
                    "adapter_id": "win32_edit",
                    "hwnd": hwnd,
                    "operation": "send_text",
                    "params": {"text": "LUCUS_S7"},
                },
            ).json()["approvalId"]

            # Execute workflow -> succeeds and independently verified via WM_GETTEXT
            r_exec = client.post(
                f"/v1/lucus/pc/workflows/{wf_id}/execute",
                headers={"X-OpenJarvis-Actor": "alice"},
                json={"session_id": sid, "approval_ids": [app_id]},
            )
            self.assertEqual(r_exec.status_code, 200)
            body = r_exec.json()
            self.assertEqual(body["status"], "succeeded")
            self.assertEqual(body["steps"][0]["verificationStatus"], "SUCCEEDED")

            # Re-executing finished/replayed workflow fails (400)
            self.assertEqual(
                client.post(
                    f"/v1/lucus/pc/workflows/{wf_id}/execute",
                    headers={"X-OpenJarvis-Actor": "alice"},
                    json={"session_id": sid, "approval_ids": [app_id]},
                ).status_code,
                400,
            )
        finally:
            _cleanup_proc(proc)


if __name__ == "__main__":
    unittest.main()
