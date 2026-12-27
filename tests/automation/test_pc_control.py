"""Tests for Milestone 1 PCControlManager, SkillManager, and LUCUS APIs."""

from __future__ import annotations

import unittest

from fastapi import FastAPI
from fastapi.testclient import TestClient

from openjarvis.automation.pc_control import (
    TIER_HIGH,
    TIER_LOW,
    TIER_TRIVIAL,
    ApprovalRequiredError,
    AutomationAction,
    DisallowedApplicationError,
    EmergencyStopError,
    PCControlManager,
)
from openjarvis.server import lucus_router as lr
from openjarvis.skills.lucus_skills import (
    SkillManager,
    SkillManifest,
    SkillSecurityError,
)


class TestPCControlAndSkills(unittest.TestCase):
    def test_emergency_stop_blocks_all_actions(self) -> None:
        mgr = PCControlManager()
        mgr.emergency_stop.trigger()
        with self.assertRaises(EmergencyStopError):
            mgr.validate_action(AutomationAction("read_pointer", "screen", tier=TIER_TRIVIAL))
        mgr.emergency_stop.reset()
        rec = mgr.validate_action(AutomationAction("read_pointer", "screen", tier=TIER_TRIVIAL))
        self.assertEqual(rec.status, "approved")

    def test_approval_tiers_and_high_never_remembered(self) -> None:
        mgr = PCControlManager()
        with self.assertRaises(ValueError):
            mgr.approval_gate.remember("shell:rm", tier=TIER_HIGH)
        with self.assertRaises(ApprovalRequiredError):
            mgr.validate_action(AutomationAction("shell", "dir", tier=TIER_HIGH))
        mgr.approval_gate.remember("focus:notepad.exe", tier=TIER_LOW)
        rec = mgr.validate_action(AutomationAction("focus", "notepad.exe", tier=TIER_LOW))
        self.assertEqual(rec.status, "approved")

    def test_window_allowlist_blocks_unapproved_app(self) -> None:
        mgr = PCControlManager()
        with self.assertRaises(DisallowedApplicationError):
            mgr.validate_action(AutomationAction("launch_app", "powershell.exe", tier=TIER_HIGH))
        rec = mgr.validate_action(
            AutomationAction("launch_app", "notepad.exe", tier=TIER_LOW),
            explicitly_approved=True,
        )
        self.assertEqual(rec.status, "approved")

    def test_third_party_skill_blocked_in_main_process(self) -> None:
        sm = SkillManager()
        sm.register(SkillManifest("untrusted_ext", "3rd party", trusted_builtin=False, enabled=True))
        with self.assertRaises(SkillSecurityError):
            sm.set_enabled("untrusted_ext", True)

    def test_diagnostics_emergency_stop_and_skills_endpoints(self) -> None:
        app = FastAPI()
        app.include_router(lr.lucus_router)
        client = TestClient(app)

        diag = client.get("/v1/lucus/diagnostics")
        self.assertEqual(diag.status_code, 200)
        self.assertTrue(diag.json()["localOnlyInference"])
        self.assertIn("availableRamMb", diag.json())

        r = client.post("/v1/lucus/pc/emergency-stop")
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.json()["emergencyStop"])

        r = client.post("/v1/lucus/pc/reset")
        self.assertEqual(r.status_code, 200)
        self.assertFalse(r.json()["emergencyStop"])

        skills = client.get("/v1/lucus/skills")
        self.assertEqual(skills.status_code, 200)
        self.assertGreaterEqual(len(skills.json()), 5)


if __name__ == "__main__":
    unittest.main()
