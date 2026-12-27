"""Milestone 5.7: Persistent conversation history, context budget & isolation tests."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

from openjarvis.automation.pc_control import PCControlManager
from openjarvis.core.lucus_conversations import ContextManager, LucusConversationStore
from openjarvis.core.lucus_identity import LucusIdentityStore
from openjarvis.core.lucus_orchestrator import LucusOrchestrator
from openjarvis.engine.primary_model import PrimaryModelStore
from openjarvis.memory.lucus_memory import LucusMemoryStore
from openjarvis.server import lucus_router as lr
from openjarvis.skills.lucus_skills import SkillManager


class TestLucusConversationsAndContext(unittest.TestCase):
    def test_persistence_isolation_pagination_search_summaries_and_memory_safety(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "mem.db"
            mem = LucusMemoryStore(db)
            mem_id = mem.add("Permanent user fact", category="user_preference")
            conv_store = LucusConversationStore(mem)

            c1 = conv_store.create_conversation("Project Alpha", model_id="Qwen3-1.7B-Q4_K_M.gguf")
            c2 = conv_store.create_conversation("Project Beta", model_id="Qwen3-1.7B-Q4_K_M.gguf")

            m1 = conv_store.add_message(c1["id"], "user", "First alpha message")
            m2 = conv_store.add_message(c1["id"], "assistant", "Alpha reply", incomplete=False)
            conv_store.add_message(c1["id"], "user", "Second alpha message")
            conv_store.add_message(c2["id"], "user", "Secret beta message")

            # Restart persistence
            reopened = LucusConversationStore(LucusMemoryStore(db))
            page1 = reopened.get_messages(c1["id"], limit=2, offset=0)
            page2 = reopened.get_messages(c1["id"], limit=2, offset=2)
            self.assertEqual(len(page1), 2)
            self.assertEqual(len(page2), 1)
            self.assertEqual(page1[0]["content"], "First alpha message")

            # Isolation & search
            hits = reopened.search_conversations("beta")
            self.assertEqual([h["id"] for h in hits], [c2["id"]])

            # Rename, archive, summary
            self.assertTrue(reopened.update_conversation(c1["id"], title="Alpha Renamed", status="archived"))
            self.assertEqual(len(reopened.list_conversations(include_archived=False)), 1)
            sid = reopened.save_summary(c1["id"], "Discussed alpha goals.", from_message_id=m1, to_message_id=m2)
            sums = reopened.list_summaries(c1["id"])
            self.assertTrue(sums[0]["derivedUntrusted"])
            self.assertTrue(reopened.delete_summary(sid))

            # Deleting conversation NEVER deletes permanent memories!
            self.assertTrue(reopened.delete_conversation(c1["id"]))
            self.assertIsNotNone(LucusMemoryStore(db).get(mem_id))

    def test_context_manager_budget_priority_and_latest_message_preserved(self) -> None:
        cm = ContextManager(ctx_size=512, response_reserve_tokens=128)
        self.assertEqual(cm.prompt_budget_tokens, 384)
        history = [{"role": "user", "content": f"old message {i} " * 40} for i in range(10)]
        assembled = cm.assemble(
            system_security_prompt="SECURITY FIRST",
            identity_prompt="Name: LUCUS",
            user_message="LATEST QUESTION",
            memory_context="<memory_context>- fact</memory_context>",
            summary_text="Earlier summary.",
            recent_messages=history,
        )
        self.assertEqual(assembled["messages"][0]["content"], "SECURITY FIRST")
        self.assertEqual(assembled["messages"][-1]["content"], "LATEST QUESTION")
        self.assertGreater(assembled["truncatedHistoryCount"], 0)
        self.assertLessEqual(assembled["estimatedTokens"], cm.prompt_budget_tokens)

    def test_conversation_api_and_orchestrator_integration(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            mem = LucusMemoryStore(Path(tmp) / "mem.db")
            lr._memory_store = mem
            lr._conversation_store = LucusConversationStore(mem)
            lr._orchestrator = LucusOrchestrator(
                identity_store=LucusIdentityStore(Path(tmp) / "id.json"),
                memory_store=mem,
                primary_store=PrimaryModelStore(Path(tmp) / "pm.json"),
                pc_control=PCControlManager(),
                skill_manager=SkillManager(),
            )
            app = FastAPI()
            app.include_router(lr.lucus_router)
            client = TestClient(app)

            self.assertEqual(client.get("/v1/lucus/context/status").json()["ctxSize"], 1024)
            cid = client.post("/v1/lucus/conversations", json={"title": "RAM Check"}).json()["id"]
            r_chat = client.post(
                "/v1/lucus/orchestrator/chat",
                json={"message": "Check my available RAM", "conversation_id": cid},
            )
            self.assertEqual(r_chat.status_code, 200)
            self.assertEqual(r_chat.json()["conversationId"], cid)

            detail = client.get(f"/v1/lucus/conversations/{cid}").json()
            self.assertEqual(len(detail["messages"]), 2)
            self.assertEqual(detail["messages"][0]["role"], "user")
            self.assertEqual(detail["messages"][1]["role"], "assistant")

            self.assertEqual(client.get("/v1/lucus/conversations/search?q=RAM").status_code, 200)
            self.assertEqual(client.get("/v1/lucus/conversations/nonexistent").status_code, 404)

            # Verify ContextManager is actually invoked through LucusOrchestrator.build_context_bundle
            bundle = lr._orchestrator.build_context_bundle("Follow up question", conversation_id=cid)
            msgs = bundle["assembledContext"]["messages"]
            self.assertIn("System & Security Policy", msgs[0]["content"])
            self.assertIn("Identity & Style Preferences", msgs[1]["content"])
            self.assertEqual(msgs[-1]["content"], "Follow up question")
            self.assertLessEqual(
                bundle["assembledContext"]["estimatedTokens"],
                bundle["assembledContext"]["promptBudgetTokens"],
            )
            lr._memory_store = None
            lr._conversation_store = None
            lr._orchestrator = None
