# LUCUS — Milestone 11.1: Full Runtime Discovery & Baseline

**Repository:** `A:\L\LUCUS\work\lucus`  
**Branch:** `stage3/local-only-security`  
**HEAD:** `4981b5108a8a2f6cc20c6aedbf74cccfc0a1eb87`  
**Pristine OpenJarvis Source:** `A:\L\LUCUS\source code\OpenJarvis-main` (untouched)  
**Status:** **PASS** (read-only discovery complete before Stage 11 code changes)

---

## 1. Host & Toolchain Baseline
- **OS & Hardware:** Windows 10 Home 22H2, Intel Core i3-6100T (2C/4T), 15.88 GB RAM, Intel HD 530 (no CUDA), `3 GiB` free-RAM reserve.
- **Toolchains:** `rustc 1.100.0`, `cargo 1.100.0`, `node v26.7.0`, `Python 3.14.7`, `WebView2` installed (`True`), `llama-server.exe` present (`True`).
- **Build Blocker:** MSVC `link.exe` = `False` (Windows SDK / Visual Studio C++ Build Tools unavailable).
- **Devices & Test Tooling:** `audio_inputs` = 3 (`Microphone (Realtek HD Audio Mic input)`, `Line In`, `Stereo Mix`), `audio_outputs` = 7 (`Speakers`, `Headphones`, etc.), `monitors` = 1, `playwright` Python package = `True`.

## 2. Real Application Startup, Auth & Shutdown Sequence
1. **Desktop Entry (`frontend/src-tauri/src/lib.rs`):**
   - `tauri_plugin_single_instance` ensures only one desktop instance runs (`unminimize`, `show`, `set_focus` on re-launch).
   - `TrayIconBuilder::with_id("main")` registers `Show LUCUS`, `Hide LUCUS`, `EmergencyStop`, `Health: local-only`, `Quit LUCUS`.
   - `start_managed_boot()` -> `boot_backend()` binds/checks `127.0.0.1:8000` (`JARVIS_PORT`) and spawns `jarvis serve` with `kill_on_drop(true)`.
2. **Backend Initialization (`src/openjarvis/server/app.py`):**
   - `create_app()` mounts `lucus_router` (`/v1/lucus/*`), registers `@app.on_event("startup")` (`_start_lucus_proactive_worker()` -> `_get_proactive_engine().start_worker()`), and registers `@app.on_event("shutdown")` (`_stop_lucus_proactive_worker()` -> `stop_worker()`).
   - `AuthMiddleware` protects `/v1/*` when `OPENJARVIS_API_KEY` is configured; `/health` remains exempt.
3. **Frontend (`frontend/src/App.tsx`, `frontend/src/lib/api.ts`, `frontend/src/components/LucusPanel.tsx`):**
   - `apiFetch()` attaches `Authorization: Bearer <key>` when configured in `localStorage` (`openjarvis-settings`) or `VITE_OPENJARVIS_API_KEY`.
   - `LucusPanel.tsx` renders `LucusWorkspaceShell` with persistent `LucusGlobalEmergencyBar`, `LucusGlobalDashboard`, `LucusCompanion`, and 8 state-preserving tabs.
4. **Shutdown & Crash Recovery:**
   - Window close (`WindowEvent::CloseRequested`) hides to tray without killing the backend.
   - Explicit `Quit LUCUS` -> `app.exit(0)` -> `RunEvent::ExitRequested` -> `backend.stop_all().await` -> FastAPI `@app.on_event("shutdown")` stops `lucus-proactive-worker` and closes SQLite/runtime handles.

## 3. Baseline Risks & Gaps Identified for Stage 11
1. **Tray EmergencyStop Auth Gap:** `lib.rs` `emergency_stop` tray handler posts to `http://127.0.0.1:8000/v1/lucus/pc/emergency-stop` without a Bearer token if `OPENJARVIS_API_KEY` is set on the backend.
2. **Real Browser Interaction Coverage:** Stage 10.1–10.4 frontend tests only ran in Vitest Node/SSR; real Chromium/WebKit DOM interaction tests are needed in Milestone 11.3.
3. **Sustained Hardware, Voice, Vision, Backup & Performance Measurements:** Need real local measurements on this i3-6100T / 16 GB host (Milestones 11.4, 11.5, 11.8, 11.10).
