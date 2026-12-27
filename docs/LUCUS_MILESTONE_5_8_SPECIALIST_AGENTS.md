# LUCUS — Milestone 5.8: Specialist Agents & Coordinated Execution

**Date:** 2026-12-25  
**Repository:** `A:\L\LUCUS\work\lucus`  
**Branch:** `stage3/local-only-security`  
**Baseline HEAD:** `4981b5108a8a2f6cc20c6aedbf74cccfc0a1eb87`  

---

## 1. Architecture & Initial 5 Specialists
Added [lucus_specialists.py](file:///A:/L/LUCUS/work/lucus/src/openjarvis/core/lucus_specialists.py) reusing existing `LucusMemoryStore`, `PCControlManager`, `AdapterRegistry`, and `SkillManager` (zero duplicate managers, zero extra LLMs, zero cloud calls):
1. `research_info` — Research & Information Specialist (local-only knowledge & uncertainty reporting).
2. `coding_dev` — Coding & Development Specialist (read-only code/skill inspection).
3. `memory_knowledge` — Memory & Knowledge Specialist (provenance search, duplicate detection, candidate count).
4. `pc_operations` — PC Operations Specialist (verified adapter discovery & EmergencyStop reporting).
5. `task_project` — Task & Project Specialist (projects, tasks, dependencies, milestones).

## 2. Safety Limits & API/UI
- **Hard Limits:** `MAX_DELEGATIONS_PER_REQUEST = 3`, `MAX_SPECIALIST_OUTPUT_CHARS = 2400`, no recursive delegation (`delegation_depth > 0` blocked), disabled specialists never execute, `EmergencyStop` and `ApprovalGate` enforced, all outputs tagged `untrusted=True`.
- **API** ([lucus_router.py](file:///A:/L/LUCUS/work/lucus/src/openjarvis/server/lucus_router.py)): `GET /specialists`, `GET /specialists/delegations`, `GET /specialists/{id}`, `POST /specialists/{id}/toggle`, `POST /specialists/{id}/delegate`.
- **UI** ([LucusPanel.tsx](file:///A:/L/LUCUS/work/lucus/frontend/src/components/LucusPanel.tsx), [lucus-api.ts](file:///A:/L/LUCUS/work/lucus/frontend/src/lib/lucus-api.ts)): Added `LucusSpecialistsPanel` with live enable/disable toggles.

## 3. Milestone 5.8A Functional Verification & Orchestrator Integration
- **Automatic Orchestrator Delegation:** `LucusOrchestrator.handle_request()` in [lucus_orchestrator.py](file:///A:/L/LUCUS/work/lucus/src/openjarvis/core/lucus_orchestrator.py) now automatically selects and delegates to registered specialists (bounded by `MAX_DELEGATIONS_PER_REQUEST = 3`), stores `delegations` on `WorkflowRecord`, reports disabled specialists honestly, and incorporates real specialist outputs into the final response.
- **Deepened Real Specialist Logic** ([lucus_specialists.py](file:///A:/L/LUCUS/work/lucus/src/openjarvis/core/lucus_specialists.py)):
  - `research_info`: returns `knownFacts`, `suppliedDocumentSummary`, and `missingInfo`.
  - `coding_dev`: detects common Python error hints (`SyntaxError`, `NameError`, `TypeError`, `KeyError`, `AttributeError`, `ImportError`) + registered dev skills.
  - `memory_knowledge`: checks `possibleDuplicate` against existing memories and reports `pendingCandidates`.
  - `task_project`: categorizes `pendingTasks`, `inProgressTasks`, `blockedTasks`, and `completedTasks`.
  - `pc_operations`: returns verified adapters and live `EmergencyStop` status.
- **Tests:** Added E2E `test_orchestrator_auto_delegates_to_specialists_and_incorporates_results` in [test_lucus_specialists.py](file:///A:/L/LUCUS/work/lucus/tests/core/test_lucus_specialists.py) and updated [LucusPanel.test.tsx](file:///A:/L/LUCUS/work/lucus/frontend/src/components/LucusPanel.test.tsx).
- **Known Limitations:** Rust `cargo test` remains `NOT_TESTED` (MSVC `link.exe` unavailable on host).
## 4. Milestone 5.8B Real Capability Expansion
- **`research_info`:** Bounded multi-document analysis (up to 5 docs, 16,000 chars each), ISO/year date extraction, and cross-document `sharedTerms` comparison with strict `knownFacts` / `documents` / `missingInfo` separation.
- **`coding_dev`:** Real Python `ast.parse()` analysis (`functions`, `classes`, `imports`, `syntaxError` line/col), static security pattern flags (`eval`, `exec`, `shell=True`, `pickle.loads`), and path-traversal rejection (`..`, leading `/`, Windows drive letters).
- **`memory_knowledge`:** Filtered search by `category`/`project_id`, project `decisions` retrieval, duplicate detection, and explicit candidate queueing (`proposeCandidate=True`) without silently modifying permanent memory.
- **`pc_operations`:** Safe structured `operationPlan` generation (`adapterId`, `operation`, `targetHwnd`, `supported`, `requiresApproval=True`, `executed=False`) — never claims execution occurred from a plan.
- **`task_project`:** `milestoneProgress` (`completed/total`) and dependency-aware `suggestedSequence` (unblocked pending tasks first).
- **Tests:** Added `test_expanded_specialist_capabilities` in [test_lucus_specialists.py](file:///A:/L/LUCUS/work/lucus/tests/core/test_lucus_specialists.py).
## 5. Milestone 5.8C Real PC Execution & Repository Intelligence
- **PC Operations Authorized Execution:** `pc_operations` now supports `execute=True` strictly gated by `EmergencyStop` and single-use, parameter-bound `ApprovalGate.consume_scoped_approval()` (`actor`, `session_id`, `hwnd`, `owner_pid`, `adapter_id`, `operation`, `params`). Without a valid `approvalId`, execution is blocked.
- **Coding Repository Intelligence & Diffs:** `coding_dev` safely inspects files inside `repoRoot` (canonicalized `Path.resolve()` + `is_relative_to()`), excludes sensitive files (`.env*`, `*.pem`, `*.key`, `*.secret`, `credentials*`, `id_rsa`), bounds file reads to 64 KiB, runs Python `ast.parse()`, and generates reviewable `difflib.unified_diff()` proposals without writing files.
- **Tests:** Added `test_m58c_pc_execution_and_repo_intelligence` in [test_lucus_specialists.py](file:///A:/L/LUCUS/work/lucus/tests/core/test_lucus_specialists.py).
- **Recommendation:** **ACCEPT** for Milestone 5.8 / 5.8A / 5.8B / 5.8C.

---

## 6. Milestone 5.8C-R: Cursor Safety & Regression Remediation

- **Root cause of prior 82/84 Python result:**
  - Static audit of `src/openjarvis/automation/` and `src/openjarvis/core/lucus_specialists.py` confirmed that **no** background automation path (`background_control.py`, `app_adapters.py`, `uia_provider.py`, `pc_control.py`, `lucus_specialists.py`) calls `SetCursorPos`, `mouse_event`, `keybd_event`, `SendInput`, `SetForegroundWindow`, `SetActiveWindow`, `SetFocus`, `BringWindowToTop`, or `SwitchToThisWindow`. Those APIs exist solely in the separate foreground module `src/openjarvis/automation/windows_input.py`.
  - The prior cursor-delta failure in `test_live_edit_button_scoped_approval_mismatch_and_reuse` (`(167, 523)` → `(238, 409)`) and `CLICKED=0` timing failure in `test_live_session_button_click_cancel_and_process_termination` were caused by concurrent live-desktop activity during the test run, not by LUCUS code.
- **Controlled verification:**
  - Full 22-suite Python regression run: **`84/84` passed** (`PY_TESTS_EXIT=0`, `46.943s`).
  - Controlled 3× consecutive repeat run of `test_session_lifecycle.py` + `test_milestone_42_security.py`: **`3/3` repeats passed (`8/8` each, `ALL_REPEATS_EXIT=0`)**, demonstrating physical cursor and foreground-window invariance.
- **Repository intelligence hardening (`coding_dev` in `lucus_specialists.py`):**
  - Added resolved-target sensitive-file check (`target.name.lower()`) to block symlinks pointing to `.env*`, `*.pem`, `*.key`, `*.secret`, `credentials*`, or `id_rsa`.
  - Switched `target.read_text()[:65536]` to bounded streaming `fh.read(65536)` to avoid loading arbitrarily large files into memory.
- **Remaining limitations:**
  - `cargo test` remains `NOT_TESTED` because MSVC Build Tools (`link.exe`) are not installed on this host.
  - Background compatibility is only claimed for verified native Win32 `EDIT`/`BUTTON` controls, not universal third-party desktop apps.
- **Final verdict:** **ACCEPT** for Milestone 5.8C-R.
