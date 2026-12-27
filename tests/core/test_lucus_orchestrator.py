"""Milestone 5.6: Unified Intelligence, Tool Registry & Orchestration tests."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

from openjarvis.automation.pc_control import PCControlManager
from openjarvis.core.lucus_identity import LucusIdentityStore
from openjarvis.core.lucus_orchestrator import (
    LucusOrchestrator,
    ToolValidationError,
    classify_intent,
    parse_tool_call,
)
from openjarvis.engine.primary_model import PrimaryModelStore
from openjarvis.memory.lucus_memory import LucusMemoryStore
from openjarvis.server import lucus_router as lr
from openjarvis.skills.lucus_skills import SkillManager


class TestLucusOrchestrator(unittest.TestCase):
    def _make_orchestrator(self, tmp: str) -> LucusOrchestrator:
        return LucusOrchestrator(
            identity_store=LucusIdentityStore(Path(tmp) / "identity.json"),
            memory_store=LucusMemoryStore(Path(tmp) / "mem.db"),
            primary_store=PrimaryModelStore(Path(tmp) / "primary.json"),
            pc_control=PCControlManager(),
            skill_manager=SkillManager(),
        )

    def test_intent_classification_and_tool_call_parsing(self) -> None:
        self.assertEqual(classify_intent("Check the status of my LUCUS project and unfinished tasks"), "multi_step_workflow")
        self.assertEqual(classify_intent("Check my available RAM"), "system_diagnostics")
        self.assertEqual(classify_intent("Remember that I prefer concise replies"), "memory_update")
        self.assertEqual(classify_intent("buy a new laptop"), "unsupported")
        self.assertEqual(classify_intent("do it"), "ambiguous")

        self.assertIsNone(parse_tool_call("Just plain text"))
        self.assertIsNone(parse_tool_call("{malformed json"))
        parsed = parse_tool_call('```json\n{"tool": "system.diagnostics", "arguments": {}}\n```')
        self.assertEqual(parsed, {"tool": "system.diagnostics", "arguments": {}})
        with self.assertRaises(ToolValidationError):
            parse_tool_call('{"tool": "system.diagnostics", "arguments": ["bad"]}')

    def test_multistep_workflow_approval_emergency_stop_and_schema_validation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            orch = self._make_orchestrator(tmp)
            pid = orch.memory_store.create_project("LUCUS")
            orch.memory_store.create_task("Verify orchestration", project_id=pid)

            # Multi-step read workflow succeeds with real tool output
            wf = orch.handle_request("Check the status of my LUCUS project and list the unfinished tasks.")
            self.assertEqual(wf.state, "completed")
            self.assertEqual([s.tool_id for s in wf.steps], ["projects.list", "tasks.list"])
            self.assertIn("LUCUS", wf.steps[0].output)
            self.assertIn("Verify orchestration", wf.steps[1].output)

            # Unknown tool and unsupported argument rejected
            wf_bad = orch.handle_request(
                "run tool",
                tool_call_override={"tool": "shell.exec", "arguments": {"cmd": "dir"}},
            )
            self.assertEqual(wf_bad.state, "failed")
            with self.assertRaises(ToolValidationError):
                orch.registry.execute("system.diagnostics", {"unexpected": 1})

            # Medium-risk write tool requires explicit approval
            wf_approval = orch.handle_request("Remember that I like dark mode", explicitly_approved=False)
            self.assertEqual(wf_approval.state, "awaiting_approval")
            wf_approved = orch.handle_request("Remember that I like dark mode", explicitly_approved=True)
            self.assertEqual(wf_approved.state, "completed")

            # EmergencyStop blocks tool execution immediately
            orch.pc_control.emergency_stop.trigger()
            wf_stopped = orch.handle_request("Check my available RAM")
            self.assertEqual(wf_stopped.state, "failed")
            orch.pc_control.emergency_stop.reset(authorized=True)

            # Cancellation works cleanly
            c_wf = orch.cancel_workflow(wf.workflow_id)
            self.assertTrue(c_wf.cancelled)

    def test_orchestrator_api_endpoints(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            lr._orchestrator = self._make_orchestrator(tmp)
            app = FastAPI()
            app.include_router(lr.lucus_router)
            client = TestClient(app)

            self.assertEqual(client.get("/v1/lucus/orchestrator/status").status_code, 200)
            tools = client.get("/v1/lucus/tools").json()
            self.assertGreaterEqual(len(tools), 7)
            chat = client.post("/v1/lucus/orchestrator/chat", json={"message": "Check my available RAM"})
            self.assertEqual(chat.status_code, 200)
            self.assertEqual(chat.json()["state"], "completed")
            wf_id = chat.json()["workflowId"]
            self.assertEqual(client.get(f"/v1/lucus/workflows/{wf_id}").status_code, 200)
            self.assertEqual(client.get("/v1/lucus/workflows/missing").status_code, 404)
            lr._orchestrator = None
