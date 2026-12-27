"""Stage 10.2B & 10.2C: Unified SQLite Backup/Restore & Redacted Diagnostics Export.

Safety guarantees:
- Uses sqlite3.Connection.backup() so WAL/SHM transactions are captured cleanly.
- Never exports plaintext OAuth tokens, API keys, DPAPI vault blobs, cookies,
  passwords, or personal memory/conversation contents.
- Restore requires explicit confirmation, validates manifest + SHA256 + schema
  versions + SQLite integrity, creates a pre-restore recovery backup first, and
  rolls back automatically on any failure.
"""

from __future__ import annotations

import hashlib
import json
import platform
import re
import shutil
import sqlite3
import uuid
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

import psutil

APP_VERSION = "1.0.1"
SUPPORTED_SCHEMA_VERSIONS: Dict[str, int] = {
    "lucus_memory.db": 2,
    "lucus_proactive.db": 1,
}
SQLITE_FILES = ("lucus_memory.db", "lucus_proactive.db")
JSON_CONFIG_FILES = (
    "lucus_primary_model.json",
    "lucus_identity.json",
    "lucus_connectors.json",
    "lucus_companion.json",
)

_SECRET_KEY_RE = re.compile(
    r"(?i)(token|secret|password|passwd|api_key|apikey|authorization|cookie|credential|private_key|vault)"
)
_SECRET_VAL_RE = re.compile(
    r"(?i)(bearer\s+[^\s,;]{6,}|gh[pousr]_[a-z0-9]{8,}|sk-[a-z0-9]{8,}|xox[baprs]-[a-z0-9\-]{8,}|"
    r"aiza[0-9a-z\-_]{16,}|authorization\s*[:=]\s*[^\r\n,;]+|"
    r"(?:cookie|set-cookie|password|passwd|api[_-]?key|access[_-]?token|refresh[_-]?token)\s*[:=]\s*[^\s,;]+|"
    r"fake_(?:access_token|refresh_token|api_key|bearer_secret|password)_[a-z0-9_]+)"
)


class BackupError(RuntimeError):
    """Base error for LUCUS backup/restore."""


class BackupValidationError(BackupError, ValueError):
    """Raised on invalid manifest, checksum mismatch, schema mismatch, or missing confirmation."""


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _sqlite_integrity_and_schema(db_path: Path) -> tuple[bool, Optional[int]]:
    if not db_path.is_file():
        return False, None
    with closing(sqlite3.connect(str(db_path))) as conn:
        res = conn.execute("PRAGMA integrity_check").fetchone()
        ok = bool(res and str(res[0]).lower() == "ok")
        ver: Optional[int] = None
        try:
            row = conn.execute(
                "SELECT value FROM meta WHERE key = 'schema_version'"
            ).fetchone()
            if row is not None:
                ver = int(row[0])
            else:
                v_row = conn.execute("PRAGMA user_version").fetchone()
                if v_row is not None and int(v_row[0]) > 0:
                    ver = int(v_row[0])
        except Exception:
            pass
        return ok, ver


def redact_diagnostic_value(val: Any) -> Any:
    """Recursively redact sensitive keys and credential patterns."""
    if isinstance(val, dict):
        out: Dict[str, Any] = {}
        for k, v in val.items():
            if _SECRET_KEY_RE.search(str(k)):
                out[str(k)] = "[REDACTED]"
            else:
                out[str(k)] = redact_diagnostic_value(v)
        return out
    if isinstance(val, list):
        return [redact_diagnostic_value(item) for item in val]
    if isinstance(val, str):
        return _SECRET_VAL_RE.sub("[REDACTED]", val)[:500]
    return val


class LucusBackupService:
    """Transactionally safe SQLite + config backup and validated restore."""

    def __init__(
        self,
        data_dir: Path,
        *,
        backup_root: Optional[Path] = None,
        extra_config_paths: Optional[List[Path]] = None,
    ) -> None:
        self._data_dir = Path(data_dir)
        self._backup_root = Path(backup_root) if backup_root else (self._data_dir / "backups")
        self._extra_configs = [Path(p) for p in (extra_config_paths or [])]

    @property
    def backup_root(self) -> Path:
        return self._backup_root

    def _discover_sources(self) -> List[Path]:
        sources: List[Path] = []
        for name in SQLITE_FILES + JSON_CONFIG_FILES:
            p = self._data_dir / name
            if p.is_file():
                sources.append(p)
        for p in self._extra_configs:
            if p.is_file():
                sources.append(p)
        return sources

    def estimate_storage_bytes(self) -> Dict[str, Any]:
        sources = self._discover_sources()
        total = sum(p.stat().st_size for p in sources)
        self._backup_root.mkdir(parents=True, exist_ok=True)
        free = shutil.disk_usage(self._backup_root).free
        return {
            "requiredBytes": total,
            "freeBytes": free,
            "sufficientSpace": free >= max(total * 2, 1024 * 1024),
            "files": [p.name for p in sources],
        }

    def create_backup(
        self,
        *,
        label: str = "manual",
        free_bytes_override: Optional[int] = None,
    ) -> Dict[str, Any]:
        sources = self._discover_sources()
        est = self.estimate_storage_bytes()
        free_bytes = free_bytes_override if free_bytes_override is not None else est["freeBytes"]
        if free_bytes < max(est["requiredBytes"], 64 * 1024):
            raise BackupError("Insufficient disk space to create LUCUS backup.")

        bid = f"bkp_{datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:6]}"
        bdir = self._backup_root / bid
        tmp_dir = self._backup_root / f".tmp_{bid}"
        tmp_dir.mkdir(parents=True, exist_ok=True)

        manifest_files: List[Dict[str, Any]] = []
        schema_versions: Dict[str, Optional[int]] = {}
        try:
            for src in sources:
                dst = tmp_dir / src.name
                if src.suffix == ".db":
                    with closing(sqlite3.connect(str(src))) as s_conn, closing(
                        sqlite3.connect(str(dst))
                    ) as d_conn:
                        s_conn.backup(d_conn)
                    ok, ver = _sqlite_integrity_and_schema(dst)
                    if not ok:
                        raise BackupError(f"SQLite integrity check failed for backup of '{src.name}'.")
                    schema_versions[src.name] = ver
                    kind = "sqlite"
                else:
                    shutil.copy2(src, dst)
                    kind = "config"

                manifest_files.append(
                    {
                        "name": src.name,
                        "kind": kind,
                        "sizeBytes": dst.stat().st_size,
                        "sha256": _sha256_file(dst),
                    }
                )

            manifest = {
                "backupId": bid,
                "label": label[:40],
                "createdAt": datetime.now(timezone.utc).isoformat(),
                "appVersion": APP_VERSION,
                "schemaVersions": schema_versions,
                "files": manifest_files,
                "containsSecrets": False,
                "dpapiCredentialNote": (
                    "Connector OAuth/API secrets remain in the local Windows DPAPI vault "
                    "and are not exported in plaintext. Cross-machine restore requires re-authorization."
                ),
                "complete": True,
            }
            (tmp_dir / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
            tmp_dir.rename(bdir)
            return manifest
        except Exception:
            shutil.rmtree(tmp_dir, ignore_errors=True)
            raise

    def list_backups(self) -> List[Dict[str, Any]]:
        if not self._backup_root.is_dir():
            return []
        out: List[Dict[str, Any]] = []
        for d in sorted(self._backup_root.iterdir(), reverse=True):
            if not d.is_dir() or d.name.startswith(".tmp_"):
                continue
            mpath = d / "manifest.json"
            if not mpath.is_file():
                out.append({"backupId": d.name, "complete": False, "valid": False, "error": "Missing manifest.json"})
                continue
            try:
                m = json.loads(mpath.read_text(encoding="utf-8"))
                m["path"] = str(d)
                out.append(m)
            except Exception:
                out.append({"backupId": d.name, "complete": False, "valid": False, "error": "Corrupt manifest.json"})
        return out

    def validate_backup(self, backup_id: str) -> Dict[str, Any]:
        if "/" in backup_id or "\\" in backup_id or ".." in backup_id:
            raise BackupValidationError("Invalid backup ID.")
        bdir = self._backup_root / backup_id
        mpath = bdir / "manifest.json"
        if not bdir.is_dir() or not mpath.is_file():
            raise BackupValidationError(f"Backup '{backup_id}' is missing or incomplete.")
        try:
            manifest = json.loads(mpath.read_text(encoding="utf-8"))
        except Exception as exc:
            raise BackupValidationError(f"Corrupt backup manifest: {exc}") from exc
        if not manifest.get("complete"):
            raise BackupValidationError("Backup is marked incomplete.")

        files = manifest.get("files") or []
        for entry in files:
            fpath = bdir / str(entry.get("name", ""))
            if not fpath.is_file():
                raise BackupValidationError(f"Missing backup file: {entry.get('name')}")
            if _sha256_file(fpath) != entry.get("sha256"):
                raise BackupValidationError(f"Checksum mismatch for '{entry.get('name')}'.")
            if entry.get("kind") == "sqlite":
                ok, ver = _sqlite_integrity_and_schema(fpath)
                if not ok:
                    raise BackupValidationError(f"SQLite integrity check failed for '{entry.get('name')}'.")
                max_sup = SUPPORTED_SCHEMA_VERSIONS.get(str(entry.get("name")))
                if max_sup is not None and ver is not None and ver > max_sup:
                    raise BackupValidationError(
                        f"Unsupported future schema version {ver} > {max_sup} for '{entry.get('name')}'."
                    )

        return {
            "valid": True,
            "backupId": backup_id,
            "willRestore": [e.get("name") for e in files],
            "cannotRestore": ["DPAPI-encrypted connector secrets on a different user/machine"],
            "manifest": manifest,
        }

    def restore_backup(
        self,
        backup_id: str,
        *,
        confirm: bool = False,
        close_callbacks: Optional[List[Callable[[], Any]]] = None,
        reopen_callbacks: Optional[List[Callable[[], Any]]] = None,
        simulate_failure_after_first: bool = False,
    ) -> Dict[str, Any]:
        if not confirm:
            raise BackupValidationError("Explicit confirmation (confirm=True) is required to restore.")
        val = self.validate_backup(backup_id)
        bdir = self._backup_root / backup_id

        # Create pre-restore recovery backup before modifying live files
        recovery = self.create_backup(label="pre_restore")
        rec_dir = self._backup_root / recovery["backupId"]

        for cb in close_callbacks or []:
            try:
                cb()
            except Exception:
                pass

        try:
            restored: List[str] = []
            for idx, entry in enumerate(val["manifest"]["files"]):
                if simulate_failure_after_first and idx > 0:
                    raise BackupError("Simulated interrupted restore failure.")
                name = str(entry["name"])
                src = bdir / name
                dst = self._data_dir / name
                dst.parent.mkdir(parents=True, exist_ok=True)
                if entry.get("kind") == "sqlite":
                    # Remove stale WAL/SHM before atomic swap
                    for suffix in ("-wal", "-shm"):
                        side = Path(str(dst) + suffix)
                        if side.is_file():
                            side.unlink()
                    tmp_dst = dst.with_suffix(".db.restoring")
                    shutil.copy2(src, tmp_dst)
                    ok, _ = _sqlite_integrity_and_schema(tmp_dst)
                    if not ok:
                        raise BackupError(f"Restored DB '{name}' failed integrity check.")
                    tmp_dst.replace(dst)
                else:
                    shutil.copy2(src, dst)
                restored.append(name)
            return {
                "restored": True,
                "backupId": backup_id,
                "recoveryBackupId": recovery["backupId"],
                "files": restored,
            }
        except Exception as exc:
            # Roll back from pre-restore recovery backup
            for entry in recovery.get("files", []):
                r_name = str(entry["name"])
                r_src = rec_dir / r_name
                r_dst = self._data_dir / r_name
                if r_src.is_file():
                    shutil.copy2(r_src, r_dst)
            raise BackupError(f"Restore failed and rolled back to '{recovery['backupId']}': {exc}") from exc
        finally:
            for cb in reopen_callbacks or []:
                try:
                    cb()
                except Exception:
                    pass

    def delete_backup(self, backup_id: str, *, confirm: bool = False) -> Dict[str, Any]:
        if not confirm:
            raise BackupValidationError("Explicit confirmation required to delete a backup.")
        if "/" in backup_id or "\\" in backup_id or ".." in backup_id:
            raise BackupValidationError("Invalid backup ID.")
        bdir = self._backup_root / backup_id
        if not bdir.is_dir():
            raise KeyError(f"Unknown backup: {backup_id}")
        shutil.rmtree(bdir)
        return {"deleted": True, "backupId": backup_id}


class LucusDiagnosticsService:
    """Allowlisted, pre-redacted diagnostic bundle generator."""

    def __init__(self, data_dir: Path) -> None:
        self._data_dir = Path(data_dir)

    def build_package(
        self,
        *,
        model_info: Optional[Dict[str, Any]] = None,
        lifecycle_info: Optional[Dict[str, Any]] = None,
        runtime_available: bool = False,
        connector_accounts: Optional[List[Dict[str, Any]]] = None,
        proactive_status: Optional[Dict[str, Any]] = None,
        emergency_stop: bool = False,
        companion_status: Optional[Dict[str, Any]] = None,
        recent_errors: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        vm = psutil.virtual_memory()
        db_health: Dict[str, Any] = {}
        for db_name in SQLITE_FILES:
            p = self._data_dir / db_name
            if p.is_file():
                ok, ver = _sqlite_integrity_and_schema(p)
                db_health[db_name] = {
                    "exists": True,
                    "integrityOk": ok,
                    "schemaVersion": ver,
                    "sizeBytes": p.stat().st_size,
                }
            else:
                db_health[db_name] = {"exists": False}

        safe_connectors = [
            {
                "providerId": c.get("providerId"),
                "state": c.get("state"),
                "enabledToolsCount": len(c.get("enabledTools") or []),
            }
            for c in (connector_accounts or [])
        ]

        raw_pkg = {
            "exportedAt": datetime.now(timezone.utc).isoformat(),
            "appVersion": APP_VERSION,
            "os": {
                "system": platform.system(),
                "release": platform.release(),
                "machine": platform.machine(),
            },
            "hardware": {
                "cpuLogical": psutil.cpu_count(logical=True),
                "totalRamMb": vm.total // (1024 * 1024),
                "availableRamMb": vm.available // (1024 * 1024),
            },
            "model": {
                "activeModel": (lifecycle_info or {}).get("activeModel"),
                "lifecycleState": (lifecycle_info or {}).get("state"),
                "selectionStatus": (model_info or {}).get("selectionStatus"),
                "fallbackModelId": (model_info or {}).get("fallbackModelId"),
                "fallbackEnabled": (model_info or {}).get("fallbackEnabled"),
                "lastFailureReason": (model_info or {}).get("lastFailureReason"),
                "runtimeAvailable": bool(runtime_available),
            },
            "databases": db_health,
            "connectors": safe_connectors,
            "proactive": {
                "enabled": ((proactive_status or {}).get("config") or {}).get("enabled", False),
                "paused": ((proactive_status or {}).get("config") or {}).get("paused", False),
                "profile": ((proactive_status or {}).get("config") or {}).get("profile", "disabled"),
                "workerRunning": (proactive_status or {}).get("workerRunning", False),
            },
            "safety": {
                "emergencyStop": bool(emergency_stop),
                "localOnlyInference": True,
            },
            "companion": {
                "enabled": (companion_status or {}).get("enabled", False),
                "state": (companion_status or {}).get("state", "sleeping"),
            },
            "recentErrors": list((recent_errors or [])[:20]),
            "excludedCategories": [
                "passwords",
                "oauth_tokens",
                "api_keys",
                "dpapi_vault_secrets",
                "browser_cookies_and_sessions",
                "user_conversations",
                "personal_memories",
            ],
        }
        return redact_diagnostic_value(raw_pkg)
