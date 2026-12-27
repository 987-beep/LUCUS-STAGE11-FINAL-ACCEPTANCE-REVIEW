# LUCUS — Stage 11 Independent Acceptance Review Snapshot

**Source Branch:** `stage3/local-only-security`  
**Source HEAD:** `4981b5108a8a2f6cc20c6aedbf74cccfc0a1eb87` (snapshot includes 25 modified tracked files and 145 untracked Stage 1–11 files)  
**Verdict:** `STAGE 11 ACCEPTED — RELEASE VERIFIED WITH DOCUMENTED LIMITATIONS`

> **Review Notice:** This repository is a **sanitized public review snapshot** of the LUCUS working tree for independent Stage 11 acceptance review. It is not a claim that every environment-specific capability (such as MSVC native installer compilation or live third-party OAuth accounts) has been executed on the host.

## 1. What LUCUS Is
**LUCUS (Local Unified Cognitive Utility System)** is a local-first Windows desktop AI assistant built on OpenJarvis. It is designed for constrained local hardware (Intel Core i3-6100T 2C/4T, 16 GB RAM, Intel HD 530, no CUDA) with a strict `3 GiB` minimum free-RAM reserve, loopback-only local inference (`llama.cpp`), and zero cloud fallback or telemetry.

## 2. Architecture & Major Capabilities
- **Local Model Lifecycle & Fallback (`src/openjarvis/engine/`):** `ModelLifecycleManager`, `LlamaServerManager`, `PrimaryModelStore` (deterministic primary -> fallback selection, single active LLM invariant, `3 GiB` RAM reserve).
- **Local-Only Security (`src/openjarvis/security/`, `src/openjarvis/server/auth_middleware.py`):** `LocalOnlyGuard`, `AuthMiddleware` (`/v1/*`), DPAPI credential vault, SSRF host allowlists, redirect blocking, `ApprovalGate`, `EmergencyStop`.
- **Memory & Identity (`src/openjarvis/memory/`, `src/openjarvis/core/`):** SQLite v2 + FTS5 (`lucus_memory.db`, projects/tasks/milestones, conversations), `LucusIdentityStore`, `LucusOrchestrator`, 5 specialist agents.
- **Voice & Vision (`src/openjarvis/speech/`, `src/openjarvis/vision/`):** `Qwen3ASRProvider`, Windows offline SAPI TTS, `LocalVisionProvider` (`MiniCPM-V-4_7-1B`), `mss` explicit screenshot capture.
- **Background PC Automation (`src/openjarvis/automation/`):** `PCControlManager`, `BoundedWorkflowManager`, Win32 `Edit`/`Button` `PostMessageW` background isolation, scoped approvals, `EmergencyStop`.
- **Connectors & Proactive Intelligence (`src/openjarvis/connectors/`, `src/openjarvis/proactive/`):** 5 connector adapters (`github`, `google_workspace`, `microsoft_365`, `discord`, `brave_search`), SQLite-backed `ProactiveIntelligenceEngine` with FastAPI startup/shutdown worker and real event producers.
- **Desktop Workspace & Backup (`frontend/src/`, `src/openjarvis/core/lucus_backup_diagnostics.py`, `frontend/src-tauri/`):** 8-tab React workspace (`LucusWorkspaceShell.tsx`), global `EmergencyStop` bar, WAL-safe SQLite backup/restore with rollback, pre-redacted diagnostics export, optional lightweight SVG cat companion (`LucusCompanion.tsx`), Tauri v2 tray & single-instance shell.

## 3. Source Layout
- `src/openjarvis/` — Python FastAPI backend, orchestration, lifecycle, memory, speech, vision, automation, connectors, proactive engine, backup/diagnostics.
- `frontend/src/` — React + TypeScript unified workspace (`LucusPanel.tsx`, `LucusWorkspaceShell.tsx`, `LucusGlobalEmergencyBar.tsx`, `LucusGlobalDashboard.tsx`, `LucusSystemSafetySection.tsx`, `LucusCompanion.tsx`, and 6 feature hubs).
- `frontend/src-tauri/` — Tauri v2 Rust desktop shell, backend process supervisor, system tray (`lib.rs`, `tauri.conf.json`).
- `tests/` — Python unit, integration, security, live Win32 background isolation, and Microsoft Edge Playwright browser E2E suites.
- `docs/` — Stage 5–11 architecture, audit, implementation, and release-readiness reports.

## 4. How to Run Automated Tests
```powershell
# Python full 35-suite regression (from repo root)
$env:PYTHONPATH = "src"
python -m unittest tests/e2e/test_stage11_browser_e2e.py tests/core/test_stage10_productization.py tests/proactive/test_stage9_proactive.py tests/connectors/test_stage8_connectors.py tests/automation/test_adapter_execution_e2e.py tests/automation/test_app_adapters.py tests/automation/test_background_control.py tests/automation/test_live_background_isolation.py tests/automation/test_milestone_42_security.py tests/automation/test_pc_control.py tests/automation/test_session_lifecycle.py tests/automation/test_stage7_pc_intelligence.py tests/automation/test_uia_provider.py tests/automation/test_windows_input.py tests/vision/test_local_vision.py tests/vision/test_visual_intelligence.py tests/core/test_lucus_conversations.py tests/core/test_lucus_identity.py tests/core/test_lucus_orchestrator.py tests/core/test_lucus_specialists.py tests/memory/test_lucus_memory.py tests/memory/test_advanced_memory.py tests/security/test_local_only_guard.py tests/channels/test_imessage_daemon.py tests/channels/test_slack_messaging.py tests/skills/test_lucus_capabilities.py tests/speech/test_cpu_scheduler.py tests/speech/test_lucus_voice.py tests/speech/test_qwen3_asr.py tests/speech/test_tts_backends.py tests/engine/test_lifecycle.py tests/engine/test_llama_runtime.py tests/engine/test_model_inventory.py tests/engine/test_primary_model.py tests/server/test_lucus_router.py -v

# Frontend Vitest, TypeScript, and Vite production build
cd frontend
npm test -- --run
npx tsc -b
npm run build

# Rust formatting
cd frontend/src-tauri
cargo fmt --check
```

## 5. Verification Summary (Executed vs. Mocked vs. Blocked)
- **Executed & Passed:** 35 Python suites (`130/130`, `82.905s`, exit `0`, including real Microsoft Edge Playwright E2E), Frontend Vitest (`37/37` files / `177/177` tests), `tsc -b`, Vite production build, `cargo fmt --check`, host SAPI TTS (`957.9 ms`), host `mss` screenshot (`135.9 ms`), SQLite backup/restore & performance benchmark.
- **Mocked:** External provider HTTP requests in `test_stage8_connectors.py` & `test_stage9_proactive.py`; external `http` / `load_fn` callbacks in unit tests.
- **Requires Hardware / Credentials:** Physical microphone speech capture (`sounddevice` returned `Error querying device -1` — no active default mic), human English/Hindi/Hinglish ASR accuracy, Hindi OCR language packs, live OAuth provider credentials.
- **Blocked by Environment:** `cargo check`, `cargo test`, native Tauri `.exe`/`.msi` installer build, and live Windows tray runtime execution (MSVC `link.exe` / Windows SDK missing on dev host).

See [STAGE_11_TEST_EVIDENCE.md](./STAGE_11_TEST_EVIDENCE.md), [STAGE_11_SECURITY_AUDIT.md](./STAGE_11_SECURITY_AUDIT.md), [KNOWN_LIMITATIONS.md](./KNOWN_LIMITATIONS.md), and [PUBLICATION_EXCLUSIONS.md](./PUBLICATION_EXCLUSIONS.md).
