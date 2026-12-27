"""Milestone 5.9: Unified, secure Skills & Plugin Capability Registry.

Reuses existing SkillManager, AdapterRegistry, SpecialistRegistry, ApprovalGate,
and EmergencyStop without duplicating storage or executing untrusted third-party
Python code inside the main backend process.
"""

from __future__ import annotations

import json
import os
import re
import stat
import threading
import time
import zipfile
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

SCHEMA_VERSION = 1
_ID_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{1,63}$")
_SEMVER_RE = re.compile(r"^\d+\.\d+\.\d+$")
_SECRET_KEY_RE = re.compile(r"(api[_-]?key|password|passwd|secret|access[_-]?token|bearer)", re.I)
_SECRET_VAL_RE = re.compile(r"(sk-[A-Za-z0-9]{12,}|ghp_[A-Za-z0-9]{20,}|AIza[A-Za-z0-9_-]{20,})")
_UNSAFE_EXTS = frozenset({".exe", ".dll", ".bat", ".cmd", ".ps1", ".scr", ".msi", ".vbs", ".com"})
_MAX_ARCHIVE_BYTES = 20 * 1024 * 1024
_MAX_ARCHIVE_MEMBERS = 200
_MAX_UNCOMPRESSED_BYTES = 50 * 1024 * 1024

ALLOWED_PERMISSIONS: Set[str] = {
    "memory:read",
    "memory:write",
    "projects:read",
    "projects:write",
    "tasks:read",
    "tasks:write",
    "file:read",
    "file:write",
    "file_access",
    "pc_control",
    "pc_control:read",
    "pc_control:execute",
    "browser:automation",
    "allow_browser_automation",
    "network:access",
    "allow_web_search",
    "messaging:send",
    "allow_messaging",
    "account:external",
    "shell:execute",
    "camera:access",
    "microphone:access",
    "skills:read",
    "code:analyze",
    "candidate:propose",
}

VALID_KINDS = frozenset({"builtin_skill", "local_skill", "adapter", "specialist", "external_plugin"})
VALID_TRUST = frozenset({"trusted_builtin", "untrusted_local", "external_unverified"})


class CapabilityError(Exception):
    """Base error for capability registry operations."""


class CapabilityValidationError(CapabilityError, ValueError):
    """Raised when a capability manifest, archive, or config is invalid."""


class CapabilitySecurityError(CapabilityError, PermissionError):
    """Raised when a capability operation violates trust, permission, or safety policy."""


def _assert_no_secrets(obj: Any, path: str = "manifest") -> None:
    if isinstance(obj, dict):
        for k, v in obj.items():
            if _SECRET_KEY_RE.search(str(k)):
                raise CapabilityValidationError(f"Secret-like key rejected at {path}.{k}")
            _assert_no_secrets(v, f"{path}.{k}")
    elif isinstance(obj, list):
        for idx, item in enumerate(obj):
            _assert_no_secrets(item, f"{path}[{idx}]")
    elif isinstance(obj, str) and _SECRET_VAL_RE.search(obj):
        raise CapabilityValidationError(f"Secret-like value rejected at {path}")


@dataclass
class CapabilityManifest:
    id: str
    name: str
    version: str = "1.0.0"
    description: str = ""
    category: str = "utility"
    author: str = "LUCUS"
    source: str = "builtin"
    entry_point: str = ""
    kind: str = "builtin_skill"
    required_permissions: List[str] = field(default_factory=list)
    granted_permissions: List[str] = field(default_factory=list)
    config_schema: Dict[str, Any] = field(default_factory=dict)
    config: Dict[str, Any] = field(default_factory=dict)
    dependencies: List[str] = field(default_factory=list)
    enabled: bool = False
    trust_status: str = "trusted_builtin"
    compatibility: str = ">=0.1.0"
    installed_at: float = field(default_factory=time.time)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def validate_manifest_data(data: Dict[str, Any]) -> CapabilityManifest:
    """Validate raw manifest dictionary without executing any code."""
    if not isinstance(data, dict):
        raise CapabilityValidationError("Manifest must be a JSON object.")
    _assert_no_secrets(data)

    cid = str(data.get("id", "")).strip()
    if not _ID_RE.match(cid):
        raise CapabilityValidationError(f"Invalid capability id: {cid!r}")

    name = str(data.get("name", "")).strip()
    if not name or len(name) > 120:
        raise CapabilityValidationError("Capability name must be 1-120 characters.")

    version = str(data.get("version", "1.0.0")).strip()
    if not _SEMVER_RE.match(version):
        raise CapabilityValidationError(f"Invalid semver version: {version!r}")

    kind = str(data.get("kind", "local_skill")).strip()
    if kind not in VALID_KINDS:
        raise CapabilityValidationError(f"Unsupported capability kind: {kind!r}")

    trust = str(data.get("trust_status", "untrusted_local")).strip()
    if trust not in VALID_TRUST:
        raise CapabilityValidationError(f"Invalid trust_status: {trust!r}")

    req_perms = list(data.get("required_permissions", []) or [])
    for p in req_perms:
        if p not in ALLOWED_PERMISSIONS:
            raise CapabilityValidationError(f"Unknown required permission: {p!r}")

    granted = list(data.get("granted_permissions", []) or [])
    for p in granted:
        if p not in ALLOWED_PERMISSIONS:
            raise CapabilityValidationError(f"Unknown granted permission: {p!r}")

    deps = [str(d).strip() for d in (data.get("dependencies", []) or []) if str(d).strip()]
    if cid in deps:
        raise CapabilityValidationError(f"Capability {cid!r} cannot depend on itself.")

    # Untrusted / external capabilities always start disabled with zero granted permissions.
    is_trusted = trust == "trusted_builtin" and kind in {"builtin_skill", "adapter", "specialist"}
    return CapabilityManifest(
        id=cid,
        name=name,
        version=version,
        description=str(data.get("description", ""))[:500],
        category=str(data.get("category", "utility"))[:60],
        author=str(data.get("author", "unknown"))[:80],
        source=str(data.get("source", "local"))[:120],
        entry_point=str(data.get("entry_point", ""))[:160],
        kind=kind,
        required_permissions=req_perms,
        granted_permissions=granted if is_trusted else [],
        config_schema=dict(data.get("config_schema", {}) or {}),
        config=dict(data.get("config", {}) or {}),
        dependencies=deps,
        enabled=bool(data.get("enabled", False)) if is_trusted else False,
        trust_status=trust,
        compatibility=str(data.get("compatibility", ">=0.1.0"))[:40],
    )


def validate_archive_members(zip_path: Path) -> List[str]:
    """Validate ZIP archive entries against path traversal, symlinks, bombs, and unsafe files."""
    if not zip_path.is_file():
        raise CapabilityValidationError(f"Archive not found: {zip_path}")
    if zip_path.stat().st_size > _MAX_ARCHIVE_BYTES:
        raise CapabilitySecurityError("Archive exceeds 20 MiB compressed size limit.")
    safe_names: List[str] = []
    seen_lower: Set[str] = set()
    total_uncompressed = 0
    with zipfile.ZipFile(zip_path, "r") as zf:
        infos = zf.infolist()
        if len(infos) > _MAX_ARCHIVE_MEMBERS:
            raise CapabilitySecurityError(f"Archive exceeds {_MAX_ARCHIVE_MEMBERS} member limit.")
        for info in infos:
            fname = info.filename
            norm = fname.replace("\\", "/")
            if norm.startswith("/") or norm.startswith("//") or ".." in norm.split("/"):
                raise CapabilitySecurityError(f"Archive path traversal rejected: {fname!r}")
            if len(norm) > 1 and norm[1] == ":":
                raise CapabilitySecurityError(f"Absolute drive path rejected in archive: {fname!r}")
            low_norm = norm.lower()
            if low_norm in seen_lower:
                raise CapabilitySecurityError(f"Duplicate or case-colliding archive entry: {fname!r}")
            seen_lower.add(low_norm)
            low_base = Path(norm).name.lower()
            if (
                low_base.startswith(".env")
                or low_base.endswith((".pem", ".key", ".secret"))
                or "credentials" in low_base
                or low_base == "id_rsa"
            ):
                raise CapabilitySecurityError(f"Sensitive file rejected in archive: {fname!r}")
            # Reject POSIX symlink entries embedded in ZIP external_attr
            mode = info.external_attr >> 16
            if stat.S_ISLNK(mode):
                raise CapabilitySecurityError(f"Symlink entry rejected in archive: {fname!r}")
            ext = Path(norm).suffix.lower()
            if ext in _UNSAFE_EXTS:
                raise CapabilitySecurityError(f"Unsafe file type rejected in archive: {fname!r}")
            total_uncompressed += int(info.file_size or 0)
            if total_uncompressed > _MAX_UNCOMPRESSED_BYTES:
                raise CapabilitySecurityError("Archive exceeds 50 MiB uncompressed limit.")
            safe_names.append(norm)
    return safe_names


class CapabilityRegistry:
    """Unified, persistent capability registry with default-deny permissions and audit trail."""

    def __init__(self, store_path: Optional[Path] = None, max_history: int = 200) -> None:
        self._lock = threading.RLock()
        self._store_path = Path(store_path) if store_path is not None else None
        self._max_history = max(10, int(max_history))
        self._capabilities: Dict[str, CapabilityManifest] = {}
        self._audit: List[Dict[str, Any]] = []
        self._history: List[Dict[str, Any]] = []
        if self._store_path is not None and self._store_path.exists():
            self._load()

    def _record_audit(self, action: str, cap_id: str, detail: str = "", actor: str = "system") -> None:
        self._audit.append(
            {
                "timestamp": time.time(),
                "action": action,
                "capabilityId": cap_id,
                "actor": actor,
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
            "capabilities": {cid: cap.to_dict() for cid, cap in self._capabilities.items()},
            "audit": self._audit[-self._max_history :],
        }
        tmp = self._store_path.with_suffix(".tmp")
        bak = self._store_path.with_suffix(".bak")
        if self._store_path.exists():
            try:
                bak.write_bytes(self._store_path.read_bytes())
            except OSError:
                pass
        tmp.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        os.replace(tmp, self._store_path)

    def _load(self) -> None:
        assert self._store_path is not None
        bak = self._store_path.with_suffix(".bak")
        for candidate in (self._store_path, bak):
            if not candidate.exists():
                continue
            try:
                raw = json.loads(candidate.read_text(encoding="utf-8"))
                if not isinstance(raw, dict) or raw.get("schema_version") != SCHEMA_VERSION:
                    continue
                caps = raw.get("capabilities", {})
                if isinstance(caps, dict):
                    for cid, cdata in caps.items():
                        cap = validate_manifest_data(cdata)
                        self._capabilities[cap.id] = cap
                aud = raw.get("audit", [])
                if isinstance(aud, list):
                    self._audit = aud[-self._max_history :]
                return
            except Exception:
                continue
        # Corrupt store and no valid backup: recover cleanly to empty state and record event.
        self._capabilities = {}
        self._record_audit("store_recovered", "*", "Corrupt capability store reset to empty state.")

    def _detect_dependency_cycle(self, new_id: str, new_deps: List[str]) -> bool:
        visited: Set[str] = set()
        stack: Set[str] = set()

        def dfs(node: str) -> bool:
            if node in stack:
                return True
            if node in visited:
                return False
            visited.add(node)
            stack.add(node)
            deps = new_deps if node == new_id else (
                self._capabilities[node].dependencies if node in self._capabilities else []
            )
            for nxt in deps:
                if dfs(nxt):
                    return True
            stack.remove(node)
            return False

        return dfs(new_id)

    def register(self, manifest: CapabilityManifest, *, replace: bool = False) -> CapabilityManifest:
        with self._lock:
            if manifest.id in self._capabilities and not replace:
                raise CapabilityValidationError(f"Duplicate capability id: {manifest.id!r}")
            if self._detect_dependency_cycle(manifest.id, manifest.dependencies):
                raise CapabilityValidationError(f"Dependency cycle detected for capability {manifest.id!r}")
            if manifest.trust_status != "trusted_builtin":
                manifest.enabled = False
                manifest.granted_permissions = []
            self._capabilities[manifest.id] = manifest
            self._record_audit("register", manifest.id, f"kind={manifest.kind}, trust={manifest.trust_status}")
            self._save()
            return manifest

    def install_from_archive(self, zip_path: Path, *, actor: str = "local-user") -> CapabilityManifest:
        """Inspect and register a capability from a local ZIP without executing any code."""
        safe_members = validate_archive_members(Path(zip_path))
        if "manifest.json" not in safe_members:
            raise CapabilityValidationError("Archive missing required manifest.json.")
        with zipfile.ZipFile(zip_path, "r") as zf:
            raw_bytes = zf.read("manifest.json")
            if len(raw_bytes) > 65536:
                raise CapabilityValidationError("manifest.json exceeds 64 KiB limit.")
            data = json.loads(raw_bytes.decode("utf-8"))
        # Force external/local archive installs to remain untrusted & disabled.
        data["trust_status"] = "untrusted_local"
        data["enabled"] = False
        data["granted_permissions"] = []
        data["source"] = f"archive:{Path(zip_path).name}"
        manifest = validate_manifest_data(data)
        with self._lock:
            self.register(manifest, replace=False)
            self._record_audit("install_archive", manifest.id, f"files={len(safe_members)}", actor=actor)
            self._save()
            return manifest

    def uninstall(self, cap_id: str, *, actor: str = "local-user") -> None:
        with self._lock:
            if cap_id not in self._capabilities:
                raise KeyError(f"Unknown capability: {cap_id}")
            cap = self._capabilities[cap_id]
            if cap.trust_status == "trusted_builtin":
                raise CapabilitySecurityError(f"Built-in capability '{cap_id}' cannot be uninstalled.")
            del self._capabilities[cap_id]
            self._record_audit("uninstall", cap_id, "Removed metadata only; user data untouched.", actor=actor)
            self._save()

    def set_enabled(self, cap_id: str, enabled: bool, *, actor: str = "local-user") -> CapabilityManifest:
        with self._lock:
            if cap_id not in self._capabilities:
                raise KeyError(f"Unknown capability: {cap_id}")
            cap = self._capabilities[cap_id]
            if enabled and cap.trust_status != "trusted_builtin":
                raise CapabilitySecurityError(
                    f"Capability '{cap_id}' is '{cap.trust_status}' and cannot run inside the main process."
                )
            cap.enabled = bool(enabled)
            self._record_audit("toggle", cap_id, f"enabled={cap.enabled}", actor=actor)
            self._save()
            return cap

    def grant_permission(self, cap_id: str, permission: str, *, actor: str = "local-user") -> CapabilityManifest:
        if permission not in ALLOWED_PERMISSIONS:
            raise CapabilityValidationError(f"Unknown permission: {permission!r}")
        with self._lock:
            if cap_id not in self._capabilities:
                raise KeyError(f"Unknown capability: {cap_id}")
            cap = self._capabilities[cap_id]
            if permission not in cap.granted_permissions:
                cap.granted_permissions.append(permission)
            self._record_audit("grant_permission", cap_id, permission, actor=actor)
            self._save()
            return cap

    def revoke_permission(self, cap_id: str, permission: str, *, actor: str = "local-user") -> CapabilityManifest:
        with self._lock:
            if cap_id not in self._capabilities:
                raise KeyError(f"Unknown capability: {cap_id}")
            cap = self._capabilities[cap_id]
            cap.granted_permissions = [p for p in cap.granted_permissions if p != permission]
            self._record_audit("revoke_permission", cap_id, permission, actor=actor)
            self._save()
            return cap

    def update_config(self, cap_id: str, config: Dict[str, Any], *, actor: str = "local-user") -> CapabilityManifest:
        _assert_no_secrets(config, path="config")
        with self._lock:
            if cap_id not in self._capabilities:
                raise KeyError(f"Unknown capability: {cap_id}")
            cap = self._capabilities[cap_id]
            cap.config = dict(config)
            self._record_audit("update_config", cap_id, f"keys={sorted(config.keys())}", actor=actor)
            self._save()
            return cap

    def check_execution(self, cap_id: str, *, emergency_stop_triggered: bool = False) -> Tuple[bool, str]:
        with self._lock:
            if emergency_stop_triggered:
                self._record_history(cap_id, "blocked", "EmergencyStop is active.")
                return False, "EmergencyStop is active."
            if cap_id not in self._capabilities:
                return False, f"Unknown capability: {cap_id}"
            cap = self._capabilities[cap_id]
            if not cap.enabled:
                self._record_history(cap_id, "blocked", "Capability is disabled.")
                return False, f"Capability '{cap_id}' is disabled."
            if cap.trust_status != "trusted_builtin":
                self._record_history(cap_id, "blocked", "Untrusted capability blocked.")
                return False, f"Capability '{cap_id}' is untrusted."
            missing = [p for p in cap.required_permissions if p not in cap.granted_permissions]
            if missing:
                msg = f"Missing granted permissions: {missing}"
                self._record_history(cap_id, "denied", msg)
                return False, msg
            self._record_history(cap_id, "authorized", "Execution authorized.")
            return True, "ok"

    def _record_history(self, cap_id: str, status: str, detail: str) -> None:
        self._history.append(
            {
                "timestamp": time.time(),
                "capabilityId": cap_id,
                "status": status,
                "detail": detail[:240],
            }
        )
        if len(self._history) > self._max_history:
            self._history = self._history[-self._max_history :]

    def list_all(self) -> List[CapabilityManifest]:
        with self._lock:
            return list(self._capabilities.values())

    def get(self, cap_id: str) -> CapabilityManifest:
        with self._lock:
            if cap_id not in self._capabilities:
                raise KeyError(f"Unknown capability: {cap_id}")
            return self._capabilities[cap_id]

    def audit_log(self) -> List[Dict[str, Any]]:
        with self._lock:
            return list(self._audit)

    def execution_history(self) -> List[Dict[str, Any]]:
        with self._lock:
            return list(self._history)

    def sync_builtins(self, skills: List[Any], adapters: Optional[List[Any]] = None, specialists: Optional[List[Any]] = None) -> None:
        """Import existing built-in skills, adapters, and specialists without duplicating them."""
        with self._lock:
            for s in skills:
                cid = f"skill.{s.name}"
                if cid not in self._capabilities:
                    self.register(
                        CapabilityManifest(
                            id=cid,
                            name=s.name,
                            version=s.version,
                            description=s.description,
                            category=s.category,
                            author=s.author,
                            source="builtin_skill_manager",
                            kind="builtin_skill",
                            required_permissions=list(s.required_permissions),
                            granted_permissions=list(s.required_permissions) if s.enabled else [],
                            enabled=bool(s.enabled),
                            trust_status="trusted_builtin" if s.trusted_builtin else "untrusted_local",
                        )
                    )
            for a in adapters or []:
                cid = f"adapter.{a.adapter_id}"
                if cid not in self._capabilities:
                    self.register(
                        CapabilityManifest(
                            id=cid,
                            name=a.adapter_id,
                            version="1.0.0",
                            description=f"Background adapter supporting: {', '.join(a.supported_operations)}",
                            category="desktop_automation",
                            author="LUCUS",
                            source="builtin_adapter_registry",
                            kind="adapter",
                            required_permissions=["pc_control:execute"],
                            granted_permissions=[],
                            enabled=True,
                            trust_status="trusted_builtin",
                        )
                    )
            for sp in specialists or []:
                cid = f"specialist.{sp.specialist_id}"
                if cid not in self._capabilities:
                    self.register(
                        CapabilityManifest(
                            id=cid,
                            name=sp.name,
                            version="1.0.0",
                            description=sp.description,
                            category="specialist_agent",
                            author="LUCUS",
                            source="builtin_specialist_registry",
                            kind="specialist",
                            required_permissions=list(sp.required_permissions),
                            granted_permissions=list(sp.required_permissions) if sp.enabled else [],
                            enabled=bool(sp.enabled),
                            trust_status="trusted_builtin",
                        )
                    )
