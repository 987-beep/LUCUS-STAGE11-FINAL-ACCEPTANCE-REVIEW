# LUCUS — Windows 10 Setup & Operations Guide

Target hardware: **Windows 10 Home 22H2 · Intel i3-6100T (2C/4T) · 16 GB RAM · Intel HD 530 (no CUDA)**

## 1. Prerequisites
- Python **3.11–3.13** (Python 3.14 lacks prebuilt `numpy` Windows wheels; see `pyproject.toml`).
- Node.js **>= 22.22** and npm **>= 11.19**.
- **Ollama** for Windows (local inference on `http://127.0.0.1:11434`).
- Optional (for native Tauri Rust build/tests only): **Visual Studio Build Tools 2022** (MSVC v143 + Windows 10/11 SDK) — requires Administrator PowerShell:
  ```powershell
  winget install Microsoft.VisualStudio.2022.BuildTools --override "--quiet --wait --add Microsoft.VisualStudio.Workload.VCTools --includeRecommended"
  ```
- Optional (for local Kokoro TTS out-of-dictionary words): `espeak-ng` on `PATH`.

## 2. Installation
```powershell
# Frontend dependencies (uses committed lockfile)
cd frontend
npm ci
npm run build
```

## 3. Local Model Setup (Explicit User Action Only)
LUCUS never downloads models automatically. Pull a small CPU-friendly quantized model explicitly:
```powershell
ollama pull qwen2.5:1.5b
# Alternative: ollama pull llama3.2:3b
```
Recommended CPU context window: set `JARVIS_NUM_CTX=2048` (or `4096` max) before starting the backend.

## 4. Startup
```powershell
# Terminal 1: local Ollama (listens on 127.0.0.1:11434)
ollama serve

# Terminal 2: LUCUS FastAPI backend (listens on 127.0.0.1:8000)
$env:JARVIS_NUM_CTX = "2048"
$env:PYTHONPATH = "src"
python -m openjarvis.cli serve --host 127.0.0.1 --port 8000
```

## 5. Using LUCUS Controls
- **Model Status Bar:** Displays active model, lifecycle state (`IDLE`/`LOADING`/`ACTIVE`/`UNLOADING`/`FAILED`), free RAM, queue count, and voice status. Use **Activate** / **Unload** to manage the single active LLM.
- **Memory Panel:** Create, inline-edit, delete, and export (`lucus-memories.json`) personal memories stored in SQLite/FTS5. Secrets/tokens (`sk-...`, `AIza...`, `xox...`) are rejected automatically.
- **Push-to-Talk (PTT):** Records microphone audio locally, uploads up to 10 MB to `/v1/lucus/ptt/transcribe` (CPU `int8`, 2 threads), and presents an **editable** transcript. Nothing is submitted to chat until you click **Send Transcript**.

## 6. Data Locations & Backup
- Personal memory DB: `<OPENJARVIS_DATA_DIR>/lucus_memory.db` (automatic `.bak` snapshot created before schema migrations).
- Use the **Export** button in the Memory Panel to save a JSON copy anytime.

## 7. Security Limitations (Important)
- LUCUS enforces **application-level** local-only inference (`127.0.0.1`/`::1` only, `cloud_router.py` blocked, redirects disabled, PostHog telemetry disabled, Tauri updater disabled).
- Default-deny permission flags in `SecurityConfig` (`allow_web_search`, `allow_messaging`, `allow_browser_automation`, `allow_mcp_stdio`, `allow_mcp_remote`, `allow_arbitrary_http`, `allow_shell_network`, `allow_software_updates`, `allow_telemetry`) are all `False`.
- **OS-level isolation:** Application permissions do **not** sandbox arbitrary approved child processes (`shell_exec`, `mcp_stdio`, Playwright Chromium, Node.js WhatsApp bridge). For strict air-gap guarantees, configure Windows Defender Firewall outbound block rules manually for non-loopback traffic.
