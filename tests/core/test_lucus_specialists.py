"""Milestone 5.8: Specialist Agents registry, delegation, safety & API tests."""

from __future__ import annotations

import tempfile
import threading
import unittest
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

from openjarvis.automation.pc_control import PCControlManager
from openjarvis.core.lucus_specialists import SpecialistRegistry, SpecialistRequest
from openjarvis.memory.lucus_memory import LucusMemoryStore
from openjarvis.server import lucus_router as lr
from openjarvis.skills.lucus_skills import SkillManager


class TestLucusSpecialists(unittest.TestCase):
    def _make_registry(self, tmp: str) -> SpecialistRegistry:
        return SpecialistRegistry(
            memory_store=LucusMemoryStore(Path(tmp) / "mem.db"),
            pc_control=PCControlManager(),
            skill_manager=SkillManager(),
        )

    def test_registration_delegation_recursive_block_disabled_and_estop(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            reg = self._make_registry(tmp)
            ids = {s.specialist_id for s in reg.list_all()}
            self.assertEqual(
                ids,
                {"research_info", "coding_dev", "memory_knowledge", "pc_operations", "task_project"},
            )

            # Successful delegation (output marked untrusted)
            res = reg.delegate("pc_operations", SpecialistRequest(query="adapters"))
            self.assertEqual(res.status, "completed")
            self.assertTrue(res.untrusted)
            self.assertIn("win32_edit", res.output)

            # Recursive delegation forbidden
            rec = reg.delegate("research_info", SpecialistRequest(query="x", delegation_depth=1))
            self.assertEqual(rec.status, "blocked")

            # Cancellation before execution
            ev = threading.Event()
            ev.set()
            canc = reg.delegate("research_info", SpecialistRequest(query="x"), cancel_event=ev)
            self.assertEqual(canc.status, "cancelled")

            # Disabled specialist never receives delegated work
            reg.set_enabled("coding_dev", False)
            dis = reg.delegate("coding_dev", SpecialistRequest(query="def foo(): pass"))
            self.assertEqual(dis.status, "disabled")

            # EmergencyStop blocks delegation immediately
            reg._control.emergency_stop.trigger()
            stopped = reg.delegate("task_project", SpecialistRequest(query="status"))
            self.assertEqual(stopped.status, "blocked")
            reg._control.emergency_stop.reset(authorized=True)

    def test_specialist_api_endpoints(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            lr._specialist_registry = self._make_registry(tmp)
            app = FastAPI()
            app.include_router(lr.lucus_router)
            client = TestClient(app)

            specs = client.get("/v1/lucus/specialists").json()
            self.assertEqual(len(specs), 5)
            self.assertEqual(client.get("/v1/lucus/specialists/research_info").status_code, 200)
            self.assertEqual(client.get("/v1/lucus/specialists/missing").status_code, 404)

            toggled = client.post("/v1/lucus/specialists/coding_dev/toggle?enabled=false").json()
            self.assertFalse(toggled["enabled"])

            deleg = client.post(
                "/v1/lucus/specialists/pc_operations/delegate",
                json={"query": "adapters"},
            ).json()
            self.assertEqual(deleg["status"], "completed")
            self.assertGreaterEqual(len(client.get("/v1/lucus/specialists/delegations").json()), 1)
            lr._specialist_registry = None

    def test_orchestrator_auto_delegates_to_specialists_and_incorporates_results(self) -> None:
        from openjarvis.core.lucus_identity import LucusIdentityStore
        from openjarvis.core.lucus_orchestrator import LucusOrchestrator
        from openjarvis.engine.primary_model import PrimaryModelStore

        with tempfile.TemporaryDirectory() as tmp:
            mem = LucusMemoryStore(Path(tmp) / "mem.db")
            ctrl = PCControlManager()
            skills = SkillManager()
            reg = SpecialistRegistry(memory_store=mem, pc_control=ctrl, skill_manager=skills)
            orch = LucusOrchestrator(
                identity_store=LucusIdentityStore(Path(tmp) / "id.json"),
                memory_store=mem,
                primary_store=PrimaryModelStore(Path(tmp) / "pm.json"),
                pc_control=ctrl,
                skill_manager=skills,
                specialist_registry=reg,
            )

            # Coding error -> coding_dev specialist auto-selected with real error hints
            wf_code = orch.handle_request("Analyze this Python SyntaxError in my script")
            self.assertEqual(wf_code.state, "completed")
            self.assertEqual([d["specialistId"] for d in wf_code.delegations], ["coding_dev"])
            self.assertIn("syntaxerror", wf_code.response.lower())

            # Disabled specialist reported honestly inside orchestrator response
            reg.set_enabled("coding_dev", False)
            wf_dis = orch.handle_request("Fix this Python NameError")
            self.assertEqual(wf_dis.delegations[0]["status"], "disabled")
            self.assertIn("disabled", wf_dis.response.lower())

            # Task query -> task_project separates pending/blocked/completed
            pid = mem.create_project("LUCUS")
            mem.create_task("Pending one", project_id=pid, status="pending")
            mem.create_task("Blocked one", project_id=pid, status="blocked")
            wf_task = orch.handle_request("What tasks are still pending?")
            self.assertEqual([d["specialistId"] for d in wf_task.delegations], ["task_project"])
            self.assertIn("Pending one", wf_task.response)
            self.assertIn("Blocked one", wf_task.response)

            # General conversation proceeds without specialist delegation
            wf_gen = orch.handle_request("Hello, how are you today?")
            self.assertEqual(wf_gen.delegations, [])

    def test_expanded_specialist_capabilities(self) -> None:
        import json

        with tempfile.TemporaryDirectory() as tmp:
            reg = self._make_registry(tmp)

            # 1. Research: multi-document comparison + date extraction
            r_doc = reg.delegate(
                "research_info",
                SpecialistRequest(
                    query="compare",
                    context={
                        "documents": [
                            {"name": "a.md", "content": "LUCUS release plan 2026-12-25 uses local inference."},
                            {"name": "b.md", "content": "Security policy 2026 enforces local inference only."},
                        ]
                    },
                ),
            )
            d_out = json.loads(r_doc.output)
            self.assertEqual(r_doc.status, "completed")
            self.assertIn("local", d_out["sharedTerms"])
            self.assertIn("2026-12-25", d_out["documents"][0]["dates"])

            # 2. Coding: AST analysis + security flags + path traversal rejection
            r_code = reg.delegate(
                "coding_dev",
                SpecialistRequest(
                    query="check",
                    context={"code": "import os\ndef run(x):\n    return eval(x)\n"},
                ),
            )
            c_out = json.loads(r_code.output)
            self.assertTrue(c_out["astAnalysis"]["validSyntax"])
            self.assertEqual(c_out["astAnalysis"]["functions"], ["run"])
            self.assertTrue(any("eval()" in f for f in c_out["astAnalysis"]["securityFlags"]))
            r_trav = reg.delegate("coding_dev", SpecialistRequest(query="read", context={"filePath": "../secret.txt"}))
            self.assertEqual(r_trav.status, "failed")

            # 3. Memory: candidate proposal without promoting to permanent memory
            r_mem = reg.delegate(
                "memory_knowledge",
                SpecialistRequest(
                    query="shortcut",
                    context={"proposedContent": "User likes Ctrl+K", "proposeCandidate": True},
                ),
            )
            m_out = json.loads(r_mem.output)
            self.assertIsNotNone(m_out["proposedCandidateId"])
            self.assertEqual(m_out["pendingCandidates"], 1)

            # 4. PC Ops: operation plan never claims executed=True
            r_pc = reg.delegate(
                "pc_operations",
                SpecialistRequest(query="type", context={"adapterId": "win32_edit", "operation": "send_text", "hwnd": 123}),
            )
            p_out = json.loads(r_pc.output)
            self.assertTrue(p_out["operationPlan"]["supported"])
            self.assertTrue(p_out["operationPlan"]["requiresApproval"])
            self.assertFalse(p_out["operationPlan"]["executed"])

            # 5. Task & Project: milestone progress + dependency-aware suggestedSequence
            pid = reg._memory.create_project("LUCUS")
            t1 = reg._memory.create_task("Base", project_id=pid, status="pending")
            reg._memory.create_task("Dependent", project_id=pid, status="pending", depends_on=[t1])
            reg._memory.create_milestone("M1", project_id=pid, status="completed", evidence="ok")
            r_task = reg.delegate("task_project", SpecialistRequest(query="status"))
            t_out = json.loads(r_task.output)
            self.assertEqual(t_out["milestoneProgress"], "1/1")
            self.assertEqual(t_out["suggestedSequence"], ["Base", "Dependent"])

    def test_m58c_pc_execution_and_repo_intelligence(self) -> None:
        import json
        from unittest.mock import MagicMock, patch

        with tempfile.TemporaryDirectory() as tmp:
            reg = self._make_registry(tmp)
            # 1. Repo intelligence: read allowed file + unified diff + AST
            sample = Path(tmp) / "app.py"
            sample.write_text("def greet():\n    return 'hi'\n", encoding="utf-8")
            r_repo = reg.delegate(
                "coding_dev",
                SpecialistRequest(
                    query="inspect",
                    context={
                        "repoRoot": tmp,
                        "filePath": "app.py",
                        "proposedContent": "def greet():\n    return 'hello'\n",
                    },
                ),
            )
            self.assertEqual(r_repo.status, "completed")
            out = json.loads(r_repo.output)
            self.assertEqual(out["fileInspection"]["lineCount"], 2)
            self.assertEqual(out["astAnalysis"]["functions"], ["greet"])
            self.assertIn("-    return 'hi'", out["proposedDiff"])
            self.assertIn("+    return 'hello'", out["proposedDiff"])

            # Sensitive file excluded
            (Path(tmp) / ".env").write_text("SECRET=1", encoding="utf-8")
            r_env = reg.delegate(
                "coding_dev",
                SpecialistRequest(query="inspect", context={"repoRoot": tmp, "filePath": ".env"}),
            )
            self.assertEqual(r_env.status, "failed")

            # 2. PC Operations: execute=True without approvalId is blocked
            r_no_app = reg.delegate(
                "pc_operations",
                SpecialistRequest(
                    query="type",
                    context={"adapterId": "win32_edit", "operation": "send_text", "hwnd": 10, "execute": True},
                ),
            )
            self.assertEqual(r_no_app.status, "blocked")

            # Execute with valid single-use scoped approval succeeds once; reuse fails
            tok = reg._control.approval_gate.issue_scoped_approval(
                actor="local-user",
                session_id="s1",
                hwnd=10,
                owner_pid=99,
                adapter_id="win32_edit",
                operation="send_text",
                params={"text": "ok"},
            )
            fake_ad = MagicMock()
            fake_ad.adapter_id = "win32_edit"
            fake_ad.supported_operations = ("send_text",)
            fake_ad.execute.return_value = MagicMock(ok=True, detail="sent 2 chars")
            with patch("openjarvis.core.lucus_specialists.AdapterRegistry.get", return_value=fake_ad):
                r_ok = reg.delegate(
                    "pc_operations",
                    SpecialistRequest(
                        query="type",
                        context={
                            "adapterId": "win32_edit",
                            "operation": "send_text",
                            "hwnd": 10,
                            "ownerPid": 99,
                            "sessionId": "s1",
                            "params": {"text": "ok"},
                            "execute": True,
                            "approvalId": tok.approval_id,
                        },
                    ),
                )
                self.assertEqual(r_ok.status, "completed")
                self.assertTrue(json.loads(r_ok.output)["operationPlan"]["executed"])
                # Reuse rejected
                r_reuse = reg.delegate(
                    "pc_operations",
                    SpecialistRequest(
                        query="type",
                        context={
                            "adapterId": "win32_edit",
                            "operation": "send_text",
                            "hwnd": 10,
                            "ownerPid": 99,
                            "sessionId": "s1",
                            "params": {"text": "ok"},
                            "execute": True,
                            "approvalId": tok.approval_id,
                        },
                    ),
                )
                self.assertEqual(r_reuse.status, "failed")
