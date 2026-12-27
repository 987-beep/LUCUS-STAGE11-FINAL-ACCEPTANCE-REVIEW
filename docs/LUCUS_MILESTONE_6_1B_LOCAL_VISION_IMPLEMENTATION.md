# LUCUS — Milestone 6.1B: Local Vision & Screen Understanding Implementation

**Repository:** `A:\L\LUCUS\work\lucus`  
**Branch:** `stage3/local-only-security`  
**HEAD:** `4981b5108a8a2f6cc20c6aedbf74cccfc0a1eb87` (preserved; no commits or pushes)  
**Authoritative models:** `A:\L\Models`  
**Runtime:** `A:\L\LUCUS\runtime\llama.cpp\llama-mtmd-cli.exe` (`1.2.0-dev`, build `13707`)  
**Pristine source:** `A:\L\LUCUS\source code\OpenJarvis-main` (untouched)

## 1. Implemented Architecture
- **Provider:** `src/openjarvis/vision/local_vlm.py`
  - Supports existing local pairs: `minicpm_v_1b` (`MiniCPM-V-4_7-1B-Q4_K_M.gguf` + `mmproj-model-f16.gguf`) and `qwen25_vl_3b` (`Qwen2.5-VL-3B-Instruct-Q4_K_M.gguf` + `mmproj-Qwen2.5-VL-3B-Instruct-Q8_0.gguf`).
  - `list_monitors()` enumerates monitors via `mss` without capturing pixels.
  - `validate_and_resize_image()` validates PNG/JPEG/WEBP magic bytes, decodes with `PIL.Image`, rejects corrupt/empty/oversized (`>15 MiB` or `>8192px`) images, and resizes safely to `≤ 768×768` PNG.
  - `LocalVisionProvider` wraps `llama-mtmd-cli.exe` with local-only flags (`-m`, `--mmproj`, `--image`, `-p`, `--no-mmproj-offload`, `-t 2`, `-c 1024`), cancellation via `threading.Event`, timeout, guaranteed subprocess cleanup, and unconditional temp-file deletion inside `tempfile.TemporaryDirectory(prefix="lucus_vis_")`.
  - Every response is marked `untrustedContent: true` and never triggers automated PC actions.
- **API routes (`src/openjarvis/server/lucus_router.py`):**
  - `GET /v1/lucus/vision/status`
  - `GET /v1/lucus/vision/monitors`
  - `POST /v1/lucus/vision/analyze-upload` (bounded upload, PIL validated, `EmergencyStop` checked)
  - `POST /v1/lucus/vision/cancel`
- **Tests:** `tests/vision/test_local_vision.py`.

## 2. Security & Boundaries Preserved
- No automatic screenshots, background capture, camera access, or cloud vision fallbacks.
- No models downloaded, no packages installed, no commits or pushes.
- `cargo test` remains `NOT_TESTED` (missing MSVC Build Tools `link.exe`).
