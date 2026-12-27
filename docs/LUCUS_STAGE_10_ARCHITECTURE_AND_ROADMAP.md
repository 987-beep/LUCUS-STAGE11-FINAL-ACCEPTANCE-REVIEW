# LUCUS — Stage 10 Architecture & Roadmap (Planning Only)

**Repository:** `A:\L\LUCUS\work\lucus`  
**Branch:** `stage3/local-only-security`  
**HEAD:** `4981b5108a8a2f6cc20c6aedbf74cccfc0a1eb87`  
**Authorization Status:** **PLANNING ONLY — STAGE 10 IMPLEMENTATION IS NOT AUTHORIZED.**

---

## 1. Stage 10 Purpose
Unify and productize the completed Stage 1–9 capabilities into a cohesive, reliable, daily-usable Windows 10 desktop assistant ("LUCUS 1.0") tailored for constrained local hardware (Intel Core i3-6100T 2C/4T, 16 GB RAM, Intel HD 530, no CUDA, minimum `3 GiB` free RAM reserve).

## 2. Current Product State
- **What Already Works:** Local-only security guards (`local_only.py`, DPAPI vault, SSRF/redirect blocking, AuthMiddleware), GGUF model inventory & `llama.cpp` runtime (`Qwen3-1.7B-Q4_K_M.gguf`, `Qwen3-ASR-0.6B-Q8_0.gguf`, `Qwen2.5-VL-3B-Instruct-Q4_K_M.gguf`), `ModelLifecycleManager` (single active LLM + 3 GiB reserve), `LucusMemoryStore` (SQLite v2 + FTS5 + projects/tasks/milestones), `LucusIdentityStore`, `LucusOrchestrator` + 5 specialists + `LucusCapabilities`, Win32 background automation (`PostMessageW`, `ApprovalGate`, `EmergencyStop`, `BoundedWorkflowManager`), `Qwen3ASRProvider` + Windows SAPI TTS, `LocalVLMProvider` + OCR, `ConnectorEcosystemManager` (5 adapters), and `ProactiveIntelligenceEngine` (FastAPI startup/shutdown worker + real event producers + `LucusProactiveHub.tsx`).
- **What Remains Incomplete / Needs Improvement:**
  1. **Unified Desktop Shell & Navigation:** All 6 LUCUS hubs currently stack vertically inside `LucusPanel.tsx` below the main chat UI instead of a cohesive tabbed/sidebar workspace with global system health, RAM meter, active model badge, and EmergencyStop bar.
  2. **Windows Packaging, Tray & First-Run Experience:** Tauri `cargo test` is unverified locally (missing MSVC `link.exe`), and there is no Windows system tray minimize/restore, first-run diagnostics/repair wizard, or automated backup/restore workflow.
  3. **Optional Lightweight Desktop Companion (Dexter-like Cat):** No companion exists yet; must be strictly optional, off by default, CSS/SVG or lightweight 2D sprite driven by existing state events (zero 3D/WebGL, zero polling loops, < 1% CPU, < 15 MB RAM).
  4. **Real-World Polish:** Model fallback routing when primary LLM is unavailable/OOM, unified diagnostics & log bundle export (redacted), and Hindi/Hinglish voice/OCR guidance.

## 3. Proposed Stage 10 Scope & Explicit Exclusions
- **In Scope:**
  - Cohesive desktop workspace shell (tabbed navigation + persistent status bar + EmergencyStop banner).
  - Model fallback & recovery policy within `ModelLifecycleManager` and `LucusOrchestrator` (preserving single-active-model & 3 GiB reserve).
  - Windows desktop productization: system tray integration (Tauri), diagnostics/health-check panel, redacted log & SQLite backup/restore UI.
  - Optional lightweight 2D/SVG Desktop Companion ("Dexter-style cat") toggled off by default, reflecting idle/thinking/alert/paused states without heavy GPU/CPU usage.
- **Explicit Exclusions:**
  - No cloud inference, telemetry, or automatic model/package downloads.
  - No Windows Service / hidden OS daemon or UAC/admin elevation.
  - No 3D/WebGL/Electron/heavy animation frameworks for the companion.
  - No new external connector providers beyond Stage 8's 5 adapters unless separately authorized.

## 4. Architecture & Dependency Map
- **Frontend:** `App.tsx` + `LucusPanel.tsx` refactored into a tabbed workspace shell (`Chat`, `Memory & Projects`, `Agents & Skills`, `Voice & Vision`, `PC Control`, `Connectors`, `Proactive Hub`, `System & Diagnostics`), reusing existing `Lucus*` components and `lucus-api.ts`.
- **Backend:** Reuse `lucus_router.py`, `ModelLifecycleManager`, `PrimaryModelStore`, `LucusMemoryStore`, `ProactiveIntelligenceEngine`; add bounded diagnostics/backup-restore endpoints (`backup_all` / `verify_backup`) and model fallback configuration.
- **Tauri/Rust (`frontend/src-tauri`):** Optional system tray (`tauri::SystemTray` / v2 tray icon) with Show/Hide/Quit and EmergencyStop shortcut; requires MSVC Build Tools in CI or host to compile/test `cargo test`.

## 5. Security, Privacy, Hardware & DB Considerations
- **Security & Privacy:** All existing Stage 3/7/8/9 controls remain mandatory (`AuthMiddleware`, loopback-only `127.0.0.1`, DPAPI secrets, `ApprovalGate`, `EmergencyStop`, secret redaction in diagnostics/logs).
- **Hardware Budget:** Idle RAM overhead of new UI shell + optional companion <= 30 MB; minimum `3 GiB` free RAM reserve enforced before any model load or proactive job; deterministic rules run before any LLM fallback.
- **Database & Migrations:** Reuse existing SQLite databases (`lucus_memory.db`, `lucus_proactive.db`, `lucus_identity.json`, `primary_model.json`); any schema addition must use additive `SCHEMA_VERSION` migrations with automatic pre-migration backup.

## 6. Milestone Breakdown & Recommended Order

| Milestone | Objective | Existing Components Affected | New Components | Dependencies | Security & Resource Impact | Acceptance Criteria & Tests |
|---|---|---|---|---|---|---|
| **10.1** Unified Desktop Workspace & Status Bar | Replace vertical stack with cohesive tabbed LUCUS workspace, global RAM/model/EmergencyStop header | `App.tsx`, `LucusPanel.tsx`, existing `Lucus*` sections | `LucusWorkspaceShell.tsx` (or refactored `LucusPanel.tsx`) | None | Zero extra backend calls; < 5 MB UI state | All 6 hubs accessible via tabs; Vitest + `tsc -b` + `vite build` pass |
| **10.2** Model Fallback, Diagnostics & Backup/Restore | Add deterministic fallback model selection on OOM/load failure + unified backup/restore & redacted diagnostics export | `primary_model.py`, `lifecycle.py`, `lucus_memory.py`, `lucus_router.py` | `src/openjarvis/core/lucus_diagnostics.py` | 10.1 | Secret redaction enforced; 3 GiB reserve preserved; path traversal blocked | Unit + API tests for fallback, backup/restore roundtrip, and redaction |
| **10.3** Tauri System Tray & Windows Productization | Add tray icon (Show/Hide/EmergencyStop/Quit), clean shutdown hook, and Windows packaging checklist | `frontend/src-tauri/src/lib.rs`, `tauri.conf.json`, `docs/LUCUS_WINDOWS_SETUP.md` | Tray menu handler in `lib.rs` | 10.1, 10.2 | Loopback-only & updater disabled preserved | `cargo fmt --check` pass; `cargo test` & Tauri build verified where MSVC exists |
| **10.4** Optional Lightweight Companion (Dexter-style Cat) | Add opt-in, off-by-default 2D SVG/CSS companion reacting to assistant state (idle/thinking/speaking/paused/estop) | `LucusPanel.tsx` / workspace shell, settings | `LucusCompanion.tsx` | 10.1 | Disabled by default; zero network/camera/mic access; < 1% CPU, < 15 MB RAM | Vitest render/toggle/state-mapping tests; CPU/memory check |

## 7. Known Risks & Mitigations
- **MSVC Linker Missing on Dev Host:** `cargo test` / Tauri native build cannot link without Visual Studio C++ Build Tools -> keep Rust changes minimal and verify on a host/CI with MSVC before release.
- **2C/4T CPU Contention:** Companion animations or frequent status polling could contend with `llama-server.exe` -> drive companion purely from existing state events and CSS transitions; pause polling when tab is hidden.
- **Feature Creep:** Keep Stage 10 strictly focused on integration, reliability, and UX polish rather than adding new AI subsystems.

## 8. Definition of Done & Stage 10 Exit Criteria
1. All Milestones 10.1–10.4 implemented and verified with zero regressions across Stages 1–9.
2. Full Python, Vitest, `tsc -b`, Vite build, and `cargo fmt --check` pass (plus `cargo test` on an MSVC-equipped build environment).
3. `3 GiB` free RAM reserve, single-active-model invariant, local-only policy, and `EmergencyStop` verified end-to-end.
4. Complete Stage 10 completion report with exact evidence and documented limitations.
