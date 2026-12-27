# LUCUS — Stage 10.2 Implementation Report: Deterministic Model Fallback, Unified Backup/Restore & Redacted Diagnostics

**Repository:** `A:\L\LUCUS\work\lucus`  
**Branch:** `stage3/local-only-security`  
**HEAD:** `4981b5108a8a2f6cc20c6aedbf74cccfc0a1eb87`

## 1. Model Fallback Policy (10.2A)
- **Implementation:** Extended `PrimaryModelConfig` & `PrimaryModelStore` in `src/openjarvis/engine/primary_model.py` (`activate_with_fallback`, `update_policy`, `restore_recommended`).
- **Configuration:** `model_id` (`Qwen3-1.7B-Q4_K_M.gguf`), `fallback_model_id` (`Qwen3-0.6B-tools-Q4_K_M.gguf`), `fallback_enabled`, `primary_enabled`, `task_compatibility`, `fallback_task_compatibility`, `selection_status` (`PRIMARY_ACTIVE`, `FALLBACK_ACTIVE`, `LOADING`, `UNAVAILABLE`, `INSUFFICIENT_MEMORY`, `LOAD_FAILED`, `NO_SAFE_FALLBACK`), `last_failure_reason`, `last_activation_result`.
- **Selection & Failure Handling:** Validates local GGUF existence & architecture, runtime availability, task compatibility, `3 GiB` free RAM reserve (`MIN_SAFETY_RESERVE_MB`), and `shutdown_event`; routes through `ModelLifecycleManager` (single active model); never falls back to cloud or loads two heavy models simultaneously.

## 2. Unified SQLite Backup & Restore (10.2B)
- **Implementation:** `LucusBackupService` in `src/openjarvis/core/lucus_backup_diagnostics.py`.
- **Backup:** Discovers `lucus_memory.db`, `lucus_proactive.db`, and LUCUS JSON configs (`lucus_primary_model.json`, `lucus_identity.json`, `lucus_connectors.json`, `lucus_companion.json`, `lucus_capabilities.json`). Uses `sqlite3.Connection.backup()` (WAL-safe), verifies `PRAGMA integrity_check`, records SHA256 checksums and schema versions in `manifest.json`, and enforces disk-space checks.
- **Secret Protection:** Never exports DPAPI vault blobs or plaintext tokens (`containsSecrets: false`); documents cross-machine DPAPI non-portability.
- **Restore:** Requires `confirm=True`, validates manifest/checksums/schema versions/SQLite integrity, creates an automatic `pre_restore` recovery backup first, closes active DB handles, performs atomic replacement, and rolls back automatically on failure.

## 3. Redacted Diagnostics Export (10.2C)
- **Implementation:** `LucusDiagnosticsService.build_package()` + `redact_diagnostic_value()` in `src/openjarvis/core/lucus_backup_diagnostics.py`.
- **Allowlist & Redaction:** Exports only system/hardware/model/DB-health/connector-summary/proactive/safety/companion metadata; recursively redacts secret keys (`token`, `secret`, `password`, `api_key`, `authorization`, `cookie`, `credential`) and credential patterns (`Bearer`, `ghp_`, `sk-`, `xoxb-`) before output; excludes conversations and personal memories.

## 4. API & UI Integration
- **Routes (`src/openjarvis/server/lucus_router.py`):** `/v1/lucus/model/policy`, `/v1/lucus/model/policy/restore-recommended`, `/v1/lucus/model/activate-policy`, `/v1/lucus/backups`, `/v1/lucus/backups/{id}/validate`, `/v1/lucus/backups/{id}/restore`, `DELETE /v1/lucus/backups/{id}`, `/v1/lucus/diagnostics/export`.
- **Frontend:** `LucusSystemSafetySection.tsx` + `lucus-api.ts` integrated into `LucusPanel.tsx`.

## 5. Test Evidence & Limitations
- `tests/core/test_stage10_productization.py`: 3/3 passed (primary/fallback/RAM/runtime/shutdown/concurrent `asyncio.gather`/recovery after failure; WAL-safe SQLite backup/restore/rollback/schema-999 rejection; fake-secret redaction including `FAKE_ACCESS_TOKEN_12345`, `FAKE_REFRESH_TOKEN_67890`, `FAKE_API_KEY_ABCDE`, `FAKE_BEARER_SECRET_123`, `FAKE_PASSWORD_XYZ`, cookies, and `Authorization: Basic ...` headers).
- `frontend/src/components/LucusStage10Extensions.test.tsx`: 2/2 passed.
- **Audit Hardening:** Added `threading.RLock()` around `PrimaryModelStore` I/O, strengthened `_SECRET_VAL_RE` for multi-word `Authorization:` headers and `FAKE_*` test patterns, and added proactive worker re-start callback after restore.
- **Limitation:** Cross-machine DPAPI credential portability is unsupported by design; re-authorization is required on a new Windows user/machine.
