# LUCUS 1.0 — Release Manifest

- **Product:** LUCUS — Local Unified Cognitive Utility System
- **Version:** `1.0.1` (`com.openjarvis.desktop`)
- **Branch / HEAD:** `stage3/local-only-security` @ `4981b5108a8a2f6cc20c6aedbf74cccfc0a1eb87`
- **Runtime Dependencies:** Python 3.14.7, FastAPI/Uvicorn, `llama.cpp` (`A:\L\LUCUS\runtime\llama.cpp\llama-server.exe`), Microsoft Edge WebView2 (`True`), Node `v26.7.0`, Rust `1.100.0`.
- **Model Inventory (`A:\L\Models`):** 13 local GGUF files including `Qwen3-1.7B-Q4_K_M.gguf` (primary), `Qwen3-0.6B-tools-Q4_K_M.gguf` (fallback), `Qwen3-ASR-0.6B-Q8_0.gguf` (+ `mmproj`), `MiniCPM-V-4_7-1B-Q4_K_M.gguf` (+ `mmproj`), `Qwen2.5-VL-3B-Instruct-Q4_K_M.gguf`.
- **Persistent Databases & Stores (`get_data_dir()`):** `lucus_memory.db` (SQLite v2, incl. `lucus_conversations`), `lucus_proactive.db` (SQLite v1), `lucus_primary_model.json`, `lucus_identity.json`, `lucus_connectors.json`, `vault/` (DPAPI), `lucus_companion.json`, `~/.openjarvis/lucus_capabilities.json`.
- **Security Controls:** `LocalOnlyGuard`, `AuthMiddleware` (`/v1/*`), DPAPI credential vault, SSRF/redirect guards, `ApprovalGate`, `EmergencyStop`, `3 GiB` free RAM reserve (`MIN_FREE_RAM_BYTES`), pre-serialization diagnostics redaction.
- **Installation & Recovery:** Web/FastAPI runtime builds and serves cleanly from `src/openjarvis/server/static`; native `.msi`/`.exe` installer must be built on a Windows host with Visual Studio C++ Build Tools (`link.exe`). Backups are stored under `<data_dir>/backups/` and restored via `POST /v1/lucus/backups/{id}/restore` (`confirm=true`).
