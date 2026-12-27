# LUCUS — Stage 10.3 Implementation Report: Tauri System Tray, Lifecycle & Windows Packaging

**Repository:** `A:\L\LUCUS\work\lucus`  
**Branch:** `stage3/local-only-security`  
**HEAD:** `4981b5108a8a2f6cc20c6aedbf74cccfc0a1eb87`

## 1. System Tray & Single-Instance Protection (10.3A / 10.3B)
- **Implementation:** `frontend/src-tauri/src/lib.rs`.
- **Tray Menu (`TrayIconBuilder::with_id("main")`):**
  - `Show LUCUS` (`show`): `unminimize()`, `show()`, `set_focus()`.
  - `Hide LUCUS` (`hide`): `hide()` (preserves backend and in-app scheduler).
  - `EmergencyStop` (`emergency_stop`): sends loopback-only `POST http://127.0.0.1:8000/v1/lucus/pc/emergency-stop` (with `validate_loopback_http_url` & redirects disabled) and updates tray tooltip on confirmation.
  - `Quit LUCUS` (`quit`): triggers `app.exit(0)` -> `RunEvent::ExitRequested` -> `backend.stop_all().await`.
- **Window Close-to-Tray:** `WindowEvent::CloseRequested` hides the main window (`api.prevent_close(); window.hide();`) so background scheduling continues until explicit `Quit LUCUS`.
- **Single Instance:** `tauri_plugin_single_instance` restores, shows, and focuses the existing `"main"` window instead of spawning duplicate backends or tray icons.
- **Autostart:** `tauri_plugin_autostart` remains opt-in (`OFF` by default).

## 2. Windows Packaging Configuration (10.3C)
- **Configuration (`frontend/src-tauri/tauri.conf.json` & `Cargo.toml`):**
  - `productName`: `"LUCUS"`, `version`: `"1.0.1"`, `identifier`: `"com.openjarvis.desktop"`, window title `"LUCUS — Local Unified Cognitive Utility System"`.
  - `bundle.active = true`, `createUpdaterArtifacts = false`, `plugins.updater.active = false`, strict loopback CSP, Windows icons configured (`icons/icon.ico`, `32x32.png`, `128x128.png`).
  - Models (`A:\L\Models`) and user data remain external to the bundle.

## 3. Build Evidence & Environment Blocker
- `cargo fmt --check` (`frontend/src-tauri`): **PASS** (`FMT_EXIT=0`).
- `cargo check` (`frontend/src-tauri`): **BLOCKED BY ENVIRONMENT** (`CHK_EXIT=101`, `error: linker 'link.exe' not found` — MSVC Build Tools / Windows SDK unavailable on host).
- `cargo test` / `tauri build`: **NOT TESTED / BLOCKED BY ENVIRONMENT** for the same missing MSVC `link.exe` prerequisite.
- **Auth Note:** Tray `EmergencyStop` calls `POST http://127.0.0.1:8000/v1/lucus/pc/emergency-stop` (works in default local desktop mode; if `OPENJARVIS_API_KEY` is explicitly enabled, tray requests would require the bearer token).
