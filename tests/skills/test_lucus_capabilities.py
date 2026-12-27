"""Milestone 5.9 security & lifecycle tests for the unified CapabilityRegistry."""

from __future__ import annotations

import json
import stat
import tempfile
import unittest
import zipfile
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

from openjarvis.server import lucus_router as lr
from openjarvis.skills.lucus_capabilities import (
    CapabilityManifest,
    CapabilityRegistry,
    CapabilitySecurityError,
    CapabilityValidationError,
    validate_archive_members,
    validate_manifest_data,
)


class TestCapabilityRegistry(unittest.TestCase):
    def test_manifest_validation_and_secret_rejection(self) -> None:
        m = validate_manifest_data(
            {
                "id": "demo.tool",
                "name": "Demo Tool",
                "version": "1.2.3",
                "kind": "local_skill",
                "required_permissions": ["memory:read"],
                "granted_permissions": ["memory:read"],
                "enabled": True,
                "trust_status": "untrusted_local",
            }
        )
        # Untrusted capabilities always start disabled with zero granted permissions.
        self.assertFalse(m.enabled)
        self.assertEqual(m.granted_permissions, [])

        with self.assertRaises(CapabilityValidationError):
            validate_manifest_data({"id": "BAD ID!", "name": "Bad"})
        with self.assertRaises(CapabilityValidationError):
            validate_manifest_data({"id": "ok.id", "name": "Bad Ver", "version": "1.0"})
        with self.assertRaises(CapabilityValidationError):
            validate_manifest_data(
                {"id": "ok.id", "name": "Bad Perm", "required_permissions": ["root:all"]}
            )
        with self.assertRaises(CapabilityValidationError):
            validate_manifest_data(
                {"id": "ok.id", "name": "Self Dep", "dependencies": ["ok.id"]}
            )
        with self.assertRaises(CapabilityValidationError):
            validate_manifest_data(
                {"id": "ok.id", "name": "Secret", "config": {"api_key": "sk-1234567890abcdef"}}
            )

    def test_duplicates_and_dependency_cycles(self) -> None:
        reg = CapabilityRegistry()
        reg.register(CapabilityManifest(id="cap.a", name="A", dependencies=["cap.b"]))
        with self.assertRaises(CapabilityValidationError):
            reg.register(CapabilityManifest(id="cap.a", name="A dup"))
        with self.assertRaises(CapabilityValidationError):
            reg.register(CapabilityManifest(id="cap.b", name="B", dependencies=["cap.a"]))

    def test_archive_security_and_safe_install(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tdir = Path(tmp)

            # 1. Traversal rejected
            z_trav = tdir / "trav.zip"
            with zipfile.ZipFile(z_trav, "w") as zf:
                zf.writestr("../evil.py", "print(1)")
            with self.assertRaises(CapabilitySecurityError):
                validate_archive_members(z_trav)

            # 2. Unsafe executable rejected
            z_exe = tdir / "exe.zip"
            with zipfile.ZipFile(z_exe, "w") as zf:
                zf.writestr("run.ps1", "Write-Host hi")
            with self.assertRaises(CapabilitySecurityError):
                validate_archive_members(z_exe)

            # 3. Symlink entry rejected
            z_sym = tdir / "sym.zip"
            with zipfile.ZipFile(z_sym, "w") as zf:
                zi = zipfile.ZipInfo("link.txt")
                zi.external_attr = (stat.S_IFLNK | 0o777) << 16
                zf.writestr(zi, "/etc/passwd")
            with self.assertRaises(CapabilitySecurityError):
                validate_archive_members(z_sym)

            # 4. Valid archive installs disabled & untrusted
            z_ok = tdir / "good.zip"
            with zipfile.ZipFile(z_ok, "w") as zf:
                zf.writestr(
                    "manifest.json",
                    json.dumps(
                        {
                            "id": "local.notes",
                            "name": "Local Notes",
                            "version": "1.0.0",
                            "kind": "local_skill",
                            "required_permissions": ["memory:read"],
                            "enabled": True,
                            "trust_status": "trusted_builtin",
                        }
                    ),
                )
            reg = CapabilityRegistry(store_path=tdir / "caps.json")
            cap = reg.install_from_archive(z_ok)
            self.assertEqual(cap.trust_status, "untrusted_local")
            self.assertFalse(cap.enabled)
            self.assertEqual(cap.granted_permissions, [])

            with self.assertRaises(CapabilitySecurityError):
                reg.set_enabled("local.notes", True)

            # Persistence across reload
            reg2 = CapabilityRegistry(store_path=tdir / "caps.json")
            self.assertEqual(reg2.get("local.notes").name, "Local Notes")

            # Uninstall succeeds for local capability
            reg2.uninstall("local.notes")
            with self.assertRaises(KeyError):
                reg2.get("local.notes")

    def test_permissions_revocation_estop_and_recovery(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = Path(tmp) / "caps.json"
            reg = CapabilityRegistry(store_path=store)
            reg.register(
                CapabilityManifest(
                    id="builtin.demo",
                    name="Builtin Demo",
                    required_permissions=["memory:read"],
                    granted_permissions=[],
                    enabled=True,
                    trust_status="trusted_builtin",
                )
            )
            ok, _ = reg.check_execution("builtin.demo")
            self.assertFalse(ok)

            reg.grant_permission("builtin.demo", "memory:read")
            ok, _ = reg.check_execution("builtin.demo")
            self.assertTrue(ok)

            ok, _ = reg.check_execution("builtin.demo", emergency_stop_triggered=True)
            self.assertFalse(ok)

            reg.revoke_permission("builtin.demo", "memory:read")
            ok, _ = reg.check_execution("builtin.demo")
            self.assertFalse(ok)

            # Corrupt store recovers cleanly without crashing
            store.write_text("{corrupt json", encoding="utf-8")
            store.with_suffix(".bak").unlink(missing_ok=True)
            reg_rec = CapabilityRegistry(store_path=store)
            self.assertEqual(reg_rec.list_all(), [])

    def test_capabilities_api_endpoints(self) -> None:
        app = FastAPI()
        app.include_router(lr.lucus_router)
        client = TestClient(app)

        old_reg = lr._capability_registry_instance
        lr._capability_registry_instance = CapabilityRegistry()
        lr._capability_registry_instance.register(
            CapabilityManifest(
                id="skill.system_info",
                name="system_info",
                kind="builtin_skill",
                enabled=True,
                trust_status="trusted_builtin",
            )
        )
        try:
            r = client.get("/v1/lucus/capabilities")
            self.assertEqual(r.status_code, 200)
            self.assertEqual(r.json()[0]["id"], "skill.system_info")

            r_cfg = client.put(
                "/v1/lucus/capabilities/skill.system_info/config",
                json={"config": {"password": "nope"}},
            )
            self.assertEqual(r_cfg.status_code, 400)

            r_del = client.delete("/v1/lucus/capabilities/skill.system_info")
            self.assertEqual(r_del.status_code, 403)

            # Static routes must not be captured by /{cap_id}
            self.assertEqual(client.get("/v1/lucus/capabilities/audit").status_code, 200)
            self.assertEqual(client.get("/v1/lucus/capabilities/history").status_code, 200)
            self.assertIsInstance(client.get("/v1/lucus/capabilities/audit").json(), list)
            self.assertEqual(client.get("/v1/lucus/capabilities/does.not.exist").status_code, 404)
        finally:
            lr._capability_registry_instance = old_reg

    def test_m59a_archive_collision_unc_sensitive_and_member_limit(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tdir = Path(tmp)

            # Case-insensitive duplicate collision
            z_dup = tdir / "dup.zip"
            with zipfile.ZipFile(z_dup, "w") as zf:
                zf.writestr("README.md", "a")
                zf.writestr("readme.md", "b")
            with self.assertRaises(CapabilitySecurityError):
                validate_archive_members(z_dup)

            # UNC path
            z_unc = tdir / "unc.zip"
            with zipfile.ZipFile(z_unc, "w") as zf:
                zf.writestr("\\\\server\\share\\file.txt", "x")
            with self.assertRaises(CapabilitySecurityError):
                validate_archive_members(z_unc)

            # Sensitive file
            z_env = tdir / "env.zip"
            with zipfile.ZipFile(z_env, "w") as zf:
                zf.writestr(".env.local", "SECRET=1")
            with self.assertRaises(CapabilitySecurityError):
                validate_archive_members(z_env)

            # Excessive member count (>200)
            z_many = tdir / "many.zip"
            with zipfile.ZipFile(z_many, "w") as zf:
                for i in range(205):
                    zf.writestr(f"f_{i}.txt", "ok")
            with self.assertRaises(CapabilitySecurityError):
                validate_archive_members(z_many)

    def test_m59c_end_to_end_execute_lifecycle_and_estop(self) -> None:
        app = FastAPI()
        app.include_router(lr.lucus_router)
        client = TestClient(app)

        old_reg = lr._capability_registry_instance
        reg = CapabilityRegistry()
        reg.register(
            CapabilityManifest(
                id="skill.system_info",
                name="system_info",
                kind="builtin_skill",
                required_permissions=["memory:read"],
                granted_permissions=[],
                enabled=False,
                trust_status="trusted_builtin",
            )
        )
        reg.register(
            CapabilityManifest(
                id="local.evil",
                name="evil",
                kind="local_skill",
                enabled=False,
                trust_status="untrusted_local",
            )
        )
        lr._capability_registry_instance = reg
        pc = lr._get_pc_control()
        try:
            # 1. Unknown/spoofed ID -> 404
            self.assertEqual(client.post("/v1/lucus/capabilities/spoofed.id/execute", json={}).status_code, 404)
            # 2. Untrusted -> 403
            self.assertEqual(client.post("/v1/lucus/capabilities/local.evil/execute", json={}).status_code, 403)
            # 3. Disabled -> 403
            self.assertEqual(client.post("/v1/lucus/capabilities/skill.system_info/execute", json={}).status_code, 403)
            # 4. Enable without permission -> 403
            self.assertEqual(client.post("/v1/lucus/capabilities/skill.system_info/toggle?enabled=true").status_code, 200)
            self.assertEqual(client.post("/v1/lucus/capabilities/skill.system_info/execute", json={}).status_code, 403)
            # 5. Grant permission -> execute succeeds (200)
            self.assertEqual(
                client.post(
                    "/v1/lucus/capabilities/skill.system_info/permissions",
                    json={"permission": "memory:read", "grant": True},
                ).status_code,
                200,
            )
            r_ok = client.post("/v1/lucus/capabilities/skill.system_info/execute", json={"params": {"k": "v"}})
            self.assertEqual(r_ok.status_code, 200)
            body = r_ok.json()
            self.assertTrue(body["executed"])
            self.assertTrue(body["untrustedContent"])
            self.assertIn("os", body["output"])
            # 6. Revoke permission -> blocked (403)
            client.post(
                "/v1/lucus/capabilities/skill.system_info/permissions",
                json={"permission": "memory:read", "grant": False},
            )
            self.assertEqual(client.post("/v1/lucus/capabilities/skill.system_info/execute", json={}).status_code, 403)
            # 7. Re-grant then EmergencyStop -> blocked (403)
            client.post(
                "/v1/lucus/capabilities/skill.system_info/permissions",
                json={"permission": "memory:read", "grant": True},
            )
            pc.emergency_stop.trigger()
            self.assertEqual(client.post("/v1/lucus/capabilities/skill.system_info/execute", json={}).status_code, 403)
            pc.emergency_stop.reset()
            # 8. History reflects actual attempts
            hist = client.get("/v1/lucus/capabilities/history").json()
            self.assertGreaterEqual(len(hist), 5)
        finally:
            pc.emergency_stop.reset()
            lr._capability_registry_instance = old_reg


if __name__ == "__main__":
    unittest.main()
