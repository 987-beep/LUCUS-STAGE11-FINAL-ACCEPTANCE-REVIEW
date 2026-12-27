"""Milestone 5.5: Advanced persistent memory v2 migration, projects/tasks, and security tests."""

from __future__ import annotations

import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

from openjarvis.memory.lucus_memory import (
    DuplicateMemoryError,
    LucusMemoryStore,
    MemorySecurityError,
    format_memory_context,
)
from openjarvis.server import lucus_router as lr


class TestAdvancedMemoryV2(unittest.TestCase):
    def test_v1_to_v2_migration_preserves_rows_and_creates_backup(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "mem.db"
            # Create a realistic v1 database with one existing memory
            with closing(sqlite3.connect(str(db))) as conn:
                conn.execute("CREATE TABLE schema_version (version INTEGER NOT NULL)")
                conn.execute("INSERT INTO schema_version (version) VALUES (1)")
                conn.execute(
                    "CREATE TABLE memories (id INTEGER PRIMARY KEY AUTOINCREMENT, "
                    "content TEXT NOT NULL, provenance TEXT NOT NULL, "
                    "created_at TEXT NOT NULL, updated_at TEXT NOT NULL)"
                )
                conn.execute(
                    "CREATE VIRTUAL TABLE memories_fts USING fts5(content, content='memories', content_rowid='id')"
                )
                conn.execute(
                    "INSERT INTO memories (content, provenance, created_at, updated_at) "
                    "VALUES ('User uses Windows 10', 'user_explicit', '2026-01-01', '2026-01-01')"
                )
                conn.execute("INSERT INTO memories_fts(rowid, content) VALUES (1, 'User uses Windows 10')")
                conn.commit()

            store = LucusMemoryStore(db)
            self.assertTrue(db.with_suffix(".bak").exists())
            self.assertEqual(store.integrity_check(), "ok")
            rows = store.inspect_all()
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0].content, "User uses Windows 10")
            self.assertEqual(rows[0].category, "general_fact")
            self.assertEqual(rows[0].status, "active")

    def test_categories_duplicates_archive_projects_tasks_isolation_and_security(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = LucusMemoryStore(Path(tmp) / "mem.db")
            p1 = store.create_project("LUCUS", description="Local AI assistant")
            p2 = store.create_project("Garden", description="Home garden")

            m1 = store.add(
                "Prefer concise Hindi replies",
                category="user_preference",
                title="Language",
                project_id=p1,
                importance=5,
            )
            store.add(
                "Tomatoes need sun",
                category="general_fact",
                project_id=p2,
            )
            # Duplicate rejected
            with self.assertRaises(DuplicateMemoryError):
                store.add("Prefer concise Hindi replies", category="user_preference", project_id=p1)

            # Secret rejected
            with self.assertRaises(MemorySecurityError):
                store.add("token ghp_1234567890abcdefghij", category="general_fact")

            # Project isolation + SQL injection safety
            res_p1 = store.search_relevant("sun", project_id=p1)
            self.assertTrue(all(r.project_id == p1 for r in res_p1))
            store.search_relevant("x' OR '1'='1", project_id=p1)

            # Archive hides from active retrieval; restore brings back
            self.assertTrue(store.archive(m1))
            self.assertEqual(len(store.inspect_all(project_id=p1)), 0)
            self.assertTrue(store.restore(m1))
            self.assertEqual(len(store.inspect_all(project_id=p1)), 1)

            # Context size cap
            ctx = format_memory_context(store.inspect_all(include_archived=True), max_chars=40)
            self.assertIn("<memory_context>", ctx)

            # Tasks never auto-verify completion
            t1 = store.create_task("Implement memory v2", project_id=p1, priority="high")
            store.update_task_status(t1, "completed", verified_completed=False)
            self.assertFalse(store.list_tasks(project_id=p1)[0]["verifiedCompleted"])
            store.update_task_status(t1, "completed", verified_completed=True)
            self.assertTrue(store.list_tasks(project_id=p1)[0]["verifiedCompleted"])

            # Milestones & candidate review
            store.create_milestone("M5.5", project_id=p1, status="completed", evidence="tests passed")
            self.assertEqual(len(store.list_milestones(project_id=p1)), 1)
            c1 = store.add_candidate("User likes keyboard shortcuts", category="user_preference", project_id=p1)
            promoted_id = store.review_candidate(c1, approve=True)
            self.assertIsNotNone(promoted_id)
            self.assertEqual(len(store.list_candidates(status="pending")), 0)

    def test_v2_memory_projects_and_tasks_api(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            lr._memory_store = LucusMemoryStore(Path(tmp) / "mem.db")
            app = FastAPI()
            app.include_router(lr.lucus_router)
            client = TestClient(app)

            self.assertEqual(client.get("/v1/lucus/memory/integrity").json()["integrity"], "ok")
            pid = client.post("/v1/lucus/projects", json={"name": "LUCUS"}).json()["id"]
            tid = client.post("/v1/lucus/tasks", json={"title": "Test", "project_id": pid}).json()["id"]
            self.assertEqual(len(client.get(f"/v1/lucus/tasks?project_id={pid}").json()), 1)
            self.assertTrue(client.post(f"/v1/lucus/tasks/{tid}/status", json={"status": "in_progress"}).json()["updated"])
            mid = client.post("/v1/lucus/memory", json={"content": "Remember local-only"}).json()["id"]
            self.assertTrue(client.post(f"/v1/lucus/memory/{mid}/archive").json()["archived"])
            self.assertTrue(client.post(f"/v1/lucus/memory/{mid}/restore").json()["restored"])
            self.assertEqual(client.get(f"/v1/lucus/memory/detail/{mid}").status_code, 200)
            self.assertEqual(client.get("/v1/lucus/memory/detail/99999").status_code, 404)

            # Dependency cycle detection (self + 2-node cycle)
            tid2 = client.post("/v1/lucus/tasks", json={"title": "T2", "project_id": pid, "depends_on": [tid]}).json()["id"]
            self.assertEqual(client.put(f"/v1/lucus/tasks/{tid}", json={"depends_on": [tid]}).status_code, 400)
            self.assertEqual(client.put(f"/v1/lucus/tasks/{tid}", json={"depends_on": [tid2]}).status_code, 400)

            # Project & milestone update
            self.assertTrue(client.put(f"/v1/lucus/projects/{pid}", json={"status": "paused"}).json()["updated"])
            ms_id = client.post("/v1/lucus/milestones", json={"name": "M5.5A", "project_id": pid}).json()["id"]
            self.assertTrue(client.put(f"/v1/lucus/milestones/{ms_id}", json={"status": "completed", "evidence": "ok"}).json()["updated"])

            # Export bundle, reject secret import without touching DB, valid import
            bundle = client.get("/v1/lucus/memory/export/bundle").json()
            self.assertIn("memories", bundle)
            self.assertIn("projects", bundle)
            self.assertEqual(
                client.post("/v1/lucus/memory/import", json={"memories": [{"content": "bad sk-1234567890abcdef1234"}]}).status_code,
                400,
            )
            imp = client.post(
                "/v1/lucus/memory/import",
                json={"memories": [{"content": "Imported durable fact", "category": "general_fact"}]},
            )
            self.assertEqual(imp.status_code, 200)
            self.assertEqual(imp.json()["imported"], 1)

            # Backup verify & explicit confirm required for restore
            self.assertEqual(client.post("/v1/lucus/memory/backup/restore").status_code, 400)
            lr._memory_store.backup_to(Path(tmp) / "mem.bak")
            self.assertTrue(client.post("/v1/lucus/memory/backup/verify").json()["ok"])
            self.assertTrue(client.post("/v1/lucus/memory/backup/restore?confirm=true").json()["restored"])
            lr._memory_store = None
