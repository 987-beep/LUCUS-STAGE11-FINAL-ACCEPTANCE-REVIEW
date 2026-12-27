"""Stage 8: Unified External Connector Ecosystem, DPAPI Secret Storage,
OAuth 2.0 PKCE, Multi-Account Management, and Granular Tool Permissions.

Preserves local-first AI inference (zero cloud LLM fallback), default-deny
permissions, ApprovalGate single-use scoped authorizations, EmergencyStop,
and strict HTTPS endpoint allowlisting (no arbitrary SSRF URLs).
"""

from __future__ import annotations

import base64
import ctypes
import ctypes.wintypes
import hashlib
import json
import os
import secrets
import threading
import time
import urllib.error
import urllib.request
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Set

SCHEMA_VERSION = 1
MAX_RESPONSE_BYTES = 262144  # 256 KiB bound

PERMISSION_ACTIONS = frozenset(
    {"read", "search", "create", "update", "delete", "send", "upload", "download", "execute"}
)


class ConnectorError(Exception):
    """Base error for Stage 8 connectors."""


class ConnectorSecurityError(ConnectorError, PermissionError):
    """Raised when connector permissions, ownership, SSRF, or EmergencyStop fail."""


class ConnectorValidationError(ConnectorError, ValueError):
    """Raised when connector inputs, schemas, or PKCE parameters are invalid."""


# ---------------------------------------------------------------------------
# Provider Catalog (Official HTTPS Endpoints Only)
# ---------------------------------------------------------------------------

CONNECTOR_CATALOG: Dict[str, Dict[str, Any]] = {
    "github": {
        "id": "github",
        "name": "GitHub",
        "category": "developer",
        "description": "Official GitHub REST API (repositories, issues, pull requests).",
        "authMethods": ["oauth2_pkce", "api_token"],
        "allowedHosts": ["api.github.com"],
        "tools": {
            "list_repos": {"permission": "read", "risk": "LOW", "costly": False},
            "search_issues": {"permission": "search", "risk": "LOW", "costly": False},
            "create_issue": {"permission": "create", "risk": "HIGH", "costly": False},
        },
        "enabledByDefault": True,
    },
    "google_workspace": {
        "id": "google_workspace",
        "name": "Google Workspace",
        "category": "productivity",
        "description": "Google Drive & Calendar via official OAuth 2.0 PKCE scopes.",
        "authMethods": ["oauth2_pkce"],
        "allowedHosts": ["www.googleapis.com"],
        "tools": {
            "list_drive_files": {"permission": "read", "risk": "LOW", "costly": False},
            "list_calendar_events": {"permission": "read", "risk": "LOW", "costly": False},
            "create_note": {"permission": "create", "risk": "MEDIUM", "costly": False},
        },
        "enabledByDefault": True,
    },
    "microsoft_365": {
        "id": "microsoft_365",
        "name": "Microsoft 365",
        "category": "productivity",
        "description": "Microsoft Graph (OneDrive, Tasks) via OAuth 2.0 PKCE or Device Code.",
        "authMethods": ["oauth2_pkce", "device_code"],
        "allowedHosts": ["graph.microsoft.com"],
        "tools": {
            "list_onedrive_files": {"permission": "read", "risk": "LOW", "costly": False},
            "list_tasks": {"permission": "read", "risk": "LOW", "costly": False},
        },
        "enabledByDefault": True,
    },
    "discord": {
        "id": "discord",
        "name": "Discord",
        "category": "communication",
        "description": "Discord Bot API for permitted channel reading and approved sending.",
        "authMethods": ["bot_token"],
        "allowedHosts": ["discord.com"],
        "tools": {
            "read_messages": {"permission": "read", "risk": "LOW", "costly": False},
            "send_message": {"permission": "send", "risk": "HIGH", "costly": False},
        },
        "enabledByDefault": True,
    },
    "brave_search": {
        "id": "brave_search",
        "name": "Brave Search",
        "category": "search",
        "description": "Official Brave Search REST API (explicit user-authorized queries).",
        "authMethods": ["api_key"],
        "allowedHosts": ["api.search.brave.com"],
        "tools": {
            "web_search": {"permission": "search", "risk": "LOW", "costly": True},
        },
        "enabledByDefault": True,
    },
    "ai_provider_external": {
        "id": "ai_provider_external",
        "name": "External AI Providers (Disabled)",
        "category": "ai_providers",
        "description": "Disabled by default to preserve LUCUS local-only inference invariant.",
        "authMethods": ["api_key"],
        "allowedHosts": [],
        "tools": {},
        "enabledByDefault": False,
    },
}


# ---------------------------------------------------------------------------
# Windows DPAPI Credential Storage (Never Plaintext)
# ---------------------------------------------------------------------------


class _DATA_BLOB(ctypes.Structure):
    _fields_ = [("cbData", ctypes.wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]


def _dpapi_protect(plaintext: bytes) -> bytes:
    if os.name != "nt":
        return base64.b64encode(plaintext)
    blob_in = _DATA_BLOB(len(plaintext), ctypes.cast(ctypes.create_string_buffer(plaintext, len(plaintext)), ctypes.POINTER(ctypes.c_char)))
    blob_out = _DATA_BLOB()
    if not ctypes.windll.crypt32.CryptProtectData(ctypes.byref(blob_in), "LUCUS", None, None, None, 0, ctypes.byref(blob_out)):
        raise ConnectorSecurityError("DPAPI CryptProtectData failed.")
    try:
        return ctypes.string_at(blob_out.pbData, blob_out.cbData)
    finally:
        ctypes.windll.kernel32.LocalFree(blob_out.pbData)


def _dpapi_unprotect(ciphertext: bytes) -> bytes:
    if os.name != "nt":
        return base64.b64decode(ciphertext)
    blob_in = _DATA_BLOB(len(ciphertext), ctypes.cast(ctypes.create_string_buffer(ciphertext, len(ciphertext)), ctypes.POINTER(ctypes.c_char)))
    blob_out = _DATA_BLOB()
    if not ctypes.windll.crypt32.CryptUnprotectData(ctypes.byref(blob_in), None, None, None, None, 0, ctypes.byref(blob_out)):
        raise ConnectorSecurityError("DPAPI CryptUnprotectData failed.")
    try:
        return ctypes.string_at(blob_out.pbData, blob_out.cbData)
    finally:
        ctypes.windll.kernel32.LocalFree(blob_out.pbData)


class DPAPICredentialStore:
    """Encrypted-at-rest credential store using Windows DPAPI."""

    def __init__(self, vault_dir: Optional[Path] = None) -> None:
        self._dir = Path(vault_dir) if vault_dir is not None else None
        self._mem: Dict[str, bytes] = {}
        self._lock = threading.RLock()

    def store(self, account_id: str, secret: str) -> None:
        if not secret:
            raise ConnectorValidationError("Credential cannot be empty.")
        enc = _dpapi_protect(secret.encode("utf-8"))
        with self._lock:
            self._mem[account_id] = enc
            if self._dir is not None:
                self._dir.mkdir(parents=True, exist_ok=True)
                (self._dir / f"{account_id}.dpapi").write_bytes(enc)

    def load(self, account_id: str) -> str:
        with self._lock:
            enc = self._mem.get(account_id)
            if enc is None and self._dir is not None:
                p = self._dir / f"{account_id}.dpapi"
                if p.is_file():
                    enc = p.read_bytes()
                    self._mem[account_id] = enc
            if enc is None:
                raise ConnectorSecurityError("No stored credential for this account.")
            return _dpapi_unprotect(enc).decode("utf-8")

    def delete(self, account_id: str) -> None:
        with self._lock:
            self._mem.pop(account_id, None)
            if self._dir is not None:
                (self._dir / f"{account_id}.dpapi").unlink(missing_ok=True)


# ---------------------------------------------------------------------------
# OAuth 2.0 PKCE State Manager
# ---------------------------------------------------------------------------


class PKCEFlowManager:
    """Cryptographically random PKCE S256 state manager with single-use validation."""

    def __init__(self, ttl_s: float = 600.0) -> None:
        self._ttl_s = ttl_s
        self._lock = threading.RLock()
        self._flows: Dict[str, Dict[str, Any]] = {}

    def start(self, provider_id: str, redirect_uri: str, owner: str) -> Dict[str, Any]:
        if provider_id not in CONNECTOR_CATALOG:
            raise ConnectorValidationError(f"Unknown provider: {provider_id!r}")
        if not redirect_uri.startswith(("http://127.0.0.1:", "http://localhost:")):
            raise ConnectorSecurityError("OAuth redirect URI must be local loopback.")
        state = secrets.token_urlsafe(32)
        verifier = secrets.token_urlsafe(48)
        digest = hashlib.sha256(verifier.encode("ascii")).digest()
        challenge = base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")
        rec = {
            "state": state,
            "providerId": provider_id,
            "redirectUri": redirect_uri,
            "owner": owner,
            "codeVerifier": verifier,
            "codeChallenge": challenge,
            "codeChallengeMethod": "S256",
            "expiresAt": time.time() + self._ttl_s,
            "used": False,
        }
        with self._lock:
            self._flows[state] = rec
        return {
            "state": state,
            "codeChallenge": challenge,
            "codeChallengeMethod": "S256",
            "redirectUri": redirect_uri,
            "expiresAt": rec["expiresAt"],
        }

    def consume(self, state: str, redirect_uri: str, owner: str) -> Dict[str, Any]:
        with self._lock:
            rec = self._flows.get(state)
            if rec is None:
                raise ConnectorSecurityError("Invalid OAuth state.")
            if rec["used"]:
                raise ConnectorSecurityError("OAuth state already consumed (replay rejected).")
            if time.time() > rec["expiresAt"]:
                raise ConnectorSecurityError("OAuth state expired.")
            if rec["redirectUri"] != redirect_uri:
                raise ConnectorSecurityError("OAuth redirect URI mismatch.")
            if rec["owner"] != owner:
                raise ConnectorSecurityError("OAuth state owner mismatch.")
            rec["used"] = True
            return rec


# ---------------------------------------------------------------------------
# Connected Account & Ecosystem Manager
# ---------------------------------------------------------------------------


@dataclass
class ConnectedAccount:
    account_id: str
    provider_id: str
    owner: str
    label: str
    account_identity: str
    auth_method: str
    scopes: List[str] = field(default_factory=list)
    granted_permissions: List[str] = field(default_factory=list)  # default-deny
    enabled_tools: List[str] = field(default_factory=list)
    state: str = "connected"  # connected | expired | revoked | error
    expires_at: Optional[float] = None
    created_at: float = field(default_factory=time.time)

    def to_safe_dict(self) -> Dict[str, Any]:
        """Never includes secret credentials or tokens."""
        return asdict(self)


class ConnectorEcosystemManager:
    """Unified multi-account connector manager with DPAPI secrets, permissions, and audit."""

    def __init__(
        self,
        store_path: Optional[Path] = None,
        vault_dir: Optional[Path] = None,
        max_history: int = 200,
    ) -> None:
        self._lock = threading.RLock()
        self._store_path = Path(store_path) if store_path is not None else None
        self._creds = DPAPICredentialStore(vault_dir=vault_dir)
        self._pkce = PKCEFlowManager()
        self._max_history = max_history
        self._accounts: Dict[str, ConnectedAccount] = {}
        self._audit: List[Dict[str, Any]] = []
        if self._store_path is not None and self._store_path.exists():
            self._load()

    def _record_audit(self, action: str, provider_id: str, account_id: str, actor: str, status: str, detail: str = "") -> None:
        self._audit.append(
            {
                "timestamp": time.time(),
                "action": action,
                "providerId": provider_id,
                "accountId": account_id,
                "actor": actor,
                "status": status,
                "detail": detail[:240],
            }
        )
        if len(self._audit) > self._max_history:
            self._audit = self._audit[-self._max_history :]

    def _save(self) -> None:
        if self._store_path is None:
            return
        self._store_path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "schema_version": SCHEMA_VERSION,
            "accounts": {aid: acc.to_safe_dict() for aid, acc in self._accounts.items()},
            "audit": self._audit[-self._max_history :],
        }
        tmp = self._store_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        os.replace(tmp, self._store_path)

    def _load(self) -> None:
        assert self._store_path is not None
        try:
            raw = json.loads(self._store_path.read_text(encoding="utf-8"))
            if raw.get("schema_version") != SCHEMA_VERSION:
                return
            for aid, adata in (raw.get("accounts") or {}).items():
                self._accounts[aid] = ConnectedAccount(**adata)
            self._audit = list(raw.get("audit") or [])[-self._max_history :]
        except Exception:
            self._accounts = {}

    def catalog(self) -> List[Dict[str, Any]]:
        return list(CONNECTOR_CATALOG.values())

    def start_pkce(self, provider_id: str, redirect_uri: str, *, owner: str = "local-user") -> Dict[str, Any]:
        return self._pkce.start(provider_id, redirect_uri, owner)

    def connect_account(
        self,
        *,
        provider_id: str,
        owner: str,
        label: str,
        account_identity: str,
        auth_method: str,
        secret: str,
        scopes: Optional[List[str]] = None,
        expires_at: Optional[float] = None,
    ) -> ConnectedAccount:
        if provider_id not in CONNECTOR_CATALOG:
            raise ConnectorValidationError(f"Unknown provider: {provider_id!r}")
        prov = CONNECTOR_CATALOG[provider_id]
        if not prov["enabledByDefault"]:
            raise ConnectorSecurityError(f"Provider '{provider_id}' is disabled by local-only policy.")
        if auth_method not in prov["authMethods"]:
            raise ConnectorValidationError(f"Unsupported auth method '{auth_method}' for '{provider_id}'.")
        aid = f"acc_{provider_id}_{uuid.uuid4().hex[:10]}"
        self._creds.store(aid, secret)
        acc = ConnectedAccount(
            account_id=aid,
            provider_id=provider_id,
            owner=owner,
            label=label.strip()[:60] or "default",
            account_identity=account_identity.strip()[:120],
            auth_method=auth_method,
            scopes=list(scopes or []),
            granted_permissions=[],  # Strict default-deny
            enabled_tools=[],
            state="connected",
            expires_at=expires_at,
        )
        with self._lock:
            self._accounts[aid] = acc
            self._record_audit("connect", provider_id, aid, owner, "connected", f"label={acc.label}")
            self._save()
        return acc

    def list_accounts(self, *, owner: Optional[str] = None) -> List[Dict[str, Any]]:
        with self._lock:
            return [
                a.to_safe_dict()
                for a in self._accounts.values()
                if owner is None or a.owner == owner
            ]

    def configure_permissions(
        self,
        account_id: str,
        *,
        actor: str,
        permissions: List[str],
        enabled_tools: List[str],
    ) -> ConnectedAccount:
        for p in permissions:
            if p not in PERMISSION_ACTIONS:
                raise ConnectorValidationError(f"Invalid permission: {p!r}")
        with self._lock:
            if account_id not in self._accounts:
                raise KeyError(f"Unknown account: {account_id}")
            acc = self._accounts[account_id]
            if acc.owner != actor:
                raise ConnectorSecurityError("Cross-user permission modification rejected.")
            if acc.state == "revoked":
                raise ConnectorSecurityError("Cannot modify permissions on a revoked account.")
            prov_tools = CONNECTOR_CATALOG[acc.provider_id]["tools"]
            for t in enabled_tools:
                if t not in prov_tools:
                    raise ConnectorValidationError(f"Unknown tool '{t}' for '{acc.provider_id}'.")
            acc.granted_permissions = sorted(set(permissions))
            acc.enabled_tools = sorted(set(enabled_tools))
            self._record_audit("permissions", acc.provider_id, account_id, actor, "updated", f"tools={acc.enabled_tools}")
            self._save()
            return acc

    def revoke_account(self, account_id: str, *, actor: str) -> ConnectedAccount:
        with self._lock:
            if account_id not in self._accounts:
                raise KeyError(f"Unknown account: {account_id}")
            acc = self._accounts[account_id]
            if acc.owner != actor:
                raise ConnectorSecurityError("Cross-user revocation rejected.")
            acc.state = "revoked"
            acc.granted_permissions = []
            acc.enabled_tools = []
            self._creds.delete(account_id)
            self._record_audit("revoke", acc.provider_id, account_id, actor, "revoked", "DPAPI secret deleted.")
            self._save()
            return acc

    def execute_tool(
        self,
        account_id: str,
        *,
        actor: str,
        tool: str,
        params: Optional[Dict[str, Any]] = None,
        pc_control: Any = None,
        session_id: str = "",
        approval_id: Optional[str] = None,
        http_client: Any = None,
    ) -> Dict[str, Any]:
        if pc_control is not None and pc_control.emergency_stop.is_triggered:
            raise ConnectorSecurityError("EmergencyStop is active.")
        with self._lock:
            if account_id not in self._accounts:
                raise KeyError(f"Unknown account: {account_id}")
            acc = self._accounts[account_id]
            if acc.owner != actor:
                raise ConnectorSecurityError("Cross-user / cross-account execution rejected.")
            if acc.state != "connected":
                raise ConnectorSecurityError(f"Account '{account_id}' is '{acc.state}'.")
            if acc.expires_at is not None and time.time() > acc.expires_at:
                acc.state = "expired"
                raise ConnectorSecurityError("Account credentials have expired.")
            prov = CONNECTOR_CATALOG[acc.provider_id]
            if tool not in prov["tools"]:
                raise ConnectorValidationError(f"Unknown tool '{tool}' for '{acc.provider_id}'.")
            if tool not in acc.enabled_tools:
                raise ConnectorSecurityError(f"Tool '{tool}' is not enabled on account '{account_id}'.")
            tool_spec = prov["tools"][tool]
            req_perm = tool_spec["permission"]
            if req_perm not in acc.granted_permissions:
                raise ConnectorSecurityError(f"Missing permission '{req_perm}' for tool '{tool}'.")

        # MEDIUM / HIGH risk actions require single-use ApprovalGate token
        if tool_spec["risk"] in {"MEDIUM", "HIGH"}:
            if pc_control is None or not approval_id:
                raise ConnectorSecurityError(f"Scoped approval_id required for {tool_spec['risk']} risk tool '{tool}'.")
            pc_control.approval_gate.consume_scoped_approval(
                approval_id,
                actor=actor,
                session_id=session_id,
                hwnd=0,
                owner_pid=0,
                adapter_id=f"connector:{acc.provider_id}",
                operation=tool,
                params=dict(params or {}),
            )

        secret = self._creds.load(account_id)
        try:
            result = self._dispatch_provider(acc.provider_id, tool, dict(params or {}), secret, http_client=http_client)
            with self._lock:
                self._record_audit("execute", acc.provider_id, account_id, actor, "succeeded", f"tool={tool}")
                self._save()
            return {
                "ok": True,
                "providerId": acc.provider_id,
                "accountId": account_id,
                "tool": tool,
                "untrustedContent": True,
                "data": result,
            }
        except Exception as exc:
            with self._lock:
                self._record_audit("execute", acc.provider_id, account_id, actor, "failed", type(exc).__name__)
                self._save()
            raise ConnectorError(f"Provider execution failed ({type(exc).__name__}).") from exc

    def _dispatch_provider(
        self,
        provider_id: str,
        tool: str,
        params: Dict[str, Any],
        secret: str,
        *,
        http_client: Any = None,
    ) -> Any:
        import urllib.parse

        # Strict SSRF guard: never accept arbitrary URLs from params/model output.
        if "url" in params or "endpoint" in params:
            raise ConnectorSecurityError("Arbitrary URL/endpoint parameters are forbidden (SSRF protection).")

        method = "GET"
        url = ""
        headers: Dict[str, str] = {"User-Agent": "LUCUS-Connector/1.0", "Accept": "application/json"}
        body: Optional[bytes] = None

        if provider_id == "github":
            headers["Authorization"] = f"Bearer {secret}"
            headers["Accept"] = "application/vnd.github+json"
            if tool == "list_repos":
                url = "https://api.github.com/user/repos?per_page=10"
            elif tool == "search_issues":
                q = urllib.parse.quote(str(params.get("query", "is:open"))[:200])
                url = f"https://api.github.com/search/issues?q={q}&per_page=10"
            elif tool == "create_issue":
                owner = urllib.parse.quote(str(params.get("owner", "")).strip(), safe="")
                repo = urllib.parse.quote(str(params.get("repo", "")).strip(), safe="")
                if not owner or not repo:
                    raise ConnectorValidationError("GitHub create_issue requires 'owner' and 'repo'.")
                method = "POST"
                url = f"https://api.github.com/repos/{owner}/{repo}/issues"
                headers["Content-Type"] = "application/json"
                body = json.dumps({"title": str(params.get("title", ""))[:200], "body": str(params.get("body", ""))[:4000]}).encode("utf-8")
        elif provider_id == "google_workspace":
            headers["Authorization"] = f"Bearer {secret}"
            if tool == "list_drive_files":
                url = "https://www.googleapis.com/drive/v3/files?pageSize=10&fields=files(id,name,mimeType)"
            elif tool == "list_calendar_events":
                url = "https://www.googleapis.com/calendar/v3/calendars/primary/events?maxResults=10"
        elif provider_id == "microsoft_365":
            headers["Authorization"] = f"Bearer {secret}"
            if tool == "list_onedrive_files":
                url = "https://graph.microsoft.com/v1.0/me/drive/root/children?$top=10"
            elif tool == "list_tasks":
                url = "https://graph.microsoft.com/v1.0/me/todo/lists"
        elif provider_id == "discord":
            headers["Authorization"] = f"Bot {secret}"
            cid = urllib.parse.quote(str(params.get("channel_id", "")).strip(), safe="")
            if not cid:
                raise ConnectorValidationError("Discord tool requires 'channel_id'.")
            if tool == "read_messages":
                url = f"https://discord.com/api/v10/channels/{cid}/messages?limit=10"
            elif tool == "send_message":
                method = "POST"
                url = f"https://discord.com/api/v10/channels/{cid}/messages"
                headers["Content-Type"] = "application/json"
                body = json.dumps({"content": str(params.get("content", ""))[:2000]}).encode("utf-8")
        elif provider_id == "brave_search" and tool == "web_search":
            headers["X-Subscription-Token"] = secret
            q = urllib.parse.quote(str(params.get("query", "")).strip()[:200])
            if not q:
                raise ConnectorValidationError("Brave web_search requires 'query'.")
            url = f"https://api.search.brave.com/res/v1/web/search?q={q}&count=5"

        if not url:
            raise ConnectorValidationError(f"Tool '{tool}' is not implemented for provider '{provider_id}'.")

        parsed = urllib.parse.urlsplit(url)
        allowed_hosts = CONNECTOR_CATALOG[provider_id]["allowedHosts"]
        if parsed.scheme != "https" or parsed.hostname not in allowed_hosts:
            raise ConnectorSecurityError(f"Blocked non-allowlisted endpoint: {url}")

        if http_client is not None:
            return http_client(method, url, headers)

        class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
            def redirect_request(self, req: Any, fp: Any, code: int, msg: str, hdrs: Any, newurl: str) -> None:
                raise ConnectorSecurityError(f"HTTP redirect ({code}) blocked by connector security policy.")

        opener = urllib.request.build_opener(_NoRedirectHandler())
        req = urllib.request.Request(url, data=body, headers=headers, method=method)
        with opener.open(req, timeout=10) as resp:
            raw = resp.read(MAX_RESPONSE_BYTES + 1)
            if len(raw) > MAX_RESPONSE_BYTES:
                raise ConnectorError("Provider response exceeds 256 KiB limit.")
            return json.loads(raw.decode("utf-8", errors="replace"))

    def audit_history(self) -> List[Dict[str, Any]]:
        with self._lock:
            return list(self._audit)
