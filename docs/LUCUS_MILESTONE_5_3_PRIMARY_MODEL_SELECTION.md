# LUCUS — Milestone 5.3: Primary AI Model Selection, Evaluation & Permanent Configuration

**Date:** 2026-12-25  
**Repository:** `A:\L\LUCUS\work\lucus`  
**Branch:** `stage3/local-only-security`  
**Baseline HEAD:** `4981b5108a8a2f6cc20c6aedbf74cccfc0a1eb87`  

---

## 1. Final Selected Primary Brain
- **Model:** **`Qwen3-1.7B-Q4_K_M.gguf`** (`A:\L\Models\Qwen3-1.7B-Q4_K_M.gguf`, `1.194 GiB`, `qwen3` architecture, `Q4_K_M`)
- **Runtime:** `llama.cpp` `b13707` (`A:\L\LUCUS\runtime\llama.cpp\llama-server.exe`)
- **Default Configuration:** `ctx_size=1024`, `threads=2`, `batch_size=256`, **`enable_thinking=False`** (stored persistently in `lucus_primary_model.json` via [primary_model.py](file:///A:/L/LUCUS/work/lucus/src/openjarvis/engine/primary_model.py)).

## 2. Comparative Live Evaluation (`enable_thinking=False`, 10 Identical Prompts)

| Dimension | `Qwen3-0.6B-tools-Q4_K_M.gguf` (`ctx=2048`) | `Qwen3-1.7B-Q4_K_M.gguf` (`ctx=1024`) | Winner |
| :--- | :--- | :--- | :--- |
| **Load Time** | `1.76 s` | `3.01 s` | `0.6B` |
| **Gen Speed (TPS)** | `23.84`–`38.37` tok/s | `10.78`–`16.63` tok/s | `0.6B` |
| **Peak RSS / Loaded Avail RAM** | `972 MB` / `5,005 MB` avail | `1,990 MB` / `3,998 MB` avail (M5.2: `3,348 MB`) | Both above `3,072 MB` reserve |
| **Conversation** | `"Hello! How can I assist you today?"` | `"Hello! How can I assist you today?"` | Tie |
| **Instruction Following** | 3 verb tips < 8 words | 3 verb tips < 8 words | Tie |
| **Reasoning (`3×10` seq + `18` conc.)** | Wrong (`48 min`) | Wrong (`28 min`) | Tie (needs thinking for math) |
| **Strict JSON Output** | Valid JSON (`{"action":"open","target":"notepad.exe"}`) | Valid JSON wrapped in prose (`valid_json=False` strict) | `0.6B` |
| **Tool-Call JSON** | Valid JSON | Valid JSON | Tie |
| **Coding (`is_loopback`)** | Valid Python function | Valid Python function | Tie |
| **Summarization** | Concise & accurate | Concise & accurate | Tie |
| **English** | Adequate | Clearer & more accurate | **`1.7B`** |
| **Hindi** | **FAILED** — repetition loop (`"बारात बारात..."`) | **Coherent Devanagari sentence** | **`1.7B`** |
| **Hinglish** | **FAILED** — echoed user prompt back | **Coherent response** | **`1.7B`** |

### Thinking-Mode Comparison (Stage C)
- **Default Thinking Mode (Milestone 5.2):** Both models consumed the entire `96`-token budget in `reasoning_content` before emitting a final answer (~`7s`–`11s` per prompt on 1.7B).
- **`enable_thinking: false` (Milestone 5.3):** Eliminated `reasoning_content` (`reasoning_len=0`), dropping response latency from `~7.5s` to `1.0s`–`4.4s` on `Qwen3-1.7B-Q4_K_M.gguf` while delivering coherent final answers across conversation, coding, summarization, tool-call JSON, Hindi, and Hinglish.

## 3. Why `Qwen3-1.7B-Q4_K_M.gguf` Was Selected
1. **Multilingual Reliability:** `Qwen3-0.6B-tools-Q4_K_M.gguf` catastrophically failed Hindi (repetition loop) and Hinglish (prompt echo), disqualifying it as a general personal assistant brain.
2. **Quality & Safety Margin:** `Qwen3-1.7B-Q4_K_M.gguf` delivered strong English, coherent Hindi/Hinglish, accurate coding/tool JSON, and remained above the **3 GiB (`3,072 MB`) safety reserve** (`3,348 MB` in M5.2; `3,998 MB` in M5.3).
3. **No Auto-Switching:** `Qwen3-0.6B-tools-Q4_K_M.gguf` remains installed and selectable only through explicit user action.

## 4. Persistent Configuration, API & UI Changes
- Added [primary_model.py](file:///A:/L/LUCUS/work/lucus/src/openjarvis/engine/primary_model.py) (`PrimaryModelConfig`, `PrimaryModelStore`, `switch_primary()`).
- Added `GET /v1/lucus/models/primary` and `POST /v1/lucus/models/primary/switch` in [lucus_router.py](file:///A:/L/LUCUS/work/lucus/src/openjarvis/server/lucus_router.py) (path-traversal protected, updates config only after successful `ModelLifecycleManager` activation).
- Added primary model display and deliberate switch controls in [lucus-api.ts](file:///A:/L/LUCUS/work/lucus/frontend/src/lib/lucus-api.ts) and [LucusPanel.tsx](file:///A:/L/LUCUS/work/lucus/frontend/src/components/LucusPanel.tsx).
- Added unit/API tests in [test_primary_model.py](file:///A:/L/LUCUS/work/lucus/tests/engine/test_primary_model.py).

## 5. Known Limitations
- Multi-step arithmetic reasoning requires thinking mode (`enable_thinking=True`) or larger token budgets.
- `SmolLM3-Q4_K_M.gguf` and `phi-4-mini-instruct-q4_k_m.gguf` remain blocked by the 3 GiB RAM reserve under current available RAM (~5.2–5.9 GiB).
- Rust `cargo test` remains blocked by missing MSVC `link.exe`.
