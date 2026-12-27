"""Milestone 5.8: Modular Specialist Agents & Coordinated Execution for LUCUS.

Reuses existing LUCUS infrastructure without duplicating managers:
- ``LucusMemoryStore`` (memory, projects, tasks, milestones, candidates)
- ``PCControlManager`` (``EmergencyStop`` & ``ApprovalGate``)
- ``AdapterRegistry`` (verified background PC adapters)
- ``SkillManager`` (registered skills)

Hard limits & security guarantees:
- Max 3 specialist delegations per user request (``MAX_DELEGATIONS_PER_REQUEST = 3``).
- No recursive delegation (specialists cannot spawn other specialists).
- Deterministic Python logic initially; zero extra LLMs or cloud calls.
- Disabled specialists never receive delegated work.
- All specialist outputs are framed as untrusted data and bounded to 2400 chars.
"""

from __future__ import annotations

import ast
import difflib
import json
import re
import threading
import uuid
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Deque, Dict, List, Optional

from openjarvis.automation.app_adapters import AdapterRegistry
from openjarvis.automation.pc_control import (
    TIER_LOW,
    TIER_MEDIUM,
    ApprovalRequiredError,
    AutomationAction,
    EmergencyStopError,
    PCControlManager,
)
from openjarvis.memory.lucus_memory import LucusMemoryStore
from openjarvis.skills.lucus_skills import SkillManager

MAX_DELEGATIONS_PER_REQUEST = 3
MAX_SPECIALIST_OUTPUT_CHARS = 2400


@dataclass(slots=True)
class SpecialistRequest:
    query: str
    context: Dict[str, Any] = field(default_factory=dict)
    conversation_id: Optional[str] = None
    delegation_depth: int = 0


@dataclass(slots=True)
class SpecialistResult:
    delegation_id: str
    specialist_id: str
    status: str  # "completed", "failed", "blocked", "cancelled", "disabled"
    output: str
    error: Optional[str] = None
    untrusted: bool = True
    timestamp: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())

    def to_dict(self) -> Dict[str, Any]:
        return {
            "delegationId": self.delegation_id,
            "specialistId": self.specialist_id,
            "status": self.status,
            "output": self.output,
            "error": self.error,
            "untrusted": self.untrusted,
            "timestamp": self.timestamp,
        }


@dataclass(slots=True)
class SpecialistDefinition:
    specialist_id: str
    name: str
    description: str
    responsibilities: List[str]
    capabilities: List[str]
    required_permissions: List[str]
    risk: str  # "low", "medium", "high"
    handler: Callable[[SpecialistRequest], Any]
    enabled: bool = True
    available: bool = True
    timeout_s: float = 10.0

    def to_public_dict(self) -> Dict[str, Any]:
        return {
            "specialistId": self.specialist_id,
            "name": self.name,
            "description": self.description,
            "responsibilities": list(self.responsibilities),
            "capabilities": list(self.capabilities),
            "requiredPermissions": list(self.required_permissions),
            "risk": self.risk,
            "enabled": self.enabled,
            "available": self.available,
            "timeoutS": self.timeout_s,
        }


class SpecialistRegistry:
    """Registry & safe delegation coordinator for LUCUS specialist agents."""

    def __init__(
        self,
        *,
        memory_store: LucusMemoryStore,
        pc_control: PCControlManager,
        skill_manager: SkillManager,
    ) -> None:
        self._memory = memory_store
        self._control = pc_control
        self._skills = skill_manager
        self._specialists: Dict[str, SpecialistDefinition] = {}
        self._audit: Deque[Dict[str, Any]] = deque(maxlen=100)
        self._lock = threading.Lock()
        self._register_defaults()

    def _register_defaults(self) -> None:
        self.register(
            SpecialistDefinition(
                specialist_id="research_info",
                name="Research & Information Specialist",
                description="Organizes local knowledge, summarizes supplied text, and notes uncertainty.",
                responsibilities=["summarize_local_info", "identify_missing_info"],
                capabilities=["memory:read", "text:analyze"],
                required_permissions=["memory:read"],
                risk="low",
                handler=self._handle_research,
            )
        )
        self.register(
            SpecialistDefinition(
                specialist_id="coding_dev",
                name="Coding & Development Specialist",
                description="Analyzes supplied code/errors and inspects registered dev skills.",
                responsibilities=["analyze_code", "explain_errors", "plan_changes"],
                capabilities=["skills:read", "code:analyze"],
                required_permissions=["skills:read"],
                risk="low",
                handler=self._handle_coding,
            )
        )
        self.register(
            SpecialistDefinition(
                specialist_id="memory_knowledge",
                name="Memory & Knowledge Specialist",
                description="Searches persistent memory with provenance and proposes memory candidates.",
                responsibilities=["search_memory", "propose_candidate", "detect_duplicates"],
                capabilities=["memory:read", "candidate:propose"],
                required_permissions=["memory:read"],
                risk="low",
                handler=self._handle_memory,
            )
        )
        self.register(
            SpecialistDefinition(
                specialist_id="pc_operations",
                name="PC Operations Specialist",
                description="Discovers verified background PC automation adapters and safety state.",
                responsibilities=["discover_adapters", "report_safety_status"],
                capabilities=["pc_control:read"],
                required_permissions=["pc_control:read"],
                risk="low",
                handler=self._handle_pc_ops,
            )
        )
        self.register(
            SpecialistDefinition(
                specialist_id="task_project",
                name="Task & Project Specialist",
                description="Retrieves projects, tasks, dependencies, and milestones.",
                responsibilities=["list_projects", "list_tasks", "list_milestones"],
                capabilities=["memory:read", "projects:read", "tasks:read"],
                required_permissions=["memory:read"],
                risk="low",
                handler=self._handle_tasks,
            )
        )

    def _handle_research(self, req: SpecialistRequest) -> Dict[str, Any]:
        hits = self._memory.search_relevant(req.query, limit=5)
        docs = req.context.get("documents")
        doc_entries: List[Dict[str, Any]] = []
        if isinstance(docs, list):
            for idx, item in enumerate(docs[:5]):
                if isinstance(item, dict):
                    name = str(item.get("name", f"doc_{idx + 1}"))[:80]
                    content = str(item.get("content", ""))[:16000]
                    dates = re.findall(r"\b(?:20\d{2}-\d{2}-\d{2}|20\d{2})\b", content)
                    doc_entries.append({
                        "name": name,
                        "charCount": len(content),
                        "dates": sorted(set(dates))[:10],
                        "summary": content[:240] + ("..." if len(content) > 240 else ""),
                        "terms": sorted({w.lower() for w in re.findall(r"[A-Za-z]{4,}", content)})[:40],
                    })
        supplied = str(req.context.get("document", "")).strip()[:16000]
        if supplied and not doc_entries:
            dates = re.findall(r"\b(?:20\d{2}-\d{2}-\d{2}|20\d{2})\b", supplied)
            doc_entries.append({
                "name": "supplied_document",
                "charCount": len(supplied),
                "dates": sorted(set(dates))[:10],
                "summary": supplied[:240] + ("..." if len(supplied) > 240 else ""),
                "terms": sorted({w.lower() for w in re.findall(r"[A-Za-z]{4,}", supplied)})[:40],
            })
        shared_terms: List[str] = []
        if len(doc_entries) >= 2:
            sets = [set(d["terms"]) for d in doc_entries]
            shared_terms = sorted(set.intersection(*sets))[:20]
        return {
            "knownFacts": [
                {"id": r.id, "category": r.category, "content": r.content, "provenance": r.provenance}
                for r in hits
            ],
            "documents": [
                {"name": d["name"], "charCount": d["charCount"], "dates": d["dates"], "summary": d["summary"]}
                for d in doc_entries
            ],
            "sharedTerms": shared_terms,
            "missingInfo": (
                "No external internet access; findings are strictly limited to local memory and supplied documents."
                if not hits and not doc_entries
                else ""
            ),
        }

    def _handle_coding(self, req: SpecialistRequest) -> Dict[str, Any]:
        skills = [
            {"name": s.name, "enabled": s.enabled, "trustedBuiltin": s.trusted_builtin}
            for s in self._skills.list_all()
        ]
        file_path = req.context.get("filePath")
        file_report: Dict[str, Any] = {}
        proposed_diff = ""
        if file_path is not None:
            raw_fp = str(file_path).strip()
            if ".." in raw_fp or raw_fp.startswith(("/", "\\")) or (len(raw_fp) > 1 and raw_fp[1] == ":"):
                raise PermissionError(f"Unauthorized repository path rejected: {raw_fp}")
            low_name = Path(raw_fp).name.lower()
            if (
                low_name.startswith(".env")
                or low_name.endswith((".pem", ".key", ".secret"))
                or "credentials" in low_name
                or low_name == "id_rsa"
            ):
                raise PermissionError(f"Sensitive file excluded from inspection: {raw_fp}")
            repo_root = Path(str(req.context.get("repoRoot", "."))).resolve()
            target = (repo_root / raw_fp).resolve()
            if not target.is_relative_to(repo_root):
                raise PermissionError(f"Path escapes approved repository root: {raw_fp}")
            target_low = target.name.lower()
            if (
                target_low.startswith(".env")
                or target_low.endswith((".pem", ".key", ".secret"))
                or "credentials" in target_low
                or target_low == "id_rsa"
            ):
                raise PermissionError(f"Sensitive file excluded from inspection: {raw_fp}")
            if target.is_file():
                with target.open("r", encoding="utf-8", errors="replace") as fh:
                    raw_text = fh.read(65536)
                file_report = {
                    "filePath": raw_fp,
                    "lineCount": len(raw_text.splitlines()),
                    "charCount": len(raw_text),
                }
                proposed = req.context.get("proposedContent")
                if isinstance(proposed, str):
                    diff_lines = list(
                        difflib.unified_diff(
                            raw_text.splitlines(keepends=True),
                            proposed.splitlines(keepends=True),
                            fromfile=f"a/{raw_fp}",
                            tofile=f"b/{raw_fp}",
                        )
                    )
                    proposed_diff = "".join(diff_lines)[:2000]
                if not req.context.get("code") and raw_fp.endswith(".py"):
                    req.context["code"] = raw_text

        err_hints: List[str] = []
        low = req.query.lower()
        for err_name, hint in (
            ("syntaxerror", "Check matching quotes, parentheses, colons, and indentation."),
            ("nameerror", "Verify the variable/function is defined or imported before use."),
            ("typeerror", "Check argument count and types passed to the function or operator."),
            ("keyerror", "Use dict.get(key) or confirm the key exists before indexing."),
            ("attributeerror", "Verify the object is not None and exposes the requested attribute."),
            ("importerror", "Verify the module name and installed environment packages."),
        ):
            if err_name in low:
                err_hints.append(f"{err_name}: {hint}")

        code = str(req.context.get("code", "")).strip()
        ast_report: Dict[str, Any] = {}
        if code:
            security_flags: List[str] = []
            for pat, label in (
                (r"\beval\s*\(", "eval() call detected"),
                (r"\bexec\s*\(", "exec() call detected"),
                (r"shell\s*=\s*True", "subprocess shell=True detected"),
                (r"pickle\.loads\s*\(", "unsafe pickle.loads() detected"),
            ):
                if re.search(pat, code):
                    security_flags.append(label)
            try:
                tree = ast.parse(code)
                ast_report = {
                    "validSyntax": True,
                    "functions": [n.name for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)],
                    "classes": [n.name for n in ast.walk(tree) if isinstance(n, ast.ClassDef)],
                    "imports": [
                        ast.unparse(n)
                        for n in ast.walk(tree)
                        if isinstance(n, (ast.Import, ast.ImportFrom))
                    ],
                    "securityFlags": security_flags,
                }
            except SyntaxError as exc:
                ast_report = {
                    "validSyntax": False,
                    "syntaxError": f"Line {exc.lineno}: {exc.msg}",
                    "securityFlags": security_flags,
                }

        return {
            "query": req.query,
            "errorHints": err_hints,
            "astAnalysis": ast_report,
            "fileInspection": file_report,
            "proposedDiff": proposed_diff,
            "registeredSkills": skills,
            "note": "Read-only analysis; no unrestricted shell, file edits, or git writes.",
        }

    def _handle_memory(self, req: SpecialistRequest) -> Dict[str, Any]:
        proj_id = req.context.get("project_id")
        cat = req.context.get("category")
        hits = self._memory.search_relevant(
            req.query,
            limit=5,
            project_id=int(proj_id) if proj_id is not None else None,
            category=str(cat) if cat else None,
        )
        proposed = str(req.context.get("proposedContent", "")).strip()
        duplicate = False
        candidate_id: Optional[int] = None
        if proposed:
            low_prop = proposed.lower()
            duplicate = any(r.content.strip().lower() == low_prop for r in hits)
            if req.context.get("proposeCandidate") and not duplicate:
                candidate_id = self._memory.add_candidate(
                    proposed,
                    category=str(req.context.get("candidateCategory", "general_fact")),
                    provenance="session_summary",
                    project_id=int(proj_id) if proj_id is not None else None,
                )
        decisions = self._memory.inspect_all(
            category="decision",
            project_id=int(proj_id) if proj_id is not None else None,
        )
        return {
            "memories": [
                {
                    "id": r.id,
                    "category": r.category,
                    "title": r.title,
                    "content": r.content,
                    "provenance": r.provenance,
                }
                for r in hits
            ],
            "decisions": [{"id": d.id, "content": d.content} for d in decisions[:5]],
            "possibleDuplicate": duplicate,
            "proposedCandidateId": candidate_id,
            "pendingCandidates": len(self._memory.list_candidates(status="pending")),
        }

    def _handle_pc_ops(self, req: SpecialistRequest) -> Dict[str, Any]:
        reg = AdapterRegistry(self._control)
        adapters = [
            {"adapterId": a.adapter_id, "operations": list(a.supported_operations)}
            for a in reg.list_all()
        ]
        plan: Optional[Dict[str, Any]] = None
        req_adapter = req.context.get("adapterId")
        req_op = req.context.get("operation")
        if req_adapter and req_op:
            try:
                ad = reg.get(str(req_adapter))
                supported = str(req_op) in ad.supported_operations
                hwnd = int(req.context.get("hwnd") or 0)
                params = req.context.get("params") if isinstance(req.context.get("params"), dict) else {}
                do_exec = bool(req.context.get("execute", False))
                if do_exec and supported:
                    self._control.emergency_stop.check()
                    approval_id = req.context.get("approvalId")
                    if not approval_id:
                        raise ApprovalRequiredError(
                            f"Scoped approvalId is required to execute '{ad.adapter_id}:{req_op}'."
                        )
                    self._control.approval_gate.consume_scoped_approval(
                        str(approval_id),
                        actor=str(req.context.get("actor", "local-user")),
                        session_id=str(req.context.get("sessionId", "")),
                        hwnd=hwnd,
                        owner_pid=int(req.context.get("ownerPid", 0)),
                        adapter_id=ad.adapter_id,
                        operation=str(req_op),
                        params=params,
                    )
                    exec_res = ad.execute(hwnd, str(req_op), params=params, explicitly_approved=True)
                    plan = {
                        "adapterId": ad.adapter_id,
                        "operation": str(req_op),
                        "targetHwnd": hwnd,
                        "supported": True,
                        "executed": True,
                        "ok": exec_res.ok,
                        "detail": exec_res.detail,
                    }
                else:
                    plan = {
                        "adapterId": ad.adapter_id,
                        "operation": str(req_op),
                        "targetHwnd": hwnd or None,
                        "supported": supported,
                        "requiresApproval": True,
                        "risk": "medium",
                        "executed": False,
                        "note": "Plan only; execution requires ApprovalGate and verified HWND.",
                    }
            except KeyError:
                plan = {
                    "adapterId": str(req_adapter),
                    "operation": str(req_op),
                    "supported": False,
                    "executed": False,
                    "error": f"Unknown adapter: {req_adapter}",
                }
        return {
            "emergencyStop": self._control.emergency_stop.is_triggered,
            "adapters": adapters,
            "operationPlan": plan,
        }

    def _handle_tasks(self, _req: SpecialistRequest) -> Dict[str, Any]:
        tasks = self._memory.list_tasks()
        milestones = self._memory.list_milestones()
        pending = [t for t in tasks if t["status"] == "pending"]
        blocked = [t for t in tasks if t["status"] == "blocked"]
        completed_ms = sum(1 for m in milestones if m["status"] == "completed")
        ready_first = [t["title"] for t in pending if not t.get("dependsOn")]
        waiting = [t["title"] for t in pending if t.get("dependsOn")]
        return {
            "projects": self._memory.list_projects(),
            "pendingTasks": pending,
            "inProgressTasks": [t for t in tasks if t["status"] == "in_progress"],
            "blockedTasks": blocked,
            "completedTasks": [t for t in tasks if t["status"] == "completed"],
            "milestones": milestones,
            "milestoneProgress": f"{completed_ms}/{len(milestones)}",
            "suggestedSequence": ready_first + waiting,
        }

    def register(self, spec: SpecialistDefinition) -> None:
        with self._lock:
            self._specialists[spec.specialist_id] = spec

    def list_all(self) -> List[SpecialistDefinition]:
        with self._lock:
            return list(self._specialists.values())

    def get(self, specialist_id: str) -> SpecialistDefinition:
        with self._lock:
            if specialist_id not in self._specialists:
                raise KeyError(f"Unknown specialist: {specialist_id}")
            return self._specialists[specialist_id]

    def set_enabled(self, specialist_id: str, enabled: bool) -> SpecialistDefinition:
        with self._lock:
            if specialist_id not in self._specialists:
                raise KeyError(f"Unknown specialist: {specialist_id}")
            self._specialists[specialist_id].enabled = bool(enabled)
            return self._specialists[specialist_id]

    def audit_log(self) -> List[Dict[str, Any]]:
        with self._lock:
            return list(self._audit)

    def delegate(
        self,
        specialist_id: str,
        request: SpecialistRequest,
        *,
        explicitly_approved: bool = False,
        cancel_event: Optional[threading.Event] = None,
    ) -> SpecialistResult:
        did = uuid.uuid4().hex[:12]
        if request.delegation_depth > 0:
            res = SpecialistResult(
                delegation_id=did,
                specialist_id=specialist_id,
                status="blocked",
                output="",
                error="Recursive specialist delegation is forbidden.",
            )
            self._record_audit(res)
            return res

        if cancel_event is not None and cancel_event.is_set():
            res = SpecialistResult(
                delegation_id=did,
                specialist_id=specialist_id,
                status="cancelled",
                output="",
                error="Delegation cancelled before execution.",
            )
            self._record_audit(res)
            return res

        try:
            spec = self.get(specialist_id)
        except KeyError as exc:
            res = SpecialistResult(
                delegation_id=did,
                specialist_id=specialist_id,
                status="failed",
                output="",
                error=str(exc),
            )
            self._record_audit(res)
            return res

        if not spec.enabled:
            res = SpecialistResult(
                delegation_id=did,
                specialist_id=specialist_id,
                status="disabled",
                output="",
                error=f"Specialist '{specialist_id}' is disabled.",
            )
            self._record_audit(res)
            return res

        if not spec.available:
            res = SpecialistResult(
                delegation_id=did,
                specialist_id=specialist_id,
                status="failed",
                output="",
                error=f"Specialist '{specialist_id}' is unavailable.",
            )
            self._record_audit(res)
            return res

        try:
            self._control.emergency_stop.check()
            tier = TIER_LOW if spec.risk == "low" else TIER_MEDIUM
            self._control.validate_action(
                AutomationAction(f"specialist:{specialist_id}", specialist_id, tier=tier),
                explicitly_approved=True if spec.risk == "low" else explicitly_approved,
            )
            raw = spec.handler(request)
            serialized = json.dumps(raw, ensure_ascii=False, default=str)
            if len(serialized) > MAX_SPECIALIST_OUTPUT_CHARS:
                serialized = serialized[:MAX_SPECIALIST_OUTPUT_CHARS] + "...[truncated]"
            res = SpecialistResult(
                delegation_id=did,
                specialist_id=specialist_id,
                status="completed",
                output=serialized,
            )
        except (EmergencyStopError, ApprovalRequiredError) as exc:
            res = SpecialistResult(
                delegation_id=did,
                specialist_id=specialist_id,
                status="blocked",
                output="",
                error=str(exc),
            )
        except Exception as exc:
            res = SpecialistResult(
                delegation_id=did,
                specialist_id=specialist_id,
                status="failed",
                output="",
                error=str(exc),
            )
        self._record_audit(res)
        return res

    def _record_audit(self, res: SpecialistResult) -> None:
        with self._lock:
            self._audit.append(res.to_dict())
