# LUCUS — Milestone 5.1: Local Inference Runtime Evaluation & Primary Brain Validation

**Date:** 2026-12-25  
**Repository:** `A:\L\LUCUS\work\lucus`  
**Branch:** `stage3/local-only-security`  
**Baseline HEAD:** `4981b5108a8a2f6cc20c6aedbf74cccfc0a1eb87`  
**Model Directory:** `A:\L\Models`  

---

## 1. Runtime Options Investigated
- **`llama.cpp` (`llama-server.exe` Windows x64 AVX2 portable build)** — NOT installed (`EXE_llama-server=None`).
- **Ollama (`ollama.exe` / `127.0.0.1:11434`)** — NOT installed (`EXE_ollama=None`, `127.0.0.1:11434` unreachable).
- **`llama-cpp-python`** — NOT installed (`PKG_llama_cpp=False`); blocked from source build on this host due to Python 3.14 + missing MSVC Build Tools (`link.exe`).
- **`ctransformers`** — NOT installed (`PKG_ctransformers=False`); lacks support for `qwen3`, `smollm3`, `qwen2vl`, `qwen3vl`, `qwen35`.

## 2. Recommended Runtime & Installation Requirements
- **Recommended Primary Runtime:** **`llama.cpp` (`llama-server.exe`, Windows x64 AVX2 portable ZIP)** from `ggml-org/llama.cpp` GitHub Releases (MIT License), with Ollama retained as a supported secondary local-only backend.
- **Why:**
  1. **Zero Admin / Zero Disk Duplication:** Portable ZIP extracts to a user-writable folder (e.g., `A:\L\LUCUS\runtime\llama-cpp\`, ~30–60 MB) and loads `A:\L\Models\*.gguf` in-place without copying 1–2.5 GB blobs.
  2. **Hardware Match:** Targets i3-6100T `AVX2=True` (`--threads 2` for physical cores) with ~50–100 MB runtime overhead.
  3. **Process Isolation & Unload Determinism:** Terminating the `llama-server.exe` child process deterministically releases 100% of model RAM.
  4. **Multimodal & Embeddings:** Native `--mmproj` and `--embedding` flags cover VLMs, ASR, and embedding GGUFs.
- **Authorization Boundary:** No runtime was downloaded or installed in Milestone 5.1.

## 3. Model Compatibility Matrix (against `llama.cpp` `llama-server`)
- **Compatible:** `Qwen3-1.7B-Q4_K_M.gguf`, `SmolLM3-Q4_K_M.gguf`, `qwen2.5-coder-3b-instruct-q4_k_m (1).gguf`, `Qwen2.5-Math-1.5B-Instruct-Q4_K_M.gguf` (4K ctx limit), `Qwen3-0.6B-tools-Q4_K_M.gguf`, `qwen3-embedding-0.6b-q8_0.gguf` (`--embedding`).
- **Compatible with limitations:**
  - `phi-4-mini-instruct-q4_k_m.gguf` (2.321 GiB; tight RAM headroom on 6.13 GiB available).
  - `Qwen2.5-VL-3B-Instruct-Q4_K_M.gguf` + `mmproj-Qwen2.5-VL-3B-Instruct-Q8_0.gguf` (2.584 GiB combined; requires `--mmproj`).
  - `MiniCPM-V-4_7-1B-Q4_K_M.gguf` + `mmproj-model-f16.gguf` (1.660 GiB combined; requires recent `llama.cpp` `qwen35` + `clip`).
  - `Qwen3-ASR-0.6B-Q8_0.gguf` + `mmproj-Qwen3-ASR-0.6B-Q8_0.gguf` (0.949 GiB; ASR audio projector, not a chat LLM).

## 4. Benchmarks, Resource Measurements & Primary Candidates
- **Measured Host RAM at Milestone 5.1 Audit:** `15.88 GiB` total, **`6.13 GiB` available**.
- **Actual Benchmarks:** **NOT BENCHMARKED** (no local GGUF runtime installed; zero fabricated metrics).
- **Primary Model Candidates (Unchanged / Provisional):**
  1. **`Qwen3-1.7B-Q4_K_M.gguf`** (1.194 GiB) — strongest provisional primary candidate for 6.13 GiB available RAM + 2C/4T CPU.
  2. `SmolLM3-Q4_K_M.gguf` (1.784 GiB) — secondary candidate if live RAM headroom and TPS prove acceptable.
  3. `phi-4-mini-instruct-q4_k_m.gguf` (2.321 GiB) — tightest RAM margin; likely too heavy alongside voice/OS overhead.
- **No permanent primary model was selected or configured.**

## 5. Architecture Integration & Security
- Added [llama_runtime.py](file:///A:/L/LUCUS/work/lucus/src/openjarvis/engine/llama_runtime.py) (`LlamaServerConfig`, `find_llama_server`, `build_llama_server_command`) enforcing `assert_loopback_inference_url()` (`127.0.0.1` only) and `estimate_required_ram_bytes()` before subprocess launch.
- Extended `ModelLifecycleManager.unload_active_model()` and `ensure_model_active()` in [lifecycle.py](file:///A:/L/LUCUS/work/lucus/src/openjarvis/engine/lifecycle.py) with an optional `unload_fn` hook so `llama-server` subprocess termination plugs directly into the single existing lifecycle manager.
- Added unit tests in [test_llama_runtime.py](file:///A:/L/LUCUS/work/lucus/tests/engine/test_llama_runtime.py).

## 6. Remaining Blockers
- **Runtime Installation Required (User-Authorized):** Extracting a portable `llama-server.exe` (`win-avx2-x64`) or installing Ollama for Windows is required before live token-generation benchmarks can execute.
- **Rust `cargo test`:** Still blocked on this host by missing MSVC `link.exe`.
