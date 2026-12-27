"""Stage 9 tests for ProactiveIntelligenceEngine, Scheduler, Events, Suggestions,
Notifications, Quiet Hours, ResourceGuard 3 GiB reserve, EmergencyStop, and API.
"""

from __future__ import annotations

import tempfile
import time
import unittest
from datetime import datetime
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

from openjarvis.proactive.lucus_proactive import (
    ProactiveIntelligenceEngine,
    ProactiveSecurityError,
    ProactiveValidationError,
)
from openjarvis.server import lucus_router as lr


class TestStage9Proactive(unittest.TestCase):
    def test_defaults_disabled_events_dedup_retry_and_restart_persistence(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            db = Path(td) / "proactive.db"
            eng = ProactiveIntelligenceEngine(db)
            cfg = eng.get_config()
            self.assertFalse(cfg.enabled)
            self.assertEqual(cfg.profile, "disabled")

            e1 = eng.ingest_event(event_type="task_due", source="tasks", dedup_key="t1")
            e2 = eng.ingest_event(event_type="task_due", source="tasks", dedup_key="t1")
            self.assertFalse(e1["deduplicated"])
            self.assertTrue(e2["deduplicated"])

            # Bounded retry -> dead_letter after 3 failures
            for _ in range(3):
                r = eng.process_next_event(fail_simulated=True)
            self.assertEqual(r["status"], "dead_letter")
            eng.close()

            # Restart persistence
            eng2 = ProactiveIntelligenceEngine(db)
            eng2.update_config(enabled=True, profile="balanced")
            self.assertTrue(eng2.get_config().enabled)
            eng2.close()

    def test_scheduler_security_ram_reserve_and_emergency_stop(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            eng = ProactiveIntelligenceEngine(Path(td) / "sched.db")
            with self.assertRaises(ProactiveSecurityError):
                eng.create_job(owner="alice", name="evil", handler="os.system")
            with self.assertRaises(ProactiveValidationError):
                eng.create_job(owner="alice", name="too_fast", handler="task_reminder", recurrence="interval", interval_s=5)

            job = eng.create_job(owner="alice", name="Daily Task Check", handler="task_reminder", recurrence="daily", interval_s=86400)
            with self.assertRaises(ProactiveSecurityError):
                eng.get_job(job["job_id"], owner="mallory")

            # Disabled by default -> runs nothing
            self.assertEqual(eng.run_due_jobs(), [])
            eng.update_config(enabled=True)

            # EmergencyStop blocks execution
            self.assertEqual(eng.run_due_jobs(emergency_stop_triggered=True), [])

            # Low RAM (< 3 GiB) defers execution
            res_low = eng.run_due_jobs(available_bytes_override=1 * 1024**3)
            self.assertEqual(res_low[0]["status"], "deferred_low_ram")

            # Sufficient RAM (>= 3 GiB) executes cleanly
            res_ok = eng.run_due_jobs(available_bytes_override=6 * 1024**3)
            self.assertEqual(res_ok[0]["status"], "completed")
            eng.close()

    def test_notifications_quiet_hours_and_suggestions(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            eng = ProactiveIntelligenceEngine(Path(td) / "notif.db")
            # 23:00 is inside default quiet hours (22:00 - 07:00)
            q_dt = datetime(2026, 12, 26, 23, 0)
            n_norm = eng.notify(owner="alice", title="Note", message="Check tasks", source="tasks", priority="NORMAL", now_dt=q_dt)
            n_crit = eng.notify(owner="alice", title="Security", message="Alert", source="sec", priority="CRITICAL", now_dt=q_dt)
            self.assertEqual(n_norm["status"], "queued_quiet_hours")
            self.assertEqual(n_crit["status"], "unread")

            eng.update_notification(n_crit["notificationId"], "snooze", owner="alice")
            s = eng.create_suggestion(owner="alice", title="Review PR", explanation="Open PR", source="github", requires_approval=True)
            act = eng.act_on_suggestion(s["suggestionId"], "accept", owner="alice")
            self.assertEqual(act["status"], "accepted")
            self.assertTrue(act["requiresApproval"])
            eng.close()

    def test_stage9_api_endpoints(self) -> None:
        app = FastAPI()
        app.include_router(lr.lucus_router)
        client = TestClient(app)

        old_eng = lr._proactive_engine_instance
        with tempfile.TemporaryDirectory() as td:
            lr._proactive_engine_instance = ProactiveIntelligenceEngine(Path(td) / "api.db")
            try:
                self.assertEqual(client.get("/v1/lucus/proactive/status").status_code, 200)
                r_cfg = client.post("/v1/lucus/proactive/config", json={"enabled": True, "profile": "balanced"})
                self.assertEqual(r_cfg.status_code, 200)
                self.assertTrue(r_cfg.json()["enabled"])

                # Arbitrary handler rejected (403)
                self.assertEqual(
                    client.post(
                        "/v1/lucus/proactive/jobs",
                        headers={"X-OpenJarvis-Actor": "alice"},
                        json={"name": "bad", "handler": "eval"},
                    ).status_code,
                    403,
                )
                r_job = client.post(
                    "/v1/lucus/proactive/jobs",
                    headers={"X-OpenJarvis-Actor": "alice"},
                    json={"name": "Check", "handler": "task_reminder"},
                )
                self.assertEqual(r_job.status_code, 200)
                jid = r_job.json()["job_id"]
                self.assertEqual(
                    client.post(f"/v1/lucus/proactive/jobs/{jid}/status?status=paused", headers={"X-OpenJarvis-Actor": "mallory"}).status_code,
                    403,
                )
                self.assertEqual(
                    client.post(f"/v1/lucus/proactive/jobs/{jid}/status?status=paused", headers={"X-OpenJarvis-Actor": "alice"}).status_code,
                    200,
                )
            finally:
                lr._proactive_engine_instance.close()
                lr._proactive_engine_instance = old_eng

    def test_background_worker_and_memory_integration(self) -> None:
        from openjarvis.memory.lucus_memory import LucusMemoryStore

        with tempfile.TemporaryDirectory() as td:
            mem = LucusMemoryStore(Path(td) / "mem.db")
            pid = mem.create_project("Alpha", description="Stage 9 project")
            mem.create_task("Ship Stage 9", project_id=pid, priority="high", status="pending")

            eng = ProactiveIntelligenceEngine(Path(td) / "worker.db", memory_store=mem)
            eng.update_config(enabled=True, profile="balanced")
            eng.create_job(
                owner="alice",
                name="Pending Task Scan",
                handler="task_reminder",
                recurrence="once",
                interval_s=60,
            )
            eng.start_worker(tick_s=0.05)
            try:
                deadline = time.time() + 2.5
                while time.time() < deadline:
                    if eng.list_suggestions(owner="alice"):
                        break
                    time.sleep(0.05)
                suggs = eng.list_suggestions(owner="alice")
                notifs = eng.list_notifications(owner="alice")
                self.assertTrue(any("Ship Stage 9" in s["title"] for s in suggs))
                self.assertTrue(any("Ship Stage 9" in n["message"] for n in notifs))
            finally:
                eng.stop_worker(timeout_s=2.0)
                self.assertFalse(eng._worker_thread is not None and eng._worker_thread.is_alive())
                eng.close()

    def test_connector_check_and_revocation(self) -> None:
        from openjarvis.connectors.lucus_connectors import ConnectorEcosystemManager

        def _fake_http(method: str, url: str, headers: dict) -> object:
            return [{"full_name": "alice/lucus"}]

        with tempfile.TemporaryDirectory() as td:
            cm = ConnectorEcosystemManager(
                store_path=Path(td) / "connectors.json",
                vault_dir=Path(td) / "vault",
            )
            acc = cm.connect_account(
                provider_id="github",
                owner="alice",
                label="work",
                account_identity="alice@example.com",
                auth_method="api_token",
                secret="ghp_test_secret_123",
            )
            cm.configure_permissions(
                acc.account_id,
                actor="alice",
                permissions=["read"],
                enabled_tools=["list_repos"],
            )

            eng = ProactiveIntelligenceEngine(Path(td) / "conn_proactive.db", connector_manager=cm)
            try:
                eng.update_config(enabled=True, profile="balanced", allow_connector_checks=True)
                eng.create_job(
                    owner="alice",
                    name="GitHub Check",
                    handler="connector_check",
                    recurrence="once",
                    interval_s=60,
                    params={"account_id": acc.account_id, "tool": "list_repos", "tool_params": {"per_page": 2}},
                )
                res = eng.run_due_jobs(available_bytes_override=6 * 1024**3, http_client=_fake_http)
                self.assertEqual(res[0]["status"], "completed")
                self.assertTrue(eng.list_notifications(owner="alice"))

                # Revoke account -> subsequent connector_check must fail cleanly
                cm.revoke_account(acc.account_id, actor="alice")
                eng.create_job(
                    owner="alice",
                    name="GitHub Check After Revoke",
                    handler="connector_check",
                    recurrence="once",
                    interval_s=60,
                    params={"account_id": acc.account_id, "tool": "list_repos", "tool_params": {}},
                )
                res2 = eng.run_due_jobs(available_bytes_override=6 * 1024**3, http_client=_fake_http)
                self.assertEqual(res2[0]["status"], "failed")
            finally:
                eng.close()

    def test_fastapi_app_startup_and_shutdown_lifecycle(self) -> None:
        import sys
        import types
        from unittest import mock

        injected = {}
        for mod_name in ("tomlkit",):
            if mod_name not in sys.modules:
                try:
                    __import__(mod_name)
                except ImportError:
                    stub = types.ModuleType(mod_name)
                    stub.parse = lambda s: {}  # type: ignore[attr-defined]
                    stub.dumps = lambda d: ""  # type: ignore[attr-defined]
                    sys.modules[mod_name] = stub
                    injected[mod_name] = stub

        from openjarvis.server.app import create_app

        old_eng = lr._proactive_engine_instance
        lr._proactive_engine_instance = None
        try:
            with tempfile.TemporaryDirectory() as td:
                with mock.patch.dict("os.environ", {"OPENJARVIS_DATA_DIR": td}):
                    app = create_app(engine=mock.MagicMock(), model="qwen3:1.7b")
                    with TestClient(app) as client:
                        st = client.get("/v1/lucus/proactive/status").json()
                        self.assertTrue(st["workerRunning"])
                        self.assertEqual(st["workerThreadName"], "lucus-proactive-worker")
                        t1 = lr._proactive_engine_instance._worker_thread
                        # Repeated start_worker() must not spawn duplicate threads
                        lr._proactive_engine_instance.start_worker()
                        t2 = lr._proactive_engine_instance._worker_thread
                        self.assertIs(t1, t2)
                    # After TestClient exit (FastAPI shutdown), worker must be stopped
                    self.assertIsNone(lr._proactive_engine_instance._worker_thread)
        finally:
            if lr._proactive_engine_instance is not None:
                lr._proactive_engine_instance.close()
            lr._proactive_engine_instance = old_eng
            for k in injected:
                sys.modules.pop(k, None)

    def test_scheduler_e2e_without_manual_run_due_and_pause_resume_restart(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            db = Path(td) / "e2e_sched.db"
            eng = ProactiveIntelligenceEngine(db)
            eng.update_config(enabled=True, profile="balanced")
            eng.start_worker(tick_s=0.05)
            try:
                job = eng.create_job(
                    owner="alice",
                    name="Auto E2E Reminder",
                    handler="resource_check",
                    recurrence="once",
                    interval_s=60,
                )
                deadline = time.time() + 2.5
                while time.time() < deadline:
                    if eng.list_history(owner="alice"):
                        break
                    time.sleep(0.05)
                hist = eng.list_history(owner="alice")
                self.assertEqual(len(hist), 1)
                self.assertEqual(hist[0]["job_id"], job["job_id"])
                self.assertEqual(hist[0]["status"], "completed")
            finally:
                eng.close()

            # Restart on same DB, pause -> no execution, resume -> executes
            eng2 = ProactiveIntelligenceEngine(db)
            eng2.update_config(paused=True)
            eng2.create_job(owner="alice", name="Paused Check", handler="resource_check", recurrence="once", interval_s=60)
            eng2.start_worker(tick_s=0.05)
            try:
                time.sleep(0.25)
                self.assertEqual(len(eng2.list_history(owner="alice")), 1)
                eng2.update_config(paused=False)
                deadline = time.time() + 2.5
                while time.time() < deadline:
                    if len(eng2.list_history(owner="alice")) >= 2:
                        break
                    time.sleep(0.05)
                self.assertEqual(len(eng2.list_history(owner="alice")), 2)
            finally:
                eng2.close()

    def test_real_event_producers_and_dismissed_suppression(self) -> None:
        from openjarvis.memory.lucus_memory import LucusMemoryStore

        app = FastAPI()
        app.include_router(lr.lucus_router)
        client = TestClient(app)

        old_eng = lr._proactive_engine_instance
        old_mem = lr._memory_store
        try:
            with tempfile.TemporaryDirectory() as td:
                mem = LucusMemoryStore(Path(td) / "mem.db")
                eng = ProactiveIntelligenceEngine(Path(td) / "pe.db", memory_store=mem)
                try:
                    eng.update_config(enabled=True, profile="balanced")
                    lr._memory_store = mem
                    lr._proactive_engine_instance = eng

                    # 1. Real task creation -> emits task_created -> consumed into suggestion
                    r_task = client.post("/v1/lucus/tasks", json={"title": "Urgent Audit", "priority": "high"})
                    self.assertEqual(r_task.status_code, 200)
                    tid = r_task.json()["id"]
                    ev_res = eng.process_next_event()
                    self.assertEqual(ev_res["eventType"], "task_created")
                    suggs = eng.list_suggestions(owner="local-user")
                    self.assertTrue(any("Urgent Audit" in s["title"] and s["source"] == "lucus_memory:tasks" for s in suggs))

                    # 2. Dismissing suggestion prevents immediate regeneration
                    sid = suggs[0]["suggestion_id"]
                    eng.act_on_suggestion(sid, "dismiss", owner="local-user")
                    dup = eng.create_suggestion(
                        owner="local-user",
                        title="Dup",
                        explanation="Dup",
                        source="lucus_memory:tasks",
                        dedup_key=f"task_sug_{tid}",
                    )
                    self.assertTrue(dup["deduplicated"])
                    self.assertEqual(dup["status"], "dismissed")

                    # 3. Completing task via API emits task_completed
                    r_done = client.post(f"/v1/lucus/tasks/{tid}/status", json={"status": "completed", "verified_completed": True})
                    self.assertEqual(r_done.status_code, 200)
                    ev_done = eng.process_next_event()
                    self.assertEqual(ev_done["eventType"], "task_completed")
                    self.assertEqual(client.get("/v1/lucus/proactive/events").status_code, 200)
                    self.assertEqual(client.get("/v1/lucus/proactive/history").status_code, 200)
                finally:
                    eng.close()
        finally:
            lr._proactive_engine_instance = old_eng
            lr._memory_store = old_mem

    def test_emergency_stop_inflight_and_failure_edge_cases(self) -> None:
        from openjarvis.automation.pc_control import PCControlManager
        from openjarvis.connectors.lucus_connectors import ConnectorEcosystemManager

        with tempfile.TemporaryDirectory() as td:
            pc = PCControlManager()
            cm = ConnectorEcosystemManager(store_path=Path(td) / "c.json", vault_dir=Path(td) / "v")
            acc = cm.connect_account(
                provider_id="github",
                owner="alice",
                label="w",
                account_identity="a@b.c",
                auth_method="api_token",
                secret="ghp_supersecret1234567890",
            )
            cm.configure_permissions(acc.account_id, actor="alice", permissions=["read"], enabled_tools=["list_repos"])

            eng = ProactiveIntelligenceEngine(
                Path(td) / "estop.db",
                max_events=2,
                connector_manager=cm,
                pc_control=pc,
            )
            try:
                eng.update_config(enabled=True, profile="balanced", allow_connector_checks=True)

                def _trigger_estop_mid_call(method: str, url: str, headers: dict) -> object:
                    pc.emergency_stop.trigger()
                    return [{"full_name": "alice/lucus"}]

                eng.create_job(
                    owner="alice",
                    name="Inflight Connector",
                    handler="connector_check",
                    recurrence="once",
                    interval_s=60,
                    params={"account_id": acc.account_id, "tool": "list_repos"},
                )
                eng.create_job(
                    owner="alice",
                    name="Queued Second Job",
                    handler="resource_check",
                    recurrence="once",
                    interval_s=60,
                )
                outcomes = eng.run_due_jobs(available_bytes_override=6 * 1024**3, http_client=_trigger_estop_mid_call)
                self.assertEqual(outcomes[0]["status"], "completed_before_stop")
                self.assertEqual(outcomes[1]["status"], "cancelled_emergency_stop")

                # Secret redaction & prompt-injection sanitization
                ntf = eng.notify(
                    owner="alice",
                    title="Alert\r\nInject",
                    message="Leak ghp_supersecret1234567890 or Bearer abcdefgh12345",
                    source="connector:github",
                )
                n_row = [n for n in eng.list_notifications(owner="alice") if n["notification_id"] == ntf["notificationId"]][0]
                self.assertNotIn("ghp_supersecret", n_row["message"])
                self.assertNotIn("abcdefgh12345", n_row["message"])
                self.assertIn("[REDACTED]", n_row["message"])
                self.assertNotIn("\n", n_row["title"])

                # Queue full & expiration
                eng.ingest_event(event_type="e1", source="s", ttl_s=0.01)
                eng.ingest_event(event_type="e2", source="s")
                with self.assertRaises(ProactiveValidationError):
                    eng.ingest_event(event_type="e3", source="s")
                time.sleep(0.02)
                pc.emergency_stop.reset()
                exp = eng.process_next_event()
                self.assertEqual(exp["status"], "expired")
            finally:
                eng.close()


if __name__ == "__main__":
    unittest.main()
