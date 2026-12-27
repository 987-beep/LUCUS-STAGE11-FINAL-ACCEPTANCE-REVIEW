"""Stage 4.2 / Milestone 5.5: Advanced Persistent SQLite/FTS5 Personal Memory.

Extends the existing single SQLite database (no parallel DB) with:
- Forward-only v1 -> v2 migration with automatic ``.backup()`` snapshot.
- Foreign-key enforcement (``PRAGMA foreign_keys = ON``) and ``integrity_check()``.
- 10 structured memory categories, provenance, confidence, importance, archive/restore.
- Normalized ``projects``, ``tasks``, ``milestones``, and ``memory_candidates`` tables.
- Bounded FTS5 retrieval with project/category isolation and total char budget.
- Strict secret rejection and untrusted ``<memory_context>`` delimiting.
"""

from __future__ import annotations

import json
import re
import sqlite3
from contextlib import closing
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

SCHEMA_VERSION = 3

VALID_PROVENANCE = frozenset({
    "user_explicit",
    "session_summary",
    "user_correction",
    "confirmed_decision",
    "confirmed_task",
})

VALID_CATEGORIES = frozenset({
    "user_preference",
    "user_instruction",
    "project",
    "task",
    "decision",
    "milestone",
    "progress",
    "pending_item",
    "session_summary",
    "general_fact",
})

VALID_TASK_STATUSES = frozenset({
    "pending",
    "in_progress",
    "blocked",
    "completed",
    "cancelled",
})

VALID_TASK_PRIORITIES = frozenset({"low", "medium", "high", "critical"})

_SECRET_PATTERNS = (
    re.compile(r"sk-[A-Za-z0-9_-]{12,}"),
    re.compile(r"AIza[0-9A-Za-z\-_]{20,}"),
    re.compile(r"xox[baprs]-[0-9A-Za-z\-]{10,}"),
    re.compile(r"ghp_[A-Za-z0-9]{16,}"),
    re.compile(r"AKIA[0-9A-Z]{16}"),
    re.compile(r"bearer\s+[A-Za-z0-9._-]{16,}", re.IGNORECASE),
)


class MemorySecurityError(ValueError):
    """Raised when attempting to store disallowed secrets in personal memory."""


class DuplicateMemoryError(ValueError):
    """Raised when an identical active memory already exists in the same scope."""


@dataclass(slots=True)
class MemoryRecord:
    id: int
    content: str
    provenance: str
    created_at: str
    updated_at: str
    category: str = "general_fact"
    title: str = ""
    project_id: Optional[int] = None
    related_ids: List[int] = field(default_factory=list)
    confidence: float = 1.0
    importance: int = 3
    review_at: Optional[str] = None
    status: str = "active"


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _check_secrets(*texts: str) -> None:
    for text in texts:
        if text and any(pat.search(text) for pat in _SECRET_PATTERNS):
            raise MemorySecurityError("Refusing to store secret/token in personal memory.")


def format_memory_context(records: List[MemoryRecord], *, max_chars: int = 2400) -> str:
    """Wrap retrieved memories as untrusted data inside ``<memory_context>`` with a size cap."""
    if not records:
        return ""
    lines: List[str] = []
    total = 0
    for r in records:
        prefix = f"[{r.category} | {r.provenance} @ {r.updated_at}] "
        label = f"{r.title}: " if r.title else ""
        line = f"- {prefix}{label}{r.content}"
        if total + len(line) + 1 > max_chars and lines:
            break
        lines.append(line)
        total += len(line) + 1
    return "<memory_context>\n" + "\n".join(lines) + "\n</memory_context>"


class LucusMemoryStore:
    """SQLite/FTS5 personal memory store with backup-before-migrate."""

    def __init__(self, db_path: Path | str) -> None:
        self._db_path = Path(db_path)
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        self._migrate()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self._db_path), timeout=10.0)
        conn.execute("PRAGMA foreign_keys = ON")
        return conn

    def backup_to(self, backup_path: Path | str) -> Path:
        dst = Path(backup_path)
        dst.parent.mkdir(parents=True, exist_ok=True)
        with closing(self._connect()) as src_conn, closing(sqlite3.connect(str(dst))) as dst_conn:
            src_conn.backup(dst_conn)
        return dst

    def integrity_check(self) -> str:
        with closing(self._connect()) as conn:
            row = conn.execute("PRAGMA integrity_check").fetchone()
            return str(row[0]) if row else "unknown"

    def _migrate(self) -> None:
        if self._db_path.exists() and self._db_path.stat().st_size > 0:
            self.backup_to(self._db_path.with_suffix(".bak"))
        with closing(self._connect()) as conn:
            conn.execute(
                "CREATE TABLE IF NOT EXISTS schema_version (version INTEGER NOT NULL)"
            )
            row = conn.execute("SELECT version FROM schema_version LIMIT 1").fetchone()
            current = row[0] if row else 0
            if current < 1:
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS memories (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        content TEXT NOT NULL,
                        provenance TEXT NOT NULL,
                        created_at TEXT NOT NULL,
                        updated_at TEXT NOT NULL
                    )
                    """
                )
                conn.execute(
                    """
                    CREATE VIRTUAL TABLE IF NOT EXISTS memories_fts
                    USING fts5(content, content='memories', content_rowid='id')
                    """
                )
                conn.execute("DELETE FROM schema_version")
                conn.execute("INSERT INTO schema_version (version) VALUES (1)")
                current = 1

            if current < 2:
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS projects (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        name TEXT NOT NULL UNIQUE,
                        description TEXT NOT NULL DEFAULT '',
                        objectives TEXT NOT NULL DEFAULT '',
                        status TEXT NOT NULL DEFAULT 'active',
                        started_at TEXT NOT NULL,
                        last_activity_at TEXT NOT NULL
                    )
                    """
                )
                existing_cols = {
                    r[1] for r in conn.execute("PRAGMA table_info(memories)").fetchall()
                }
                alter_defs = [
                    ("category", "TEXT NOT NULL DEFAULT 'general_fact'"),
                    ("title", "TEXT NOT NULL DEFAULT ''"),
                    ("project_id", "INTEGER REFERENCES projects(id) ON DELETE SET NULL"),
                    ("related_ids", "TEXT NOT NULL DEFAULT '[]'"),
                    ("confidence", "REAL NOT NULL DEFAULT 1.0"),
                    ("importance", "INTEGER NOT NULL DEFAULT 3"),
                    ("review_at", "TEXT"),
                    ("status", "TEXT NOT NULL DEFAULT 'active'"),
                ]
                for col, ddl in alter_defs:
                    if col not in existing_cols:
                        conn.execute(f"ALTER TABLE memories ADD COLUMN {col} {ddl}")

                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS tasks (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        project_id INTEGER REFERENCES projects(id) ON DELETE SET NULL,
                        title TEXT NOT NULL,
                        description TEXT NOT NULL DEFAULT '',
                        priority TEXT NOT NULL DEFAULT 'medium',
                        status TEXT NOT NULL DEFAULT 'pending',
                        depends_on TEXT NOT NULL DEFAULT '[]',
                        notes TEXT NOT NULL DEFAULT '',
                        verified_completed INTEGER NOT NULL DEFAULT 0,
                        created_at TEXT NOT NULL,
                        updated_at TEXT NOT NULL
                    )
                    """
                )
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS milestones (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        project_id INTEGER REFERENCES projects(id) ON DELETE SET NULL,
                        name TEXT NOT NULL,
                        status TEXT NOT NULL DEFAULT 'pending',
                        completed_at TEXT,
                        evidence TEXT NOT NULL DEFAULT ''
                    )
                    """
                )
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS memory_candidates (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        category TEXT NOT NULL DEFAULT 'general_fact',
                        title TEXT NOT NULL DEFAULT '',
                        content TEXT NOT NULL,
                        provenance TEXT NOT NULL DEFAULT 'session_summary',
                        project_id INTEGER REFERENCES projects(id) ON DELETE SET NULL,
                        status TEXT NOT NULL DEFAULT 'pending',
                        created_at TEXT NOT NULL
                    )
                    """
                )
                conn.execute("DELETE FROM schema_version")
                conn.execute("INSERT INTO schema_version (version) VALUES (2)")
                current = 2

            if current < 3:
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS conversations (
                        id TEXT PRIMARY KEY,
                        title TEXT NOT NULL,
                        status TEXT NOT NULL DEFAULT 'active',
                        model_id TEXT NOT NULL DEFAULT '',
                        created_at TEXT NOT NULL,
                        updated_at TEXT NOT NULL
                    )
                    """
                )
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS conversation_messages (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        conversation_id TEXT NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
                        role TEXT NOT NULL,
                        content TEXT NOT NULL,
                        model_id TEXT NOT NULL DEFAULT '',
                        workflow_id TEXT,
                        incomplete INTEGER NOT NULL DEFAULT 0,
                        created_at TEXT NOT NULL
                    )
                    """
                )
                conn.execute(
                    "CREATE INDEX IF NOT EXISTS idx_conv_msgs_conv_id "
                    "ON conversation_messages(conversation_id, id)"
                )
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS conversation_summaries (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        conversation_id TEXT NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
                        summary_text TEXT NOT NULL,
                        from_message_id INTEGER NOT NULL,
                        to_message_id INTEGER NOT NULL,
                        derived_untrusted INTEGER NOT NULL DEFAULT 1,
                        created_at TEXT NOT NULL
                    )
                    """
                )
                conn.execute("DELETE FROM schema_version")
                conn.execute(
                    "INSERT INTO schema_version (version) VALUES (?)",
                    (SCHEMA_VERSION,),
                )
            conn.commit()

    def _row_to_record(self, r: tuple[Any, ...]) -> MemoryRecord:
        try:
            rel = json.loads(r[8]) if r[8] else []
            if not isinstance(rel, list):
                rel = []
        except Exception:
            rel = []
        return MemoryRecord(
            id=int(r[0]),
            content=str(r[1]),
            provenance=str(r[2]),
            created_at=str(r[3]),
            updated_at=str(r[4]),
            category=str(r[5]),
            title=str(r[6]),
            project_id=int(r[7]) if r[7] is not None else None,
            related_ids=[int(x) for x in rel if isinstance(x, int)],
            confidence=float(r[9]),
            importance=int(r[10]),
            review_at=str(r[11]) if r[11] is not None else None,
            status=str(r[12]),
        )

    _SELECT_COLS = (
        "id, content, provenance, created_at, updated_at, category, title, "
        "project_id, related_ids, confidence, importance, review_at, status"
    )

    def add(
        self,
        content: str,
        *,
        provenance: str = "user_explicit",
        category: str = "general_fact",
        title: str = "",
        project_id: Optional[int] = None,
        related_ids: Optional[List[int]] = None,
        confidence: float = 1.0,
        importance: int = 3,
        review_at: Optional[str] = None,
        allow_duplicate: bool = False,
    ) -> int:
        if provenance not in VALID_PROVENANCE:
            raise ValueError(f"Invalid provenance: {provenance}")
        if category not in VALID_CATEGORIES:
            raise ValueError(f"Invalid category: {category}")
        _check_secrets(content, title)
        clean_content = content.strip()
        if not clean_content:
            raise ValueError("Memory content cannot be empty.")
        conf = max(0.0, min(1.0, float(confidence)))
        imp = max(1, min(5, int(importance)))
        rel_json = json.dumps([int(x) for x in (related_ids or [])])
        now = _utc_now()
        with closing(self._connect()) as conn:
            if not allow_duplicate:
                dup = conn.execute(
                    "SELECT id FROM memories WHERE status = 'active' AND category = ? "
                    "AND IFNULL(project_id, -1) = ? AND LOWER(TRIM(content)) = LOWER(?)",
                    (category, project_id if project_id is not None else -1, clean_content),
                ).fetchone()
                if dup is not None:
                    raise DuplicateMemoryError(
                        f"Duplicate active memory already exists (id={dup[0]})."
                    )
            cur = conn.execute(
                "INSERT INTO memories (content, provenance, created_at, updated_at, "
                "category, title, project_id, related_ids, confidence, importance, review_at, status) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'active')",
                (
                    clean_content,
                    provenance,
                    now,
                    now,
                    category,
                    title.strip()[:120],
                    project_id,
                    rel_json,
                    conf,
                    imp,
                    review_at,
                ),
            )
            rowid = int(cur.lastrowid)
            conn.execute(
                "INSERT INTO memories_fts(rowid, content) VALUES (?, ?)",
                (rowid, clean_content),
            )
            conn.commit()
            return rowid

    def get(self, memory_id: int) -> Optional[MemoryRecord]:
        with closing(self._connect()) as conn:
            row = conn.execute(
                f"SELECT {self._SELECT_COLS} FROM memories WHERE id = ?",
                (memory_id,),
            ).fetchone()
        return self._row_to_record(row) if row else None

    def inspect_all(
        self,
        *,
        category: Optional[str] = None,
        project_id: Optional[int] = None,
        include_archived: bool = False,
    ) -> List[MemoryRecord]:
        clauses: List[str] = []
        params: List[Any] = []
        if not include_archived:
            clauses.append("status = 'active'")
        if category:
            clauses.append("category = ?")
            params.append(category)
        if project_id is not None:
            clauses.append("project_id = ?")
            params.append(project_id)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        with closing(self._connect()) as conn:
            rows = conn.execute(
                f"SELECT {self._SELECT_COLS} FROM memories {where} ORDER BY id ASC",
                tuple(params),
            ).fetchall()
        return [self._row_to_record(r) for r in rows]

    def search_relevant(
        self,
        query: str,
        *,
        limit: int = 5,
        project_id: Optional[int] = None,
        category: Optional[str] = None,
        include_archived: bool = False,
    ) -> List[MemoryRecord]:
        """Return bounded relevant memories via FTS5 BM25 with project/category isolation."""
        cap = max(1, min(limit, 20))
        reserved = {"and", "or", "not", "near"}
        tokens = [
            t for t in re.findall(r"[A-Za-z0-9_]{2,}", query or "")
            if t.lower() not in reserved
        ]
        extra_clauses: List[str] = []
        extra_params: List[Any] = []
        if not include_archived:
            extra_clauses.append("m.status = 'active'")
        if project_id is not None:
            extra_clauses.append("m.project_id = ?")
            extra_params.append(project_id)
        if category:
            extra_clauses.append("m.category = ?")
            extra_params.append(category)
        extra_sql = (" AND " + " AND ".join(extra_clauses)) if extra_clauses else ""

        with closing(self._connect()) as conn:
            if tokens:
                fts_query = " OR ".join(f'"{t}"' for t in tokens[:8])
                cols = ", ".join(f"m.{c.strip()}" for c in self._SELECT_COLS.split(","))
                rows = conn.execute(
                    f"SELECT {cols} FROM memories_fts f "
                    f"JOIN memories m ON m.id = f.rowid "
                    f"WHERE memories_fts MATCH ?{extra_sql} "
                    f"ORDER BY bm25(memories_fts), m.importance DESC, m.updated_at DESC LIMIT ?",
                    (fts_query, *extra_params, cap),
                ).fetchall()
                if rows:
                    return [self._row_to_record(r) for r in rows]
            where_fallback = ("WHERE " + " AND ".join(c.replace("m.", "") for c in extra_clauses)) if extra_clauses else ""
            rows = conn.execute(
                f"SELECT {self._SELECT_COLS} FROM memories {where_fallback} "
                f"ORDER BY importance DESC, id DESC LIMIT ?",
                (*extra_params, cap),
            ).fetchall()
        return [self._row_to_record(r) for r in rows]

    def edit(self, memory_id: int, new_content: str, *, title: Optional[str] = None) -> bool:
        _check_secrets(new_content, title or "")
        now = _utc_now()
        with closing(self._connect()) as conn:
            if title is not None:
                cur = conn.execute(
                    "UPDATE memories SET content = ?, title = ?, updated_at = ? WHERE id = ?",
                    (new_content, title.strip()[:120], now, memory_id),
                )
            else:
                cur = conn.execute(
                    "UPDATE memories SET content = ?, updated_at = ? WHERE id = ?",
                    (new_content, now, memory_id),
                )
            conn.execute("INSERT INTO memories_fts(memories_fts) VALUES ('rebuild')")
            conn.commit()
            return cur.rowcount > 0

    def set_status(self, memory_id: int, status: str) -> bool:
        if status not in ("active", "archived"):
            raise ValueError(f"Invalid memory status: {status}")
        now = _utc_now()
        with closing(self._connect()) as conn:
            cur = conn.execute(
                "UPDATE memories SET status = ?, updated_at = ? WHERE id = ?",
                (status, now, memory_id),
            )
            conn.commit()
            return cur.rowcount > 0

    def archive(self, memory_id: int) -> bool:
        return self.set_status(memory_id, "archived")

    def restore(self, memory_id: int) -> bool:
        return self.set_status(memory_id, "active")

    def delete(self, memory_id: int) -> bool:
        with closing(self._connect()) as conn:
            cur = conn.execute("DELETE FROM memories WHERE id = ?", (memory_id,))
            conn.execute("INSERT INTO memories_fts(memories_fts) VALUES ('rebuild')")
            conn.commit()
            return cur.rowcount > 0

    def export_all(self, *, include_archived: bool = True) -> List[Dict[str, Any]]:
        return [
            {
                "id": r.id,
                "content": r.content,
                "provenance": r.provenance,
                "category": r.category,
                "title": r.title,
                "project_id": r.project_id,
                "related_ids": r.related_ids,
                "confidence": r.confidence,
                "importance": r.importance,
                "review_at": r.review_at,
                "status": r.status,
                "created_at": r.created_at,
                "updated_at": r.updated_at,
            }
            for r in self.inspect_all(include_archived=include_archived)
        ]

    # --- Projects, Tasks, Milestones, Candidates ---

    def create_project(self, name: str, *, description: str = "", objectives: str = "") -> int:
        _check_secrets(name, description, objectives)
        now = _utc_now()
        with closing(self._connect()) as conn:
            cur = conn.execute(
                "INSERT INTO projects (name, description, objectives, status, started_at, last_activity_at) "
                "VALUES (?, ?, ?, 'active', ?, ?)",
                (name.strip(), description.strip(), objectives.strip(), now, now),
            )
            conn.commit()
            return int(cur.lastrowid)

    def list_projects(self) -> List[Dict[str, Any]]:
        with closing(self._connect()) as conn:
            rows = conn.execute(
                "SELECT id, name, description, objectives, status, started_at, last_activity_at "
                "FROM projects ORDER BY id ASC"
            ).fetchall()
        return [
            {
                "id": r[0],
                "name": r[1],
                "description": r[2],
                "objectives": r[3],
                "status": r[4],
                "startedAt": r[5],
                "lastActivityAt": r[6],
            }
            for r in rows
        ]

    def create_task(
        self,
        title: str,
        *,
        project_id: Optional[int] = None,
        description: str = "",
        priority: str = "medium",
        status: str = "pending",
        depends_on: Optional[List[int]] = None,
        notes: str = "",
    ) -> int:
        if priority not in VALID_TASK_PRIORITIES:
            raise ValueError(f"Invalid priority: {priority}")
        if status not in VALID_TASK_STATUSES:
            raise ValueError(f"Invalid task status: {status}")
        _check_secrets(title, description, notes)
        now = _utc_now()
        with closing(self._connect()) as conn:
            cur = conn.execute(
                "INSERT INTO tasks (project_id, title, description, priority, status, depends_on, "
                "notes, verified_completed, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, 0, ?, ?)",
                (
                    project_id,
                    title.strip(),
                    description.strip(),
                    priority,
                    status,
                    json.dumps([int(x) for x in (depends_on or [])]),
                    notes.strip(),
                    now,
                    now,
                ),
            )
            conn.commit()
            return int(cur.lastrowid)

    def update_task_status(
        self,
        task_id: int,
        status: str,
        *,
        verified_completed: bool = False,
    ) -> bool:
        if status not in VALID_TASK_STATUSES:
            raise ValueError(f"Invalid task status: {status}")
        now = _utc_now()
        with closing(self._connect()) as conn:
            cur = conn.execute(
                "UPDATE tasks SET status = ?, verified_completed = ?, updated_at = ? WHERE id = ?",
                (status, 1 if (status == "completed" and verified_completed) else 0, now, task_id),
            )
            conn.commit()
            return cur.rowcount > 0

    def list_tasks(self, *, project_id: Optional[int] = None) -> List[Dict[str, Any]]:
        where = "WHERE project_id = ?" if project_id is not None else ""
        params = (project_id,) if project_id is not None else ()
        with closing(self._connect()) as conn:
            rows = conn.execute(
                f"SELECT id, project_id, title, description, priority, status, depends_on, "
                f"notes, verified_completed, created_at, updated_at FROM tasks {where} ORDER BY id ASC",
                params,
            ).fetchall()
        return [
            {
                "id": r[0],
                "projectId": r[1],
                "title": r[2],
                "description": r[3],
                "priority": r[4],
                "status": r[5],
                "dependsOn": json.loads(r[6] or "[]"),
                "notes": r[7],
                "verifiedCompleted": bool(r[8]),
                "createdAt": r[9],
                "updatedAt": r[10],
            }
            for r in rows
        ]

    def create_milestone(
        self,
        name: str,
        *,
        project_id: Optional[int] = None,
        status: str = "pending",
        evidence: str = "",
    ) -> int:
        _check_secrets(name, evidence)
        completed_at = _utc_now() if status == "completed" else None
        with closing(self._connect()) as conn:
            cur = conn.execute(
                "INSERT INTO milestones (project_id, name, status, completed_at, evidence) "
                "VALUES (?, ?, ?, ?, ?)",
                (project_id, name.strip(), status, completed_at, evidence.strip()),
            )
            conn.commit()
            return int(cur.lastrowid)

    def list_milestones(self, *, project_id: Optional[int] = None) -> List[Dict[str, Any]]:
        where = "WHERE project_id = ?" if project_id is not None else ""
        params = (project_id,) if project_id is not None else ()
        with closing(self._connect()) as conn:
            rows = conn.execute(
                f"SELECT id, project_id, name, status, completed_at, evidence "
                f"FROM milestones {where} ORDER BY id ASC",
                params,
            ).fetchall()
        return [
            {
                "id": r[0],
                "projectId": r[1],
                "name": r[2],
                "status": r[3],
                "completedAt": r[4],
                "evidence": r[5],
            }
            for r in rows
        ]

    def add_candidate(
        self,
        content: str,
        *,
        category: str = "general_fact",
        title: str = "",
        provenance: str = "session_summary",
        project_id: Optional[int] = None,
    ) -> int:
        if category not in VALID_CATEGORIES:
            raise ValueError(f"Invalid category: {category}")
        _check_secrets(content, title)
        with closing(self._connect()) as conn:
            cur = conn.execute(
                "INSERT INTO memory_candidates (category, title, content, provenance, project_id, status, created_at) "
                "VALUES (?, ?, ?, ?, ?, 'pending', ?)",
                (category, title.strip()[:120], content.strip(), provenance, project_id, _utc_now()),
            )
            conn.commit()
            return int(cur.lastrowid)

    def list_candidates(self, *, status: str = "pending") -> List[Dict[str, Any]]:
        with closing(self._connect()) as conn:
            rows = conn.execute(
                "SELECT id, category, title, content, provenance, project_id, status, created_at "
                "FROM memory_candidates WHERE status = ? ORDER BY id ASC",
                (status,),
            ).fetchall()
        return [
            {
                "id": r[0],
                "category": r[1],
                "title": r[2],
                "content": r[3],
                "provenance": r[4],
                "projectId": r[5],
                "status": r[6],
                "createdAt": r[7],
            }
            for r in rows
        ]

    def update_project(
        self,
        project_id: int,
        *,
        name: Optional[str] = None,
        description: Optional[str] = None,
        objectives: Optional[str] = None,
        status: Optional[str] = None,
    ) -> bool:
        fields: List[str] = []
        params: List[Any] = []
        if name is not None:
            _check_secrets(name)
            fields.append("name = ?")
            params.append(name.strip())
        if description is not None:
            _check_secrets(description)
            fields.append("description = ?")
            params.append(description.strip())
        if objectives is not None:
            _check_secrets(objectives)
            fields.append("objectives = ?")
            params.append(objectives.strip())
        if status is not None:
            if status not in ("active", "paused", "completed", "archived"):
                raise ValueError(f"Invalid project status: {status}")
            fields.append("status = ?")
            params.append(status)
        if not fields:
            return False
        fields.append("last_activity_at = ?")
        params.append(_utc_now())
        params.append(project_id)
        with closing(self._connect()) as conn:
            cur = conn.execute(
                f"UPDATE projects SET {', '.join(fields)} WHERE id = ?",
                tuple(params),
            )
            conn.commit()
            return cur.rowcount > 0

    def delete_project(self, project_id: int) -> bool:
        with closing(self._connect()) as conn:
            cur = conn.execute("DELETE FROM projects WHERE id = ?", (project_id,))
            conn.commit()
            return cur.rowcount > 0

    def _validate_no_cycle(
        self,
        conn: sqlite3.Connection,
        task_id: int,
        depends_on: List[int],
    ) -> None:
        if task_id in depends_on:
            raise ValueError(f"Task {task_id} cannot depend on itself.")
        visited = set()
        stack = list(depends_on)
        while stack:
            cur_id = stack.pop()
            if cur_id == task_id:
                raise ValueError(f"Dependency cycle detected involving task {task_id}.")
            if cur_id in visited:
                continue
            visited.add(cur_id)
            row = conn.execute("SELECT depends_on FROM tasks WHERE id = ?", (cur_id,)).fetchone()
            if row and row[0]:
                try:
                    stack.extend(int(x) for x in json.loads(row[0]))
                except Exception:
                    pass

    def update_task(
        self,
        task_id: int,
        *,
        title: Optional[str] = None,
        description: Optional[str] = None,
        priority: Optional[str] = None,
        status: Optional[str] = None,
        depends_on: Optional[List[int]] = None,
        notes: Optional[str] = None,
        verified_completed: Optional[bool] = None,
    ) -> bool:
        fields: List[str] = []
        params: List[Any] = []
        if title is not None:
            _check_secrets(title)
            fields.append("title = ?")
            params.append(title.strip())
        if description is not None:
            _check_secrets(description)
            fields.append("description = ?")
            params.append(description.strip())
        if priority is not None:
            if priority not in VALID_TASK_PRIORITIES:
                raise ValueError(f"Invalid priority: {priority}")
            fields.append("priority = ?")
            params.append(priority)
        if status is not None:
            if status not in VALID_TASK_STATUSES:
                raise ValueError(f"Invalid task status: {status}")
            fields.append("status = ?")
            params.append(status)
        if notes is not None:
            _check_secrets(notes)
            fields.append("notes = ?")
            params.append(notes.strip())
        if verified_completed is not None:
            fields.append("verified_completed = ?")
            params.append(1 if verified_completed else 0)
        with closing(self._connect()) as conn:
            if depends_on is not None:
                clean_deps = [int(x) for x in depends_on]
                self._validate_no_cycle(conn, task_id, clean_deps)
                fields.append("depends_on = ?")
                params.append(json.dumps(clean_deps))
            if not fields:
                return False
            fields.append("updated_at = ?")
            params.append(_utc_now())
            params.append(task_id)
            cur = conn.execute(
                f"UPDATE tasks SET {', '.join(fields)} WHERE id = ?",
                tuple(params),
            )
            conn.commit()
            return cur.rowcount > 0

    def update_milestone(
        self,
        milestone_id: int,
        *,
        name: Optional[str] = None,
        status: Optional[str] = None,
        evidence: Optional[str] = None,
    ) -> bool:
        fields: List[str] = []
        params: List[Any] = []
        if name is not None:
            _check_secrets(name)
            fields.append("name = ?")
            params.append(name.strip())
        if status is not None:
            if status not in ("pending", "in_progress", "completed"):
                raise ValueError(f"Invalid milestone status: {status}")
            fields.append("status = ?")
            params.append(status)
            fields.append("completed_at = ?")
            params.append(_utc_now() if status == "completed" else None)
        if evidence is not None:
            _check_secrets(evidence)
            fields.append("evidence = ?")
            params.append(evidence.strip())
        if not fields:
            return False
        params.append(milestone_id)
        with closing(self._connect()) as conn:
            cur = conn.execute(
                f"UPDATE milestones SET {', '.join(fields)} WHERE id = ?",
                tuple(params),
            )
            conn.commit()
            return cur.rowcount > 0

    def export_bundle(self) -> Dict[str, Any]:
        return {
            "schema_version": SCHEMA_VERSION,
            "memories": self.export_all(include_archived=True),
            "projects": self.list_projects(),
            "tasks": self.list_tasks(),
            "milestones": self.list_milestones(),
        }

    def import_bundle(self, bundle: Dict[str, Any]) -> Dict[str, int]:
        """Validate and transactionally import memories without overwriting existing data."""
        if not isinstance(bundle, dict):
            raise ValueError("Import bundle must be a JSON object.")
        memories = bundle.get("memories", [])
        if not isinstance(memories, list):
            raise ValueError("Import bundle 'memories' must be a list.")
        # Pre-validate every item before touching DB
        for item in memories:
            if not isinstance(item, dict) or not str(item.get("content", "")).strip():
                raise ValueError("Each imported memory must have non-empty 'content'.")
            _check_secrets(str(item.get("content", "")), str(item.get("title", "")))
            cat = str(item.get("category", "general_fact"))
            if cat not in VALID_CATEGORIES:
                raise ValueError(f"Invalid imported category: {cat}")
            prov = str(item.get("provenance", "user_explicit"))
            if prov not in VALID_PROVENANCE:
                raise ValueError(f"Invalid imported provenance: {prov}")

        imported = 0
        skipped = 0
        now = _utc_now()
        with closing(self._connect()) as conn:
            conn.execute("BEGIN")
            try:
                for item in memories:
                    content = str(item["content"]).strip()
                    cat = str(item.get("category", "general_fact"))
                    prov = str(item.get("provenance", "user_explicit"))
                    title = str(item.get("title", "")).strip()[:120]
                    dup = conn.execute(
                        "SELECT id FROM memories WHERE category = ? AND LOWER(TRIM(content)) = LOWER(?)",
                        (cat, content),
                    ).fetchone()
                    if dup is not None:
                        skipped += 1
                        continue
                    cur = conn.execute(
                        "INSERT INTO memories (content, provenance, created_at, updated_at, "
                        "category, title, confidence, importance, status) "
                        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                        (
                            content,
                            prov,
                            str(item.get("created_at") or now),
                            str(item.get("updated_at") or now),
                            cat,
                            title,
                            max(0.0, min(1.0, float(item.get("confidence", 1.0)))),
                            max(1, min(5, int(item.get("importance", 3)))),
                            "archived" if item.get("status") == "archived" else "active",
                        ),
                    )
                    conn.execute(
                        "INSERT INTO memories_fts(rowid, content) VALUES (?, ?)",
                        (int(cur.lastrowid), content),
                    )
                    imported += 1
                conn.commit()
            except Exception:
                conn.rollback()
                raise
        return {"imported": imported, "skipped": skipped}

    def verify_backup(self, backup_path: Optional[Path] = None) -> Dict[str, Any]:
        target = backup_path or self._db_path.with_suffix(".bak")
        if not target.is_file():
            return {"exists": False, "integrity": "missing"}
        with closing(sqlite3.connect(str(target))) as conn:
            row = conn.execute("PRAGMA integrity_check").fetchone()
            ok = bool(row and row[0] == "ok")
            return {"exists": True, "integrity": str(row[0]) if row else "unknown", "ok": ok}

    def restore_from_backup(self, backup_path: Optional[Path] = None) -> bool:
        target = backup_path or self._db_path.with_suffix(".bak")
        info = self.verify_backup(target)
        if not info.get("ok"):
            raise ValueError(f"Backup verification failed: {info.get('integrity')}")
        with closing(sqlite3.connect(str(target))) as src, closing(self._connect()) as dst:
            src.backup(dst)
        return True

    def review_candidate(self, candidate_id: int, *, approve: bool) -> Optional[int]:
        """Approve (promote to memories) or reject a pending memory candidate."""
        with closing(self._connect()) as conn:
            row = conn.execute(
                "SELECT category, title, content, provenance, project_id, status "
                "FROM memory_candidates WHERE id = ?",
                (candidate_id,),
            ).fetchone()
            if row is None or row[5] != "pending":
                return None
            new_status = "approved" if approve else "rejected"
            conn.execute(
                "UPDATE memory_candidates SET status = ? WHERE id = ?",
                (new_status, candidate_id),
            )
            conn.commit()
        if approve:
            return self.add(
                row[2],
                category=row[0],
                title=row[1],
                provenance=row[3],
                project_id=row[4],
            )
        return None
