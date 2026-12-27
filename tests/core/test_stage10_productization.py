"""Stage 10.2 & 10.4 tests: Deterministic Model Fallback, Unified SQLite Backup/Restore,
Redacted Diagnostics Export, and Companion Preferences API.
"""

from __future__ import annotations

import asyncio
import json
import sqlite3
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from fastapi import FastAPI
from fastapi.testclient import TestClient

from openjarvis.core.lucus_backup_diagnostics import (
    BackupError,
    BackupValidationError,
    LucusBackupService,
    LucusDiagnosticsService,
)
from openjarvis.engine.lifecycle import InsufficientMemoryError, ModelLifecycleManager
from openjarvis.engine.primary_model import PrimaryModelConfig, PrimaryModelError, PrimaryModelStore
from openjarvis.memory.lucus_memory import LucusMemoryStore
from openjarvis.proactive.lucus_proactive import ProactiveIntelligenceEngine
from openjarvis.server import lucus_router as lr


def _fake_gguf_header(arch: str = "qwen3") -> bytes:
    # Minimal valid GGUF v3 header with general.architecture string KV
    import struct

    key = b"general.architecture"
    val = arch.encode("utf-8")
    buf = bytearray()
    buf += b"GGUF"
    buf += struct.pack("<I", 3)      # version 3
    buf += struct.pack("<Q", 0)      # tensor_count = 0
    buf += struct.pack("<Q", 1)      # kv_count = 1
    buf += struct.pack("<Q", len(key)) + key
    buf += struct.pack("<I", 8)      # GGUF_TYPE_STRING = 8
    buf += struct.pack("<Q", len(val)) + val
    return bytes(buf)


class TestStage10Productization(unittest.TestCase):
    def test_model_fallback_policy_selection_failure_ram_and_shutdown(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            p_model = td_path / "primary.gguf"
            f_model = td_path / "fallback.gguf"
            p_model.write_bytes(_fake_gguf_header("qwen3") + b"\x00" * (4 * 1024 * 1024))
            f_model.write_bytes(_fake_gguf_header("qwen3") + b"\x00" * (1 * 1024 * 1024))

            store = PrimaryModelStore(td_path / "primary_model.json")
            store.save(
                PrimaryModelConfig(
                    model_id="primary.gguf",
                    model_path=str(p_model),
                    fallback_model_id="fallback.gguf",
                    fallback_model_path=str(f_model),
                    fallback_enabled=True,
                )
            )
            lm = ModelLifecycleManager()

            async def _noop_load(_m: str) -> None:
                return None

            async def _noop_unload(_m: str) -> None:
                return None

            # 1. Primary succeeds under ample RAM
            res = asyncio.run(
                store.activate_with_fallback(
                    lm,
                    available_bytes_override=8 * 1024**3,
                    load_fn=_noop_load,
                    unload_fn=_noop_unload,
                )
            )
            self.assertEqual(res["selectedModel"], "primary.gguf")
            self.assertEqual(res["status"], "PRIMARY_ACTIVE")
            self.assertFalse(res["fallbackUsed"])

            # 2. Unload active model, then primary load fails -> deterministic fallback activates
            asyncio.run(lm.unload_active_model(unload_fn=_noop_unload))

            async def _fail_primary(m: str) -> None:
                if m == "primary.gguf":
                    raise RuntimeError("simulated primary crash")

            res2 = asyncio.run(
                store.activate_with_fallback(
                    lm,
                    available_bytes_override=8 * 1024**3,
                    load_fn=_fail_primary,
                    unload_fn=_noop_unload,
                )
            )
            self.assertEqual(res2["selectedModel"], "fallback.gguf")
            self.assertEqual(res2["status"], "FALLBACK_ACTIVE")
            self.assertTrue(res2["fallbackUsed"])

            # 3. Missing runtime -> fails cleanly
            with self.assertRaises(PrimaryModelError):
                asyncio.run(store.activate_with_fallback(lm, runtime_available=False))
            self.assertEqual(store.load().selection_status, "UNAVAILABLE")

            # 4. Shutdown event -> aborts cleanly
            ev = threading.Event()
            ev.set()
            with self.assertRaises(PrimaryModelError):
                asyncio.run(store.activate_with_fallback(lm, shutdown_event=ev))

            # 5. Insufficient RAM -> rejects with InsufficientMemoryError
            with self.assertRaises(InsufficientMemoryError):
                asyncio.run(
                    store.activate_with_fallback(
                        lm,
                        available_bytes_override=1 * 1024**3,
                        load_fn=_noop_load,
                        unload_fn=_noop_unload,
                    )
                )
            self.assertEqual(store.load().selection_status, "INSUFFICIENT_MEMORY")

            # 6. Fallback disabled + primary missing -> NO_SAFE_FALLBACK
            p_model.unlink()
            store.update_policy(fallback_enabled=False)
            with self.assertRaises(PrimaryModelError):
                asyncio.run(
                    store.activate_with_fallback(
                        lm,
                        available_bytes_override=8 * 1024**3,
                        load_fn=_noop_load,
                        unload_fn=_noop_unload,
                    )
                )
            self.assertEqual(store.load().selection_status, "NO_SAFE_FALLBACK")

            # 7. Recovery after failed activation + concurrent activation requests
            p_model.write_bytes(_fake_gguf_header("qwen3") + b"\x00" * (2 * 1024 * 1024))
            store.update_policy(fallback_enabled=True)

            async def _concurrent_runs() -> list[dict]:
                return await asyncio.gather(
                    store.activate_with_fallback(lm, available_bytes_override=8 * 1024**3, load_fn=_noop_load, unload_fn=_noop_unload),
                    store.activate_with_fallback(lm, available_bytes_override=8 * 1024**3, load_fn=_noop_load, unload_fn=_noop_unload),
                )

            conc_res = asyncio.run(_concurrent_runs())
            self.assertEqual(conc_res[0]["status"], "PRIMARY_ACTIVE")
            self.assertEqual(conc_res[1]["status"], "PRIMARY_ACTIVE")
            self.assertIsNone(store.load().last_failure_reason)

    def test_unified_sqlite_backup_validate_restore_and_rollback(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            data_dir = Path(td)
            mem = LucusMemoryStore(data_dir / "lucus_memory.db")
            mem.add("Original memory row", provenance="user_explicit")
            pro = ProactiveIntelligenceEngine(data_dir / "lucus_proactive.db")
            try:
                pro.update_config(enabled=True, profile="balanced")
                (data_dir / "lucus_identity.json").write_text('{"name":"LUCUS"}', encoding="utf-8")

                svc = LucusBackupService(data_dir)
                est = svc.estimate_storage_bytes()
                self.assertGreater(est["requiredBytes"], 0)

                with self.assertRaises(BackupError):
                    svc.create_backup(free_bytes_override=100)

                manifest = svc.create_backup(label="test")
                bid = manifest["backupId"]
                self.assertTrue(manifest["complete"])
                self.assertFalse(manifest["containsSecrets"])

                val = svc.validate_backup(bid)
                self.assertTrue(val["valid"])
                self.assertIn("lucus_memory.db", val["willRestore"])

                # Tamper checksum -> validate rejects
                bfile = svc.backup_root / bid / "lucus_identity.json"
                bfile.write_text('{"name":"TAMPERED"}', encoding="utf-8")
                with self.assertRaises(BackupValidationError):
                    svc.validate_backup(bid)

                # Create clean second backup, mutate live DB, then restore
                manifest2 = svc.create_backup(label="clean")
                bid2 = manifest2["backupId"]
                mem.add("After backup row", provenance="user_explicit")
                self.assertEqual(len(mem.export_all()), 2)

                with self.assertRaises(BackupValidationError):
                    svc.restore_backup(bid2, confirm=False)

                pro.close()
                # Simulated interrupted restore -> rolls back to pre_restore
                with self.assertRaises(BackupError):
                    svc.restore_backup(bid2, confirm=True, simulate_failure_after_first=True)
                self.assertEqual(len(mem.export_all()), 2)

                # Real restore succeeds
                res = svc.restore_backup(bid2, confirm=True)
                self.assertTrue(res["restored"])
                self.assertEqual(len(mem.export_all()), 1)

                # Incompatible future schema version rejected
                future_db = data_dir / "lucus_memory.db"
                b_fut = svc.create_backup(label="future")
                fid = b_fut["backupId"]
                import sqlite3 as _sq
                from contextlib import closing as _closing
                f_db_path = svc.backup_root / fid / "lucus_memory.db"
                with _closing(_sq.connect(str(f_db_path))) as fc:
                    fc.execute("CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT)")
                    fc.execute("INSERT OR REPLACE INTO meta(key, value) VALUES ('schema_version', '999')")
                    fc.commit()
                # Update manifest sha256 so schema check is reached
                import hashlib as _hl
                mpath = svc.backup_root / fid / "manifest.json"
                mdata = json.loads(mpath.read_text(encoding="utf-8"))
                for fentry in mdata["files"]:
                    if fentry["name"] == "lucus_memory.db":
                        fentry["sha256"] = _hl.sha256(f_db_path.read_bytes()).hexdigest()
                mpath.write_text(json.dumps(mdata, indent=2), encoding="utf-8")
                with self.assertRaises(BackupValidationError):
                    svc.validate_backup(fid)

                with self.assertRaises(BackupValidationError):
                    svc.delete_backup(bid2, confirm=False)
                self.assertTrue(svc.delete_backup(bid2, confirm=True)["deleted"])
            finally:
                pro.close()

    def test_diagnostics_redaction_and_stage10_api_routes(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            data_dir = Path(td)
            diag = LucusDiagnosticsService(data_dir)
            pkg = diag.build_package(
                model_info={
                    "selectionStatus": "PRIMARY_ACTIVE",
                    "lastFailureReason": "Bearer FAKE_BEARER_SECRET_123 and FAKE_ACCESS_TOKEN_12345",
                },
                connector_accounts=[
                    {
                        "providerId": "github",
                        "state": "connected",
                        "enabledTools": ["list_repos"],
                        "token": "FAKE_REFRESH_TOKEN_67890",
                    }
                ],
                recent_errors=[
                    "FAKE_API_KEY_ABCDE",
                    "FAKE_PASSWORD_XYZ",
                    "Cookie: session=secret_cookie_999",
                    "Authorization: Basic dXNlcjpwYXNz",
                ],
            )
            serialized = json.dumps(pkg)
            for secret in (
                "FAKE_BEARER_SECRET_123",
                "FAKE_ACCESS_TOKEN_12345",
                "FAKE_REFRESH_TOKEN_67890",
                "FAKE_API_KEY_ABCDE",
                "FAKE_PASSWORD_XYZ",
                "secret_cookie_999",
                "dXNlcjpwYXNz",
            ):
                self.assertNotIn(secret, serialized)
            self.assertIn("[REDACTED]", serialized)
            self.assertIn("user_conversations", pkg["excludedCategories"])

            # API routes smoke check
            app = FastAPI()
            app.include_router(lr.lucus_router)
            client = TestClient(app)
            old_eng = lr._proactive_engine_instance
            lr._proactive_engine_instance = None
            try:
                with mock.patch("openjarvis.server.lucus_router.get_data_dir", return_value=data_dir):
                    self.assertEqual(client.get("/v1/lucus/model/policy").status_code, 200)
                    self.assertEqual(client.get("/v1/lucus/backups").status_code, 200)
                    self.assertEqual(client.get("/v1/lucus/diagnostics/export").status_code, 200)
                    c_get = client.get("/v1/lucus/companion/config")
                    self.assertEqual(c_get.status_code, 200)
                    self.assertFalse(c_get.json()["enabled"])
                    c_post = client.post("/v1/lucus/companion/config", json={"enabled": True, "reducedMotion": True})
                    self.assertEqual(c_post.status_code, 200)
                    self.assertTrue(c_post.json()["enabled"])
                    self.assertTrue(c_post.json()["reducedMotion"])
            finally:
                if lr._proactive_engine_instance is not None:
                    lr._proactive_engine_instance.close()
                lr._proactive_engine_instance = old_eng


if __name__ == "__main__":
    unittest.main()
