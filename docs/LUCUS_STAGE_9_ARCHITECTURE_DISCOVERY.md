# LUCUS — Stage 9 Architecture Discovery & Lifecycle Audit

**Repository:** `A:\L\LUCUS\work\lucus`  
**Branch:** `stage3/local-only-security`  
**HEAD:** `4981b5108a8a2f6cc20c6aedbf74cccfc0a1eb87`

## 1. Existing Infrastructure Reused
- **Storage & Memory:** `LucusMemoryStore` (`src/openjarvis/memory/lucus_memory.py`) for tasks and projects without creating a competing memory database.
- **Security & Controls:** `PCControlManager.emergency_stop` (`src/openjarvis/automation/pc_control.py`), DPAPI-backed `ConnectorEcosystemManager` (`src/openjarvis/connectors/lucus_connectors.py`), and `3 GiB` RAM reserve (`MIN_FREE_RAM_BYTES`).
- **Model Lifecycle:** Stage 9 deterministic scheduling and event processing do **not** spawn unmanaged LLM instances; any natural-language routing uses the existing `LucusOrchestrator` / `PrimaryModelStore` / `ModelLifecycleManager` with `3 GiB` free RAM gating.

## 2. Application Startup & Shutdown Integration
- **Startup (`src/openjarvis/server/app.py`):** `create_app()` registers `@app.on_event("startup") async def _start_lucus_proactive_worker()`, which calls `_get_proactive_engine().start_worker()`.
- **Singleton Worker Guard (`src/openjarvis/proactive/lucus_proactive.py`):** `ProactiveIntelligenceEngine.start_worker()` acquires `self._lock` and returns immediately if `self._worker_thread` is already alive, guaranteeing a single `lucus-proactive-worker` daemon thread.
- **Shutdown (`src/openjarvis/server/app.py`):** `create_app()` registers `@app.on_event("shutdown") async def _stop_lucus_proactive_worker()`, which calls `_proactive_engine_instance.stop_worker()` to signal `_worker_stop` and join the thread cleanly.

## 3. Event Producer & Consumer Topology
- `src/openjarvis/server/lucus_router.py` (`_emit_proactive_event`) emits:
  - `project_updated` (`POST /v1/lucus/projects`)
  - `task_created` (`POST /v1/lucus/tasks`)
  - `task_completed` (`POST /v1/lucus/tasks/{task_id}/status`)
  - `workflow_completed` / `workflow_failed` (`POST /v1/lucus/orchestrator/chat`)
  - `connector_failure` (`POST /v1/lucus/connectors/accounts/{account_id}/execute` on `ConnectorError`/`ConnectorSecurityError`)
  - `connector_revoked` (`POST /v1/lucus/connectors/accounts/{account_id}/revoke`)
- `ProactiveIntelligenceEngine.run_due_jobs()` emits `job_failed` on handler failure (deduplicated per minute).
- `ProactiveIntelligenceEngine.process_next_event()` -> `_consume_event_locked()` consumes events into deduplicated notifications/suggestions or pauses revoked connector jobs without re-emitting events.
