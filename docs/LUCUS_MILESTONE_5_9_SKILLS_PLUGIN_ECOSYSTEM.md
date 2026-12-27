# LUCUS — Milestone 5.9: Secure Skills & Plugin Ecosystem

**Repository:** `A:\L\LUCUS\work\lucus`  
**Branch:** `stage3/local-only-security`  
**Pristine source:** `A:\L\LUCUS\source code\OpenJarvis-main` (untouched)

## 1. Existing Architecture Reused
- `SkillManager` (`src/openjarvis/skills/lucus_skills.py`) — preserved unchanged for existing `/skills` consumers.
- `AdapterRegistry` (`src/openjarvis/automation/app_adapters.py`) — synced into the unified view as `adapter.*` entries.
- `SpecialistRegistry` (`src/openjarvis/core/lucus_specialists.py`) — synced into the unified view as `specialist.*` entries.
- `EmergencyStop` & `ApprovalGate` — reused for execution gating.

## 2. New Unified Capability Registry
- Module: `src/openjarvis/skills/lucus_capabilities.py`
- Schema version: `1` (atomic temp-file + `.bak` backup JSON store with corruption recovery).
- Supports kinds: `builtin_skill`, `local_skill`, `adapter`, `specialist`, `external_plugin`.
- Enforces:
  - Strict ID (`^[a-z0-9][a-z0-9._-]{1,63}$`) and semver (`^\d+\.\d+\.\d+$`) validation.
  - Duplicate ID rejection and DFS dependency-cycle detection.
  - Secret-key/value rejection in manifests and config updates.
  - Safe ZIP archive validation (`validate_archive_members`): blocks path traversal (`..`, `/`, `\`), Windows drive paths, POSIX symlink entries, and unsafe executable extensions (`.exe`, `.dll`, `.bat`, `.cmd`, `.ps1`, `.scr`, `.msi`, `.vbs`, `.com`).
  - Default-deny permissions: untrusted/external archive installs are forced to `trust_status="untrusted_local"`, `enabled=False`, and `granted_permissions=[]`.
  - No arbitrary third-party Python code execution in the main backend process.
  - Auditable `grant_permission` / `revoke_permission` and bounded execution history (`max_history=200`).

## 3. API Endpoints (`src/openjarvis/server/lucus_router.py`)
- `GET /v1/lucus/capabilities`
- `GET /v1/lucus/capabilities/{cap_id}`
- `POST /v1/lucus/capabilities/{cap_id}/toggle`
- `POST /v1/lucus/capabilities/{cap_id}/permissions`
- `PUT /v1/lucus/capabilities/{cap_id}/config`
- `POST /v1/lucus/capabilities/install-archive`
- `DELETE /v1/lucus/capabilities/{cap_id}`
- `GET /v1/lucus/capabilities/audit`
- `GET /v1/lucus/capabilities/history`

## 4. Known Limitations
- Third-party executable Python plugins remain intentionally disabled in the main backend process until an isolated sandbox runner is introduced.
- `cargo test` remains `NOT_TESTED` because MSVC Build Tools (`link.exe`) are not installed on this host.
- Dedicated React management controls for `/v1/lucus/capabilities` can be wired in a follow-up UI polish pass; existing `/skills` and specialist controls remain functional.

---

## 5. Milestone 5.9A: Completion & Security Verification
- **API route ordering verified:** Static routes `/v1/lucus/capabilities/audit` and `/v1/lucus/capabilities/history` are registered before `/v1/lucus/capabilities/{cap_id}` and verified via FastAPI `TestClient` (200 JSON lists; unknown ID returns 404).
- **Archive security hardened (`validate_archive_members`):**
  - Added 20 MiB compressed size limit, 200 member count limit, and 50 MiB total uncompressed size limit (decompression bomb protection).
  - Added UNC path (`//` and `\\`) rejection.
  - Added duplicate and case-insensitive filename collision rejection.
  - Added sensitive-file rejection (`.env*`, `*.pem`, `*.key`, `*.secret`, `credentials*`, `id_rsa`).
- **Remaining limitations:**
  - Third-party executable Python plugins remain intentionally disabled in the main backend process until an isolated sandbox runner exists.
  - Dedicated React management UI for `/v1/lucus/capabilities` is deferred to a follow-up UI pass; existing `/skills` and specialist UI controls remain functional.
  - `cargo test` remains `NOT_TESTED` due to missing MSVC Build Tools (`link.exe`).

---

## 6. Milestone 5.9B: Capability UI & Verification
- **React UI implemented:**
  - Added typed API helpers in `frontend/src/lib/lucus-api.ts`.
  - Created `frontend/src/components/LucusCapabilitiesSection.tsx` and mounted it inside `frontend/src/components/LucusPanel.tsx`.
  - Includes overview counts (`Total`, `Enabled`, `Disabled`, `Untrusted`, `Failures`), search and category filtering, enable/disable toggle (disabled for untrusted plugins), per-permission grant/revoke buttons, JSON config editor, local archive install input, uninstall confirmation, and audit/execution history views.
- **Frontend tests:** Added `frontend/src/components/LucusCapabilitiesSection.test.tsx`.
- **Known limitations:**
  - Third-party executable Python plugins remain intentionally disabled in the main backend process until an isolated sandbox runner exists.
  - `cargo test` remains `NOT_TESTED` due to missing MSVC Build Tools (`link.exe`).

---

## 7. Milestone 5.9C: End-to-End Execution & Security Acceptance
- **Real execution endpoint added:** `POST /v1/lucus/capabilities/{cap_id}/execute` in `src/openjarvis/server/lucus_router.py`.
  - Runs `CapabilityRegistry.check_execution(cap_id, emergency_stop_triggered=...)` immediately before execution.
  - Only explicitly supported trusted built-in handlers (`skill.system_info`) may execute in-process; returns `untrustedContent: true` and bounded output.
  - Unknown/spoofed IDs return `404`; disabled, untrusted, missing-permission, and `EmergencyStop`-blocked executions return `403`.
- **Adversarial lifecycle test added:** `test_m59c_end_to_end_execute_lifecycle_and_estop` in `tests/skills/test_lucus_capabilities.py`.
- **Known limitations:**
  - Third-party executable Python plugins remain disabled in the main backend process until an isolated sandbox runner exists.
  - `cargo test` remains `NOT_TESTED` because MSVC Build Tools (`link.exe`) are not installed on this host.
