"""Stage 9: Proactive Intelligence Engine, Persistent Scheduler, and Notifications.

SQLite-backed (schema_version=1), disabled by default, resource-aware
(3 GiB RAM reserve), EmergencyStop-gated, and restricted to registered internal
handlers (never executes arbitrary Python/shell or cloud inference).
"""

from __future__ import annotations

import json
import re
import sqlite3
import threading
import time
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

import psutil

SCHEMA_VERSION = 1
MIN_FREE_RAM_BYTES = 3 * 1024 * 1024 * 1024  # 3 GiB reserve
REGISTERED_HANDLERS = frozenset({"task_reminder", "project_review", "connector_check", "resource_check"})
VALID_PROFILES = frozenset({"disabled", "minimal", "balanced", "custom"})
VALID_PRIORITIES = frozenset({"LOW", "NORMAL", "HIGH", "CRITICAL"})
VALID_RECURRENCE = frozenset({"once", "hourly", "daily", "weekly", "interval"})

_SECRET_RE = re.compile(r"(?i)(bearer\s+[a-z0-9._\-]{8,}|gh[pousr]_[a-z0-9]{10,}|sk-[a-z0-9]{10,})")


def _sanitize_text(text: Any, *, max_len: int = 400) -> str:
    """Strip control characters and redact common credential patterns."""
    raw = str(text or "")
    cleaned = re.sub(r"[\x00-\x1f\x7f]+", " ", raw).strip()
    cleaned = _SECRET_RE.sub("[REDACTED]", cleaned)
    return cleaned[:max_len]


class ProactiveError(Exception):
    """Base error for Stage 9 proactive intelligence."""


class ProactiveSecurityError(ProactiveError, PermissionError):
    """Raised on unauthorized handler, ownership violation, or EmergencyStop."""


class ProactiveValidationError(ProactiveError, ValueError):
    """Raised on invalid schedule, event, or monitoring configuration."""


@dataclass
class MonitoringConfig:
    enabled: bool = False  # Privacy-first: always disabled by default
    paused: bool = False
    profile: str = "disabled"
    quiet_hours_start: int = 22  # 22:00 local
    quiet_hours_end: int = 7     # 07:00 local
    min_interval_s: int = 300
    allow_connector_checks: bool = False
    authorized_sources: List[str] = field(default_factory=lambda: ["tasks", "workflows"])

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


class ProactiveIntelligenceEngine:
    """Unified SQLite-backed Stage 9 Proactive Engine, Scheduler, Suggestions, & Notifications."""

    def __init__(
        self,
        db_path: Path,
        *,
        max_events: int = 500,
        max_history: int = 300,
        memory_store: Any = None,
        connector_manager: Any = None,
        pc_control: Any = None,
    ) -> None:
        self._db_path = Path(db_path)
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._max_events = max_events
        self._max_history = max_history
        self._memory_store = memory_store
        self._connector_manager = connector_manager
        self._pc_control = pc_control
        self._worker_stop = threading.Event()
        self._worker_thread: Optional[threading.Thread] = None
        self._active_job_id: Optional[str] = None
        self._last_resource_pause_reason: Optional[str] = None
        self._worker_error_count: int = 0
        self._conn = sqlite3.connect(str(self._db_path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._init_db()

    def _init_db(self) -> None:
        with self._lock, self._conn:
            self._conn.executescript(
                """
                PRAGMA journal_mode=WAL;
                CREATE TABLE IF NOT EXISTS meta (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS monitoring_config (
                    id INTEGER PRIMARY KEY CHECK (id = 1),
                    config_json TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS proactive_events (
                    event_id TEXT PRIMARY KEY,
                    event_type TEXT NOT NULL,
                    source TEXT NOT NULL,
                    owner TEXT NOT NULL,
                    dedup_key TEXT,
                    payload_json TEXT NOT NULL,
                    priority TEXT NOT NULL,
                    status TEXT NOT NULL,
                    retries INTEGER NOT NULL DEFAULT 0,
                    max_retries INTEGER NOT NULL DEFAULT 3,
                    created_at REAL NOT NULL,
                    expires_at REAL
                );
                CREATE INDEX IF NOT EXISTS idx_events_status ON proactive_events(status, created_at);
                CREATE TABLE IF NOT EXISTS scheduled_jobs (
                    job_id TEXT PRIMARY KEY,
                    owner TEXT NOT NULL,
                    name TEXT NOT NULL,
                    handler TEXT NOT NULL,
                    recurrence TEXT NOT NULL,
                    interval_s INTEGER NOT NULL,
                    next_run_at REAL NOT NULL,
                    status TEXT NOT NULL,
                    requires_approval INTEGER NOT NULL DEFAULT 0,
                    params_json TEXT NOT NULL,
                    last_run_at REAL,
                    created_at REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS suggestions (
                    suggestion_id TEXT PRIMARY KEY,
                    owner TEXT NOT NULL,
                    title TEXT NOT NULL,
                    explanation TEXT NOT NULL,
                    priority TEXT NOT NULL,
                    source TEXT NOT NULL,
                    dedup_key TEXT,
                    requires_approval INTEGER NOT NULL DEFAULT 0,
                    status TEXT NOT NULL,
                    created_at REAL NOT NULL,
                    expires_at REAL
                );
                CREATE TABLE IF NOT EXISTS notifications (
                    notification_id TEXT PRIMARY KEY,
                    owner TEXT NOT NULL,
                    title TEXT NOT NULL,
                    message TEXT NOT NULL,
                    priority TEXT NOT NULL,
                    source TEXT NOT NULL,
                    dedup_key TEXT,
                    status TEXT NOT NULL,
                    snooze_until REAL,
                    created_at REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS job_history (
                    history_id TEXT PRIMARY KEY,
                    job_id TEXT NOT NULL,
                    owner TEXT NOT NULL,
                    status TEXT NOT NULL,
                    detail TEXT NOT NULL,
                    ran_at REAL NOT NULL
                );
                """
            )
            self._conn.execute(
                "INSERT OR IGNORE INTO meta(key, value) VALUES ('schema_version', ?)",
                (str(SCHEMA_VERSION),),
            )
            row = self._conn.execute("SELECT config_json FROM monitoring_config WHERE id = 1").fetchone()
            if row is None:
                self._conn.execute(
                    "INSERT INTO monitoring_config(id, config_json) VALUES (1, ?)",
                    (json.dumps(MonitoringConfig().to_dict()),),
                )

    def close(self) -> None:
        self.stop_worker()
        with self._lock:
            self._conn.close()

    def _is_emergency_stop_active(self, override: bool = False) -> bool:
        return bool(override or (self._pc_control is not None and getattr(self._pc_control.emergency_stop, "is_triggered", False)))

    def start_worker(self, *, tick_s: float = 1.0, http_client: Any = None) -> None:
        """Start the single bounded background scheduler worker thread."""
        with self._lock:
            if self._worker_thread is not None and self._worker_thread.is_alive():
                return
            self._worker_stop.clear()

            def _loop() -> None:
                while not self._worker_stop.is_set():
                    try:
                        estop = self._is_emergency_stop_active()
                        self.run_due_jobs(emergency_stop_triggered=estop, http_client=http_client)
                        self.process_next_event(emergency_stop_triggered=estop)
                    except Exception:
                        self._worker_error_count += 1
                    self._worker_stop.wait(max(0.05, float(tick_s)))

            self._worker_thread = threading.Thread(target=_loop, name="lucus-proactive-worker", daemon=True)
            self._worker_thread.start()

    def stop_worker(self, *, timeout_s: float = 3.0) -> None:
        """Gracefully stop the background scheduler worker thread."""
        self._worker_stop.set()
        t = self._worker_thread
        if t is not None and t.is_alive():
            t.join(timeout=timeout_s)
        self._worker_thread = None

    # --- Monitoring Config ---

    def get_config(self) -> MonitoringConfig:
        with self._lock:
            row = self._conn.execute("SELECT config_json FROM monitoring_config WHERE id = 1").fetchone()
            data = json.loads(row["config_json"]) if row else {}
            return MonitoringConfig(**data)

    def update_config(
        self,
        *,
        enabled: Optional[bool] = None,
        paused: Optional[bool] = None,
        profile: Optional[str] = None,
        quiet_hours_start: Optional[int] = None,
        quiet_hours_end: Optional[int] = None,
        min_interval_s: Optional[int] = None,
        allow_connector_checks: Optional[bool] = None,
    ) -> MonitoringConfig:
        with self._lock, self._conn:
            cfg = self.get_config()
            if profile is not None:
                if profile not in VALID_PROFILES:
                    raise ProactiveValidationError(f"Invalid monitoring profile: {profile!r}")
                cfg.profile = profile
                if profile == "disabled":
                    cfg.enabled = False
            if enabled is not None:
                cfg.enabled = bool(enabled)
                if cfg.enabled and cfg.profile == "disabled":
                    cfg.profile = "minimal"
            if paused is not None:
                cfg.paused = bool(paused)
            if quiet_hours_start is not None:
                cfg.quiet_hours_start = max(0, min(23, int(quiet_hours_start)))
            if quiet_hours_end is not None:
                cfg.quiet_hours_end = max(0, min(23, int(quiet_hours_end)))
            if min_interval_s is not None:
                if int(min_interval_s) < 60:
                    raise ProactiveValidationError("Minimum polling interval is 60 seconds.")
                cfg.min_interval_s = int(min_interval_s)
            if allow_connector_checks is not None:
                cfg.allow_connector_checks = bool(allow_connector_checks)
            self._conn.execute(
                "UPDATE monitoring_config SET config_json = ? WHERE id = 1",
                (json.dumps(cfg.to_dict()),),
            )
            return cfg

    def _in_quiet_hours(self, cfg: MonitoringConfig, now_dt: Optional[datetime] = None) -> bool:
        h = (now_dt or datetime.now().astimezone()).hour
        s, e = cfg.quiet_hours_start, cfg.quiet_hours_end
        if s == e:
            return False
        if s < e:
            return s <= h < e
        return h >= s or h < e

    def has_sufficient_ram(self, *, available_bytes_override: Optional[int] = None) -> bool:
        avail = available_bytes_override if available_bytes_override is not None else psutil.virtual_memory().available
        return int(avail) >= MIN_FREE_RAM_BYTES

    # --- Event Engine ---

    def ingest_event(
        self,
        *,
        event_type: str,
        source: str,
        owner: str = "local-user",
        payload: Optional[Dict[str, Any]] = None,
        priority: str = "NORMAL",
        dedup_key: Optional[str] = None,
        ttl_s: Optional[float] = None,
    ) -> Dict[str, Any]:
        if priority not in VALID_PRIORITIES:
            raise ProactiveValidationError(f"Invalid priority: {priority!r}")
        now = time.time()
        with self._lock, self._conn:
            if dedup_key:
                existing = self._conn.execute(
                    "SELECT event_id, status FROM proactive_events WHERE dedup_key = ? AND status IN ('pending','processing','completed')",
                    (dedup_key,),
                ).fetchone()
                if existing is not None:
                    return {"eventId": existing["event_id"], "deduplicated": True, "status": existing["status"]}
            count = self._conn.execute("SELECT COUNT(*) FROM proactive_events WHERE status = 'pending'").fetchone()[0]
            if count >= self._max_events:
                raise ProactiveValidationError("Proactive event queue capacity reached.")
            eid = f"evt_{uuid.uuid4().hex[:12]}"
            exp = (now + ttl_s) if ttl_s is not None else None
            self._conn.execute(
                """
                INSERT INTO proactive_events(event_id, event_type, source, owner, dedup_key, payload_json, priority, status, created_at, expires_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, 'pending', ?, ?)
                """,
                (eid, event_type[:80], source[:80], owner, dedup_key, json.dumps(payload or {}), priority, now, exp),
            )
            return {"eventId": eid, "deduplicated": False, "status": "pending"}

    def process_next_event(self, *, fail_simulated: bool = False, emergency_stop_triggered: bool = False) -> Optional[Dict[str, Any]]:
        if self._is_emergency_stop_active(emergency_stop_triggered):
            return {"status": "blocked", "reason": "EmergencyStop active"}
        now = time.time()
        with self._lock, self._conn:
            row = self._conn.execute(
                "SELECT * FROM proactive_events WHERE status = 'pending' ORDER BY created_at ASC LIMIT 1"
            ).fetchone()
            if row is None:
                return None
            eid = row["event_id"]
            if row["expires_at"] is not None and now > float(row["expires_at"]):
                self._conn.execute("UPDATE proactive_events SET status = 'expired' WHERE event_id = ?", (eid,))
                return {"eventId": eid, "status": "expired"}
            if fail_simulated:
                retries = int(row["retries"]) + 1
                new_status = "dead_letter" if retries >= int(row["max_retries"]) else "pending"
                self._conn.execute(
                    "UPDATE proactive_events SET retries = ?, status = ? WHERE event_id = ?",
                    (retries, new_status, eid),
                )
                return {"eventId": eid, "status": new_status, "retries": retries}
            cfg = self.get_config()
            if cfg.enabled and not cfg.paused:
                self._consume_event_locked(row)
            self._conn.execute("UPDATE proactive_events SET status = 'completed' WHERE event_id = ?", (eid,))
            return {"eventId": eid, "status": "completed", "eventType": row["event_type"]}

    def _consume_event_locked(self, row: sqlite3.Row) -> None:
        etype = str(row["event_type"])
        source = _sanitize_text(row["source"], max_len=80)
        owner = str(row["owner"])
        payload = json.loads(row["payload_json"] or "{}")

        if etype in {"workflow_failed", "connector_failure", "job_failed"}:
            detail = _sanitize_text(payload.get("detail") or payload.get("error") or etype, max_len=240)
            self.notify(
                owner=owner,
                title=f"Failure in {source}",
                message=f"{etype}: {detail}",
                source=source,
                priority="HIGH" if etype == "connector_failure" else "NORMAL",
                dedup_key=f"fail_{source}_{etype}",
            )
        elif etype == "connector_revoked":
            aid = str(payload.get("account_id", ""))
            if aid:
                jobs = self._conn.execute(
                    "SELECT job_id, params_json FROM scheduled_jobs WHERE owner = ? AND handler = 'connector_check' AND status = 'active'",
                    (owner,),
                ).fetchall()
                for jr in jobs:
                    p = json.loads(jr["params_json"] or "{}")
                    if p.get("account_id") == aid:
                        self._conn.execute("UPDATE scheduled_jobs SET status = 'paused' WHERE job_id = ?", (jr["job_id"],))
            self.notify(
                owner=owner,
                title="Connector Revoked",
                message=f"Account { _sanitize_text(aid, max_len=60) } was revoked; monitoring paused.",
                source=source,
                priority="HIGH",
                dedup_key=f"revoked_{aid}",
            )
        elif etype == "task_created":
            tid = payload.get("task_id")
            title = _sanitize_text(payload.get("title", "New task"), max_len=100)
            prio = str(payload.get("priority", "medium")).lower()
            if prio in {"high", "urgent"}:
                self.create_suggestion(
                    owner=owner,
                    title=f"High-priority task: {title}",
                    explanation=f"Created task #{tid} ({prio} priority) from {source}.",
                    source=source,
                    priority="HIGH",
                    dedup_key=f"task_sug_{tid}",
                )
        elif etype == "task_completed":
            tid = payload.get("task_id")
            if tid is not None:
                self._conn.execute(
                    "UPDATE suggestions SET status = 'accepted' WHERE owner = ? AND dedup_key = ? AND status = 'pending'",
                    (owner, f"task_sug_{tid}"),
                )

    # --- Intelligent Scheduler ---

    def create_job(
        self,
        *,
        owner: str,
        name: str,
        handler: str,
        recurrence: str = "once",
        interval_s: int = 3600,
        next_run_at: Optional[float] = None,
        requires_approval: bool = False,
        params: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        if handler not in REGISTERED_HANDLERS:
            raise ProactiveSecurityError(f"Unregistered or arbitrary handler rejected: {handler!r}")
        if recurrence not in VALID_RECURRENCE:
            raise ProactiveValidationError(f"Invalid recurrence: {recurrence!r}")
        if recurrence != "once" and int(interval_s) < 60:
            raise ProactiveValidationError("Recurring interval must be >= 60 seconds.")
        now = time.time()
        jid = f"job_{uuid.uuid4().hex[:10]}"
        run_at = float(next_run_at) if next_run_at is not None else now
        with self._lock, self._conn:
            self._conn.execute(
                """
                INSERT INTO scheduled_jobs(job_id, owner, name, handler, recurrence, interval_s, next_run_at, status, requires_approval, params_json, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, 'active', ?, ?, ?)
                """,
                (jid, owner, name[:120], handler, recurrence, int(interval_s), run_at, int(bool(requires_approval)), json.dumps(params or {}), now),
            )
        return self.get_job(jid, owner=owner)

    def get_job(self, job_id: str, *, owner: str) -> Dict[str, Any]:
        with self._lock:
            row = self._conn.execute("SELECT * FROM scheduled_jobs WHERE job_id = ?", (job_id,)).fetchone()
            if row is None:
                raise KeyError(f"Unknown job: {job_id}")
            if row["owner"] != owner:
                raise ProactiveSecurityError("Cross-user scheduled job access rejected.")
            return dict(row)

    def list_jobs(self, *, owner: str) -> List[Dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM scheduled_jobs WHERE owner = ? ORDER BY created_at DESC", (owner,)
            ).fetchall()
            return [dict(r) for r in rows]

    def set_job_status(self, job_id: str, status: str, *, owner: str) -> Dict[str, Any]:
        if status not in {"active", "paused", "cancelled"}:
            raise ProactiveValidationError(f"Invalid job status: {status!r}")
        with self._lock, self._conn:
            self.get_job(job_id, owner=owner)
            self._conn.execute("UPDATE scheduled_jobs SET status = ? WHERE job_id = ?", (status, job_id))
            return self.get_job(job_id, owner=owner)

    def _dispatch_job_handler(self, row: sqlite3.Row, cfg: MonitoringConfig, *, http_client: Any = None) -> str:
        handler = str(row["handler"])
        owner = str(row["owner"])
        params = json.loads(row["params_json"] or "{}")

        if handler == "task_reminder":
            if self._memory_store is not None:
                tasks = self._memory_store.list_tasks()
                pending = [t for t in tasks if t.get("status") in {"pending", "blocked"}]
                if pending:
                    t0 = pending[0]
                    self.create_suggestion(
                        owner=owner,
                        title=f"Pending task: {t0.get('title', 'Task')}",
                        explanation=f"Task #{t0.get('id')} is currently '{t0.get('status')}'.",
                        source="lucus_memory:tasks",
                        dedup_key=f"task_sug_{t0.get('id')}",
                    )
                    self.notify(
                        owner=owner,
                        title="Task Reminder",
                        message=f"{len(pending)} unfinished task(s); next: {t0.get('title', '')}",
                        source="lucus_memory:tasks",
                        dedup_key=f"task_ntf_{row['job_id']}",
                    )
                    return f"notified_tasks={len(pending)}"
            self.notify(
                owner=owner,
                title=f"Reminder: {row['name']}",
                message="Scheduled reminder triggered.",
                source="scheduler",
                dedup_key=f"rem_{row['job_id']}",
            )
            return "reminder_notified"

        if handler == "project_review":
            projs = self._memory_store.list_projects() if self._memory_store is not None else []
            active_projs = [
                p for p in projs
                if str(p.get("status", "active")).lower() not in {"archived", "completed", "done"}
            ]
            names = ", ".join(_sanitize_text(p.get("name", ""), max_len=40) for p in active_projs[:3])
            msg = (
                f"Active local projects tracked: {len(active_projs)}" + (f" ({names})." if names else ".")
            )
            self.notify(
                owner=owner,
                title="Project Review",
                message=msg,
                source="lucus_memory:projects",
                dedup_key=f"proj_{row['job_id']}",
            )
            return f"projects={len(active_projs)}"

        if handler == "connector_check":
            if not cfg.allow_connector_checks or self._connector_manager is None:
                return "skipped_connector_disabled"
            aid = str(params.get("account_id", ""))
            tool = str(params.get("tool", "list_repos"))
            if not aid:
                return "skipped_missing_account"
            if self._is_emergency_stop_active():
                return "cancelled_emergency_stop"
            res = self._connector_manager.execute_tool(
                aid,
                actor=owner,
                tool=tool,
                params=params.get("tool_params") or {},
                pc_control=self._pc_control,
                http_client=http_client,
            )
            if self._is_emergency_stop_active():
                return "completed_before_stop"
            provider = _sanitize_text(res.get("providerId"), max_len=40)
            self.notify(
                owner=owner,
                title=f"Connector update: {provider}",
                message=f"Checked {_sanitize_text(tool, max_len=40)} on account {_sanitize_text(aid, max_len=40)} (untrusted external data).",
                source=f"connector:{provider}",
                priority="LOW",
            )
            return f"connector_ok:{tool}"

        if handler == "resource_check":
            avail_gb = round(psutil.virtual_memory().available / (1024**3), 2)
            if not self.has_sufficient_ram():
                self.notify(
                    owner=owner,
                    title="Low Free RAM Warning",
                    message=f"Available RAM ({avail_gb} GiB) is below 3 GiB reserve.",
                    source="resource_guard",
                    priority="HIGH",
                    dedup_key="low_ram_warn",
                )
            return f"free_ram_gb={avail_gb}"

        return "noop"

    def run_due_jobs(
        self,
        *,
        emergency_stop_triggered: bool = False,
        available_bytes_override: Optional[int] = None,
        http_client: Any = None,
    ) -> List[Dict[str, Any]]:
        cfg = self.get_config()
        if self._is_emergency_stop_active(emergency_stop_triggered) or not cfg.enabled or cfg.paused:
            return []
        if not self.has_sufficient_ram(available_bytes_override=available_bytes_override):
            avail_gb = round((available_bytes_override if available_bytes_override is not None else psutil.virtual_memory().available) / (1024**3), 2)
            self._last_resource_pause_reason = f"Available RAM {avail_gb} GiB < 3.0 GiB reserve"
            return [{"status": "deferred_low_ram"}]
        self._last_resource_pause_reason = None
        now = time.time()
        outcomes: List[Dict[str, Any]] = []
        with self._lock, self._conn:
            due = self._conn.execute(
                "SELECT * FROM scheduled_jobs WHERE status = 'active' AND next_run_at <= ? ORDER BY next_run_at ASC LIMIT 10",
                (now,),
            ).fetchall()
            for row in due:
                jid = row["job_id"]
                if self._is_emergency_stop_active(emergency_stop_triggered):
                    self._conn.execute(
                        "INSERT INTO job_history(history_id, job_id, owner, status, detail, ran_at) VALUES (?, ?, ?, ?, ?, ?)",
                        (f"jh_{uuid.uuid4().hex[:10]}", jid, row["owner"], "cancelled_emergency_stop", "EmergencyStop active before dispatch", now),
                    )
                    outcomes.append({"jobId": jid, "status": "cancelled_emergency_stop", "handler": row["handler"]})
                    break
                if self._worker_stop.is_set():
                    self._conn.execute(
                        "INSERT INTO job_history(history_id, job_id, owner, status, detail, ran_at) VALUES (?, ?, ?, ?, ?, ?)",
                        (f"jh_{uuid.uuid4().hex[:10]}", jid, row["owner"], "cancelled_shutdown", "Worker stopping", now),
                    )
                    outcomes.append({"jobId": jid, "status": "cancelled_shutdown", "handler": row["handler"]})
                    break
                if row["handler"] == "connector_check" and not cfg.allow_connector_checks:
                    outcomes.append({"jobId": jid, "status": "skipped_connector_disabled"})
                    continue
                self._active_job_id = jid
                try:
                    detail = self._dispatch_job_handler(row, cfg, http_client=http_client)
                    if detail == "cancelled_emergency_stop":
                        status_out = "cancelled_emergency_stop"
                    elif detail == "completed_before_stop":
                        status_out = "completed_before_stop"
                    else:
                        status_out = "completed"
                except Exception as exc:
                    detail = _sanitize_text(f"error:{type(exc).__name__}", max_len=200)
                    status_out = "failed"
                finally:
                    self._active_job_id = None
                if row["recurrence"] == "once":
                    final_job_status = "completed" if status_out == "completed_before_stop" else status_out
                    self._conn.execute(
                        "UPDATE scheduled_jobs SET status = ?, last_run_at = ? WHERE job_id = ?",
                        (final_job_status, now, jid),
                    )
                else:
                    # Missed-job policy: advance to next future slot instead of replaying a backlog
                    nxt = now + int(row["interval_s"])
                    self._conn.execute(
                        "UPDATE scheduled_jobs SET next_run_at = ?, last_run_at = ? WHERE job_id = ?",
                        (nxt, now, jid),
                    )
                self._conn.execute(
                    "INSERT INTO job_history(history_id, job_id, owner, status, detail, ran_at) VALUES (?, ?, ?, ?, ?, ?)",
                    (f"jh_{uuid.uuid4().hex[:10]}", jid, row["owner"], status_out, _sanitize_text(detail, max_len=200), now),
                )
                if status_out == "failed":
                    self.ingest_event(
                        event_type="job_failed",
                        source=f"scheduler:{row['handler']}",
                        owner=str(row["owner"]),
                        payload={"job_id": jid, "detail": detail},
                        priority="HIGH",
                        dedup_key=f"jf_{jid}_{int(now // 60)}",
                    )
                outcomes.append({"jobId": jid, "status": status_out, "handler": row["handler"], "detail": detail})
        return outcomes

    # --- Suggestions & Notifications ---

    def create_suggestion(
        self,
        *,
        owner: str,
        title: str,
        explanation: str,
        source: str,
        priority: str = "NORMAL",
        dedup_key: Optional[str] = None,
        requires_approval: bool = False,
    ) -> Dict[str, Any]:
        if priority not in VALID_PRIORITIES:
            raise ProactiveValidationError(f"Invalid priority: {priority!r}")
        now = time.time()
        with self._lock, self._conn:
            if dedup_key:
                ex = self._conn.execute(
                    "SELECT suggestion_id, status FROM suggestions WHERE dedup_key = ? AND owner = ? AND status IN ('pending','accepted','snoozed','dismissed')",
                    (dedup_key, owner),
                ).fetchone()
                if ex is not None:
                    return {"suggestionId": ex["suggestion_id"], "deduplicated": True, "status": ex["status"]}
            sid = f"sug_{uuid.uuid4().hex[:10]}"
            self._conn.execute(
                """
                INSERT INTO suggestions(suggestion_id, owner, title, explanation, priority, source, dedup_key, requires_approval, status, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'pending', ?)
                """,
                (
                    sid,
                    owner,
                    _sanitize_text(title, max_len=140),
                    _sanitize_text(explanation, max_len=500),
                    priority,
                    _sanitize_text(source, max_len=80),
                    dedup_key,
                    int(bool(requires_approval)),
                    now,
                ),
            )
            return {"suggestionId": sid, "deduplicated": False, "status": "pending"}

    def act_on_suggestion(self, suggestion_id: str, action: str, *, owner: str) -> Dict[str, Any]:
        if action not in {"accept", "dismiss", "snooze"}:
            raise ProactiveValidationError(f"Invalid suggestion action: {action!r}")
        status_map = {"accept": "accepted", "dismiss": "dismissed", "snooze": "snoozed"}
        with self._lock, self._conn:
            row = self._conn.execute("SELECT * FROM suggestions WHERE suggestion_id = ?", (suggestion_id,)).fetchone()
            if row is None:
                raise KeyError(f"Unknown suggestion: {suggestion_id}")
            if row["owner"] != owner:
                raise ProactiveSecurityError("Cross-user suggestion access rejected.")
            self._conn.execute(
                "UPDATE suggestions SET status = ? WHERE suggestion_id = ?",
                (status_map[action], suggestion_id),
            )
            return {"suggestionId": suggestion_id, "status": status_map[action], "requiresApproval": bool(row["requires_approval"])}

    def list_suggestions(self, *, owner: str) -> List[Dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM suggestions WHERE owner = ? ORDER BY created_at DESC LIMIT 100", (owner,)
            ).fetchall()
            return [dict(r) for r in rows]

    def notify(
        self,
        *,
        owner: str,
        title: str,
        message: str,
        source: str,
        priority: str = "NORMAL",
        dedup_key: Optional[str] = None,
        now_dt: Optional[datetime] = None,
    ) -> Dict[str, Any]:
        if priority not in VALID_PRIORITIES:
            raise ProactiveValidationError(f"Invalid priority: {priority!r}")
        cfg = self.get_config()
        quiet = self._in_quiet_hours(cfg, now_dt=now_dt) and priority != "CRITICAL"
        status = "queued_quiet_hours" if quiet else "unread"
        now = time.time()
        with self._lock, self._conn:
            if dedup_key:
                ex = self._conn.execute(
                    "SELECT notification_id, status FROM notifications WHERE dedup_key = ? AND owner = ? AND status IN ('unread','queued_quiet_hours')",
                    (dedup_key, owner),
                ).fetchone()
                if ex is not None:
                    return {"notificationId": ex["notification_id"], "deduplicated": True, "status": ex["status"]}
            nid = f"ntf_{uuid.uuid4().hex[:10]}"
            self._conn.execute(
                """
                INSERT INTO notifications(notification_id, owner, title, message, priority, source, dedup_key, status, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    nid,
                    owner,
                    _sanitize_text(title, max_len=140),
                    _sanitize_text(message, max_len=500),
                    priority,
                    _sanitize_text(source, max_len=80),
                    dedup_key,
                    status,
                    now,
                ),
            )
            return {"notificationId": nid, "deduplicated": False, "status": status}

    def update_notification(self, notification_id: str, action: str, *, owner: str, snooze_s: int = 1800) -> Dict[str, Any]:
        if action not in {"read", "dismiss", "snooze"}:
            raise ProactiveValidationError(f"Invalid notification action: {action!r}")
        status_map = {"read": "read", "dismiss": "dismissed", "snooze": "snoozed"}
        snooze_until = (time.time() + snooze_s) if action == "snooze" else None
        with self._lock, self._conn:
            row = self._conn.execute("SELECT * FROM notifications WHERE notification_id = ?", (notification_id,)).fetchone()
            if row is None:
                raise KeyError(f"Unknown notification: {notification_id}")
            if row["owner"] != owner:
                raise ProactiveSecurityError("Cross-user notification access rejected.")
            self._conn.execute(
                "UPDATE notifications SET status = ?, snooze_until = ? WHERE notification_id = ?",
                (status_map[action], snooze_until, notification_id),
            )
            return {"notificationId": notification_id, "status": status_map[action]}

    def list_notifications(self, *, owner: str) -> List[Dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM notifications WHERE owner = ? ORDER BY created_at DESC LIMIT 100", (owner,)
            ).fetchall()
            return [dict(r) for r in rows]

    def list_history(self, *, owner: str, limit: int = 50) -> List[Dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM job_history WHERE owner = ? ORDER BY ran_at DESC LIMIT ?",
                (owner, max(1, min(int(limit), 200))),
            ).fetchall()
            return [dict(r) for r in rows]

    def list_events(self, *, owner: str, limit: int = 50) -> List[Dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM proactive_events WHERE owner = ? ORDER BY created_at DESC LIMIT ?",
                (owner, max(1, min(int(limit), 200))),
            ).fetchall()
            return [dict(r) for r in rows]

    def status_summary(self, *, owner: str) -> Dict[str, Any]:
        cfg = self.get_config()
        with self._lock:
            jobs = self._conn.execute("SELECT COUNT(*) FROM scheduled_jobs WHERE owner = ? AND status = 'active'", (owner,)).fetchone()[0]
            sugs = self._conn.execute("SELECT COUNT(*) FROM suggestions WHERE owner = ? AND status = 'pending'", (owner,)).fetchone()[0]
            notifs = self._conn.execute("SELECT COUNT(*) FROM notifications WHERE owner = ? AND status = 'unread'", (owner,)).fetchone()[0]
            evts = self._conn.execute("SELECT COUNT(*) FROM proactive_events WHERE owner = ? AND status = 'pending'", (owner,)).fetchone()[0]
            t = self._worker_thread
            worker_running = bool(t is not None and t.is_alive())
        return {
            "config": cfg.to_dict(),
            "activeJobs": jobs,
            "pendingSuggestions": sugs,
            "unreadNotifications": notifs,
            "pendingEvents": evts,
            "sufficientRam": self.has_sufficient_ram(),
            "workerRunning": worker_running,
            "workerThreadName": t.name if worker_running and t is not None else None,
            "emergencyStopTriggered": self._is_emergency_stop_active(),
            "lastResourcePauseReason": self._last_resource_pause_reason,
            "workerErrorCount": self._worker_error_count,
        }
