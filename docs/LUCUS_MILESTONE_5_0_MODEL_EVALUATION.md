# LUCUS — Milestone 5.0: Complete Local AI Model Inventory, Hardware Audit & Primary Brain Evaluation

**Date:** 2026-12-25  
**Repository:** `A:\L\LUCUS\work\lucus`  
**Branch:** `stage3/local-only-security`  
**Baseline HEAD:** `4981b5108a8a2f6cc20c6aedbf74cccfc0a1eb87`  
**Authoritative Model Directory:** `A:\L\Models`  

---

## 1. Model Directory Scan Summary
- **Directory Scanned:** `A:\L\Models` (recursive scan)
- **Total Discovered Files:** `13`
- **Total `.gguf` Files:** `13` (0 non-GGUF files; 0 corrupt/unreadable files)
- **Duplicate / Naming Notes:** `qwen2.5-coder-3b-instruct-q4_k_m (1).gguf` carries a `(1)` suffix typical of a browser re-download, but no duplicate copy exists in `A:\L\Models`. Three `mmproj-*` files are multimodal projectors paired with VLMs / ASR models.

## 2. Complete Model Inventory & GGUF Metadata

All 13 GGUF files were parsed directly via [model_inventory.py](file:///A:/L/LUCUS/work/lucus/src/openjarvis/engine/model_inventory.py) (`metadataStatus = ok` for all 13).

| Filename | Size (Bytes / GiB) | Family | Params | Quant | Arch | Ctx | Vocab / Tok | Category | Runtime Compat | Benchmarked |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `Qwen3-1.7B-Q4_K_M.gguf` | 1,282,439,264 (1.194 GiB) | Qwen3 | 1.7B | Q4_K_M | `qwen3` | 40,960 | 151,936 / gpt2 | Instruction-tuned LLM | Requires unavailable runtime | No |
| `SmolLM3-Q4_K_M.gguf` | 1,915,305,312 (1.784 GiB) | smollm3 | 3.1B | Q4_K_M | `smollm3` | 65,536 | 128,256 / gpt2 | Instruction-tuned LLM | Requires unavailable runtime | No |
| `phi-4-mini-instruct-q4_k_m.gguf` | 2,491,874,624 (2.321 GiB) | Phi-4 | mini | Q4_K_M | `phi3` | 131,072 | 200,064 / gpt2 | Instruction-tuned LLM | Requires unavailable runtime | No |
| `qwen2.5-coder-3b-instruct-q4_k_m (1).gguf` | 2,104,932,800 (1.960 GiB) | Qwen2.5-Coder | 3B | Q4_K_M | `qwen2` | 32,768 | 151,936 / gpt2 | Coding model | Requires unavailable runtime | No |
| `Qwen2.5-Math-1.5B-Instruct-Q4_K_M.gguf` | 986,048,544 (0.918 GiB) | Qwen2.5-Math | 1.5B | Q4_K_M | `qwen2` | 4,096 | 151,936 / gpt2 | Reasoning model | Requires unavailable runtime | No |
| `Qwen3-0.6B-tools-Q4_K_M.gguf` | 396,705,344 (0.369 GiB) | Qwen3 | 0.6B | Q4_K_M | `qwen3` | 40,960 | 151,936 / gpt2 | Tool-calling model | Requires unavailable runtime | No |
| `Qwen2.5-VL-3B-Instruct-Q4_K_M.gguf` | 1,929,901,056 (1.797 GiB) | Qwen2.5-VL | 3B | Q4_K_M | `qwen2vl` | 128,000 | 151,936 / gpt2 | Vision-language model | Requires unavailable runtime | No |
| `mmproj-Qwen2.5-VL-3B-Instruct-Q8_0.gguf` | 844,757,728 (0.787 GiB) | Qwen2.5-VL | 669M | Q8_0 | `clip` | — | — | Multimodal projector | Requires unavailable runtime | No |
| `MiniCPM-V-4_7-1B-Q4_K_M.gguf` | 672,003,680 (0.626 GiB) | Hf_V47 | 1.0B | Q4_K_M | `qwen35` | 262,144 | 248,094 / gpt2 | Vision-language model | Requires unavailable runtime | No |
| `mmproj-model-f16.gguf` | 1,110,117,984 (1.034 GiB) | Hf_V47 | 548M | BF16 | `clip` | — | — | Multimodal projector | Requires unavailable runtime | No |
| `Qwen3-ASR-0.6B-Q8_0.gguf` | 804,749,536 (0.749 GiB) | Qwen3-ASR-0.6B | 752M | Q8_0 | `qwen3vl` | 65,536 | 151,936 / gpt2 | Speech recognition model | Requires unavailable runtime | No |
| `mmproj-Qwen3-ASR-0.6B-Q8_0.gguf` | 214,392,544 (0.200 GiB) | Qwen3-ASR-0.6B | 188M | Q8_0 | `clip` | — | — | Multimodal projector | Requires unavailable runtime | No |
| `qwen3-embedding-0.6b-q8_0.gguf` | 639,150,592 (0.595 GiB) | Qwen3-Embedding | 0.6B | Q8_0 | `qwen3` | 32,768 | 151,669 / gpt2 | Embedding model | Requires unavailable runtime | No |

## 3. Actual Hardware & Runtime Audit
- **OS:** Windows 10 (`10.0.19045-SP0`, build `19045`)
- **CPU:** `Intel(R) Core(TM) i3-6100T CPU @ 3.20GHz` — **2 physical cores / 4 logical threads**; ISA verified via `IsProcessorFeaturePresent`: `SSE=True`, `SSE2=True`, `SSE3=True`, `AVX=True`, `AVX2=True`, `AVX512F=False`.
- **RAM:** **15.88 GiB** installed; **5.92 GiB** available at audit time.
- **GPU:** `Intel(R) HD Graphics 530` (1.0 GiB AdapterRAM, driver `31.0.101.2111`), no CUDA.
- **Disk:** `C:\` 247.18 GiB free / 415.92 GiB; `A:\` 133.38 GiB free / 150.00 GiB.
- **Local Runtimes:** `ollama.exe` **not installed** (`WHICH_ollama=None`, `%LOCALAPPDATA%\Programs\Ollama\ollama.exe` absent, `127.0.0.1:11434` unreachable). Only `desktop/src-tauri/binaries/ollama-aarch64-apple-darwin` (Apple Silicon) is in the repo. `llama-cli`, `llama-server`, `llama_cpp`, `ctransformers`, `faster_whisper`, `kokoro`, `onnxruntime`, and `gguf` Python packages are **not installed** (`torch`, `httpx`, `psutil` are installed).

## 4. Existing LUCUS Model Architecture Audit
- **Discovery:** `OllamaEngine` probes `http://127.0.0.1:11434/api/tags`; prior to Milestone 5.0 there was no GGUF directory scanner for `A:\L\Models`.
- **Lifecycle & Admission:** `ModelLifecycleManager` (`src/openjarvis/engine/lifecycle.py`) serializes activation with `asyncio.Lock`, checks `psutil.virtual_memory().available >= estimate_required_ram_bytes()`, and unloads the previous model via `POST /api/generate` (`keep_alive: 0`) + `/api/ps` verification.
- **Weaknesses Found:**
  1. `routes.py` passes a default footprint rather than reading the actual GGUF/Ollama model size before admission.
  2. `ModelLifecycleManager` does not reconcile externally loaded `/api/ps` models on startup.
  3. No `llama.cpp` backend adapter exists yet to run raw `.gguf` files directly without Ollama `Modelfile` import.

## 5. Benchmark Methodology & Performance Results
- **Framework:** [benchmark.py](file:///A:/L/LUCUS/work/lucus/src/openjarvis/engine/benchmark.py) defines 12 standardized quality prompts (conversation, reasoning, instructions, JSON, tool selection, tool args, coding, summarization, memory use, English, Hindi, Hinglish), simulated tools, and a strict `estimate_required_ram_bytes()` admission check.
- **Measured Performance Results:** **0 / 13 models benchmarked** (`status = not_benchmarked_no_runtime`). Because no local GGUF runtime is installed on this host and Milestone 5.0 prohibits automatic runtime installation or cloud fallback, no TPS, TTFT, or quality scores are invented.

## 6. Role Comparison & Primary Brain Recommendation (**PROVISIONAL**)

| Role | Strongest Candidate(s) | Status / Notes |
| :--- | :--- | :--- |
| **Primary Brain (PROVISIONAL)** | **`Qwen3-1.7B-Q4_K_M.gguf`** | **Best balance for i3-6100T (2C/4T) + ~5.92 GiB free RAM:** 1.194 GiB footprint leaves ample headroom for OS + KV cache + voice; 40K context; Qwen3 multilingual (English/Hindi/Hinglish) + chat template. |
| **Alternative Primary (Higher Quality, Slower)** | `SmolLM3-Q4_K_M.gguf` (1.784 GiB, 3.1B) / `phi-4-mini-instruct-q4_k_m.gguf` (2.321 GiB) | Tighter RAM margin (~4.4–4.8 GiB required with 2K ctx + 2.4 GiB reserve) and slower CPU-only token/s on 2C/4T. |
| **Tool Brain** | `Qwen3-0.6B-tools-Q4_K_M.gguf` (0.369 GiB) | Ultra-lightweight specialist for fast tool routing if needed. |
| **Coding Brain** | `qwen2.5-coder-3b-instruct-q4_k_m (1).gguf` (1.960 GiB) | Lazy-loaded specialist for code tasks when RAM permits. |
| **Vision Brain** | `Qwen2.5-VL-3B-Instruct-Q4_K_M.gguf` + `mmproj-Qwen2.5-VL-3B-Instruct-Q8_0.gguf` (2.584 GiB combined) | Lighter alternative: `MiniCPM-V-4_7-1B-Q4_K_M.gguf` + `mmproj-model-f16.gguf` (1.660 GiB combined). |
| **Embedding Brain** | `qwen3-embedding-0.6b-q8_0.gguf` (0.595 GiB) | Q8_0 embedding model compatible with local memory retrieval once runtime is installed. |
| **Speech Models** | `Qwen3-ASR-0.6B-Q8_0.gguf` + `mmproj-Qwen3-ASR-0.6B-Q8_0.gguf` (0.949 GiB) | ASR model pair; no TTS GGUF/Kokoro model is present in `A:\L\Models`. |

**Recommendation Summary:** **`Qwen3-1.7B-Q4_K_M.gguf`** is recommended as LUCUS's **Primary Brain (PROVISIONAL)** because it fits comfortably inside the observed **5.92 GiB available RAM** alongside Windows 10, FastAPI, and future voice workloads, while offering modern Qwen3 instruction-following and multilingual capability. **No permanent model configuration was changed in this milestone.** Live benchmarking is required once Ollama for Windows or `llama.cpp` (AVX2) is installed.

## 7. Security Findings
- All probes use numeric loopback (`127.0.0.1`) with `follow_redirects=False` and `assert_loopback_inference_url()`.
- Zero cloud inference, zero automatic downloads, zero model file modifications, and zero arbitrary filesystem exposure in `GET /v1/lucus/models/inventory` (locked to `LUCUS_MODELS_DIR` / `A:\L\Models`).
