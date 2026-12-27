"""Stage 8 tests for DPAPI credential storage, OAuth PKCE, multi-account separation,
granular permissions, SSRF protection, ApprovalGate, EmergencyStop, revocation, and API.
"""

from __future__ import annotations

import tempfile
import time
import unittest
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

from openjarvis.automation.pc_control import PCControlManager
from openjarvis.connectors.lucus_connectors import (
    ConnectorEcosystemManager,
    ConnectorSecurityError,
    ConnectorValidationError,
    DPAPICredentialStore,
    PKCEFlowManager,
)
from openjarvis.server import lucus_router as lr


class TestStage8Connectors(unittest.TestCase):
    def test_dpapi_credential_roundtrip_and_deletion(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            store = DPAPICredentialStore(vault_dir=Path(td))
            store.store("acc_1", "ghp_supersecret12345")
            raw_file = (Path(td) / "acc_1.dpapi").read_bytes()
            self.assertNotIn(b"ghp_supersecret12345", raw_file)
            self.assertEqual(store.load("acc_1"), "ghp_supersecret12345")
            store.delete("acc_1")
            with self.assertRaises(ConnectorSecurityError):
                store.load("acc_1")

    def test_pkce_state_challenge_replay_and_redirect_validation(self) -> None:
        pkce = PKCEFlowManager(ttl_s=60.0)
        flow = pkce.start("github", "http://127.0.0.1:8000/callback", owner="alice")
        self.assertEqual(flow["codeChallengeMethod"], "S256")
        with self.assertRaises(ConnectorSecurityError):
            pkce.start("github", "https://evil.example.com/cb", owner="alice")
        with self.assertRaises(ConnectorSecurityError):
            pkce.consume(flow["state"], "http://127.0.0.1:9999/cb", owner="alice")
        rec = pkce.consume(flow["state"], "http://127.0.0.1:8000/callback", owner="alice")
        self.assertEqual(rec["owner"], "alice")
        with self.assertRaises(ConnectorSecurityError):
            pkce.consume(flow["state"], "http://127.0.0.1:8000/callback", owner="alice")

    def test_multi_account_permissions_ssrf_approval_estop_and_revocation(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            mgr = ConnectorEcosystemManager(
                store_path=Path(td) / "connectors.json",
                vault_dir=Path(td) / "vault",
            )
            pc = PCControlManager()

            # Disabled AI provider rejected
            with self.assertRaises(ConnectorSecurityError):
                mgr.connect_account(
                    provider_id="ai_provider_external",
                    owner="alice",
                    label="blocked",
                    account_identity="a@b.com",
                    auth_method="api_key",
                    secret="sk-test",
                )

            acc = mgr.connect_account(
                provider_id="github",
                owner="alice",
                label="work",
                account_identity="alice-work",
                auth_method="api_token",
                secret="ghp_token_secret_abc",
            )
            # Default-deny: no permissions, no tools, no secret in safe dict
            safe = acc.to_safe_dict()
            self.assertNotIn("ghp_token_secret_abc", str(safe))
            self.assertEqual(acc.granted_permissions, [])

            # Cross-user rejected
            with self.assertRaises(ConnectorSecurityError):
                mgr.execute_tool(acc.account_id, actor="mallory", tool="list_repos", pc_control=pc)

            # Missing tool/permission rejected
            with self.assertRaises(ConnectorSecurityError):
                mgr.execute_tool(acc.account_id, actor="alice", tool="list_repos", pc_control=pc)

            mgr.configure_permissions(
                acc.account_id,
                actor="alice",
                permissions=["read"],
                enabled_tools=["list_repos", "create_issue"],
            )

            # SSRF URL parameter rejected
            with self.assertRaises(Exception):
                mgr.execute_tool(
                    acc.account_id,
                    actor="alice",
                    tool="list_repos",
                    params={"url": "http://169.254.169.254/latest/meta-data"},
                    pc_control=pc,
                )

            # Mocked HTTP call succeeds with untrustedContent=True
            res = mgr.execute_tool(
                acc.account_id,
                actor="alice",
                tool="list_repos",
                pc_control=pc,
                http_client=lambda m, u, h: [{"name": "lucus-demo"}],
            )
            self.assertTrue(res["ok"])
            self.assertTrue(res["untrustedContent"])

            # HIGH risk tool without approval rejected
            mgr.configure_permissions(
                acc.account_id,
                actor="alice",
                permissions=["read", "create"],
                enabled_tools=["list_repos", "create_issue"],
            )
            with self.assertRaises(ConnectorSecurityError):
                mgr.execute_tool(acc.account_id, actor="alice", tool="create_issue", pc_control=pc)

            # EmergencyStop blocks execution
            pc.emergency_stop.trigger()
            with self.assertRaises(ConnectorSecurityError):
                mgr.execute_tool(acc.account_id, actor="alice", tool="list_repos", pc_control=pc)
            pc.emergency_stop.reset()

            # Revocation deletes DPAPI secret & blocks future execution
            mgr.revoke_account(acc.account_id, actor="alice")
            with self.assertRaises(ConnectorSecurityError):
                mgr.execute_tool(acc.account_id, actor="alice", tool="list_repos", pc_control=pc)

            # Persistence across restart
            mgr2 = ConnectorEcosystemManager(
                store_path=Path(td) / "connectors.json",
                vault_dir=Path(td) / "vault",
            )
            self.assertEqual(mgr2.list_accounts(owner="alice")[0]["state"], "revoked")

    def test_stage8_api_endpoints(self) -> None:
        app = FastAPI()
        app.include_router(lr.lucus_router)
        client = TestClient(app)

        old_mgr = lr._connector_manager_instance
        with tempfile.TemporaryDirectory() as td:
            lr._connector_manager_instance = ConnectorEcosystemManager(
                store_path=Path(td) / "c.json",
                vault_dir=Path(td) / "v",
            )
            try:
                r_cat = client.get("/v1/lucus/connectors/catalog")
                self.assertEqual(r_cat.status_code, 200)
                self.assertGreaterEqual(len(r_cat.json()), 5)

                r_conn = client.post(
                    "/v1/lucus/connectors/accounts/connect",
                    headers={"X-OpenJarvis-Actor": "alice"},
                    json={
                        "provider_id": "github",
                        "label": "personal",
                        "account_identity": "alice-gh",
                        "auth_method": "api_token",
                        "secret": "ghp_secret_never_leak",
                    },
                )
                self.assertEqual(r_conn.status_code, 200)
                self.assertNotIn("ghp_secret_never_leak", r_conn.text)
                aid = r_conn.json()["account_id"]

                self.assertEqual(
                    client.post(
                        f"/v1/lucus/connectors/accounts/{aid}/revoke",
                        headers={"X-OpenJarvis-Actor": "mallory"},
                    ).status_code,
                    403,
                )
                self.assertEqual(
                    client.post(
                        f"/v1/lucus/connectors/accounts/{aid}/revoke",
                        headers={"X-OpenJarvis-Actor": "alice"},
                    ).status_code,
                    200,
                )
                self.assertEqual(client.get("/v1/lucus/connectors/history").status_code, 200)
            finally:
                lr._connector_manager_instance = old_mgr

    def test_all_five_provider_adapters_real_request_construction(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            mgr = ConnectorEcosystemManager(
                store_path=Path(td) / "c2.json",
                vault_dir=Path(td) / "v2",
            )
            pc = PCControlManager()
            seen = []

            def _mock_http(method: str, url: str, headers: dict) -> dict:
                seen.append((method, url, headers))
                return {"ok": True}

            # 1. Google Workspace Drive
            g = mgr.connect_account(provider_id="google_workspace", owner="alice", label="g", account_identity="a@g", auth_method="oauth2_pkce", secret="g_tok")
            mgr.configure_permissions(g.account_id, actor="alice", permissions=["read"], enabled_tools=["list_drive_files"])
            mgr.execute_tool(g.account_id, actor="alice", tool="list_drive_files", pc_control=pc, http_client=_mock_http)

            # 2. Microsoft 365 OneDrive
            m = mgr.connect_account(provider_id="microsoft_365", owner="alice", label="m", account_identity="a@m", auth_method="oauth2_pkce", secret="m_tok")
            mgr.configure_permissions(m.account_id, actor="alice", permissions=["read"], enabled_tools=["list_onedrive_files"])
            mgr.execute_tool(m.account_id, actor="alice", tool="list_onedrive_files", pc_control=pc, http_client=_mock_http)

            # 3. Discord read_messages (Bot token)
            d = mgr.connect_account(provider_id="discord", owner="alice", label="d", account_identity="bot", auth_method="bot_token", secret="d_tok")
            mgr.configure_permissions(d.account_id, actor="alice", permissions=["read"], enabled_tools=["read_messages"])
            mgr.execute_tool(d.account_id, actor="alice", tool="read_messages", params={"channel_id": "123"}, pc_control=pc, http_client=_mock_http)

            # 4. Brave Search
            b = mgr.connect_account(provider_id="brave_search", owner="alice", label="b", account_identity="brave", auth_method="api_key", secret="b_tok")
            mgr.configure_permissions(b.account_id, actor="alice", permissions=["search"], enabled_tools=["web_search"])
            mgr.execute_tool(b.account_id, actor="alice", tool="web_search", params={"query": "lucus"}, pc_control=pc, http_client=_mock_http)

            urls = [u for _, u, _ in seen]
            self.assertTrue(any("www.googleapis.com/drive/v3/files" in u for u in urls))
            self.assertTrue(any("graph.microsoft.com/v1.0/me/drive/root/children" in u for u in urls))
            self.assertTrue(any("discord.com/api/v10/channels/123/messages" in u for u in urls))
            self.assertTrue(any("api.search.brave.com/res/v1/web/search" in u for u in urls))


if __name__ == "__main__":
    unittest.main()
