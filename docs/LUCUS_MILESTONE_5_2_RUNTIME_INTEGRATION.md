# LUCUS — Milestone 5.2: Local Runtime Installation, Live Inference & Real Benchmarks

**Date:** 2026-12-25  
**Repository:** `A:\L\LUCUS\work\lucus`  
**Branch:** `stage3/local-only-security`  
**Baseline HEAD:** `4981b5108a8a2f6cc20c6aedbf74cccfc0a1eb87`  
**Status:** **COMPLETE (`LIVE_VERIFIED` for runtime, lifecycle, and 2 admitted models; 2 larger models safely blocked by 3 GiB RAM reserve)**

---

## 1. Installed Runtime Details (`VERIFIED`)
- **Source:** `ggml-org/llama.cpp` release `b13707` (`prerelease: true`), Asset ID `937305915`, `llama-b13707-bin-win-cpu-x64.zip`
- **Size:** `27,791,408` bytes (**MATCH**) | **SHA256:** `43df854f2eff4a4e9ab902e8dd3a1c99876b62c6ac0b9e0337f3323d512816a8` (**MATCH**)
- **Installed Path:** `A:\L\LUCUS\runtime\llama.cpp\` (`52` files, `72,869,661` bytes / `69.49 MiB`)
- **Version:** `version: 1.2.0-dev (build 13707, commit 6db905fd7)` — built with Clang 22.1.8 for Windows x86_64
- **CPU Backend:** Dynamic GGML CPU dispatch (`ggml-cpu-haswell.dll`, `ggml-cpu-alderlake.dll`, `ggml-cpu-skylakex.dll`, etc.; `CPU_AVX2=True` on i3-6100T).
- **PE Check:** `llama-server.exe` and `llama-server-impl.dll` verified `0x8664` (Windows x64).

## 2. Live Inference & Benchmark Results (`LIVE_VERIFIED`)
Settings: `--host 127.0.0.1 --port 11435 --threads 2 --batch-size 256`, `follow_redirects=False`, strict **3 GiB (`3072 MB`) safety reserve**.

| Model | Ctx | Admission | Load (s) | Stream TTFT (ms) | Gen Speed (tok/s) | RSS Loaded / Peak (MB) | System RAM Before / Loaded / After Stop (MB) | Stop (s) | Port Free | Status |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **`Qwen3-0.6B-tools-Q4_K_M.gguf`** | `2048` | Admitted (`4,568 MB` req) | `6.46` | `140.4` | `29.52`–`40.06` | `886` / `1,021` | `5,401` / `4,610` / `5,467` | `0.09` | `True` | `LIVE_VERIFIED` |
| **`Qwen3-1.7B-Q4_K_M.gguf`** | `1024` | Admitted (`5,112 MB` req) | `14.07` | `411.9` | `9.38`–`14.62` | `1,891` / `2,034` | `5,257` / `3,348` / `5,558` | `0.16` | `True` | `LIVE_VERIFIED` |
| **`SmolLM3-Q4_K_M.gguf`** | `1024` | Blocked (`5,867 MB` req > `5,568 MB` avail) | — | — | — | — | — | — | — | `skipped_insufficient_ram` |
| **`phi-4-mini-instruct-q4_k_m.gguf`** | `1024` | Blocked (`6,554 MB` req > `5,558 MB` avail) | — | — | — | — | — | — | — | `skipped_insufficient_ram` |

### Key Live Observations
- **First Genuine Local Inference:** Both `Qwen3-0.6B-tools-Q4_K_M.gguf` (PID `16872`, avg CPU `138.4%`, streaming 32 chunks in `0.86s`) and `Qwen3-1.7B-Q4_K_M.gguf` (PID `15496`, avg CPU `138.0%`, streaming 32 chunks in `2.51s`) completed 10/10 prompt evaluations + streaming TTFT + `health_check()` + graceful shutdown + full RAM recovery.
- **Qwen3 Thinking-Mode Finding (Important for Milestone 5.3):** Both Qwen3 models run in thinking mode by default (`reasoning_content` / internal chain-of-thought), consuming the 96-token budget before emitting final JSON/tool/Hindi/Hinglish answers. Disabling thinking (`/no_think` or `enable_thinking: false`) should be tested in Milestone 5.3.
- **3 GiB Safety Reserve Enforced:** `Qwen3-1.7B-Q4_K_M.gguf` at `ctx=2048` (`5,624 MB` req) and `SmolLM3`/`phi-4-mini` at `ctx=1024` were cleanly blocked without risking Windows stability.

## 3. Architecture, Security & Lifecycle Verification
- **`IMPLEMENTED` / `UNIT_TESTED` / `MOCK_VERIFIED`:** `LlamaServerManager` ([llama_runtime.py](file:///A:/L/LUCUS/work/lucus/src/openjarvis/engine/llama_runtime.py)), `ModelLifecycleManager` ([lifecycle.py](file:///A:/L/LUCUS/work/lucus/src/openjarvis/engine/lifecycle.py)), `GET /v1/lucus/runtime/status` ([lucus_router.py](file:///A:/L/LUCUS/work/lucus/src/openjarvis/server/lucus_router.py)), read-only runtime display ([LucusPanel.tsx](file:///A:/L/LUCUS/work/lucus/frontend/src/components/LucusPanel.tsx)).
- **Security:** `127.0.0.1` loopback only, `follow_redirects=False`, zero cloud inference/fallback, zero model downloads, zero model duplication, zero PATH/firewall/admin changes.
- **Remaining Blockers:**
  - `SmolLM3-Q4_K_M.gguf` and `phi-4-mini-instruct-q4_k_m.gguf` require more available system RAM (>5.9 GiB / >6.5 GiB free) to pass the 3 GiB safety reserve.
  - Rust `cargo test` remains blocked by missing MSVC `link.exe`.
- **Next Milestone (5.3):** Evaluate `Qwen3-1.7B-Q4_K_M.gguf` (with thinking disabled) vs `Qwen3-0.6B-tools-Q4_K_M.gguf` and make the final primary brain selection. **No permanent primary model was configured in Milestone 5.2.**
