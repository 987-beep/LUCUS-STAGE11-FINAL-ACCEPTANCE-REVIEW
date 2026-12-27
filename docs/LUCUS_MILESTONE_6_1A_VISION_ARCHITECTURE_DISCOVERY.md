# LUCUS — Milestone 6.1A: Local Vision Architecture & Asset Discovery

**Repository:** `A:\L\LUCUS\work\lucus`  
**Branch:** `stage3/local-only-security`  
**HEAD:** `4981b5108a8a2f6cc20c6aedbf74cccfc0a1eb87` (read-only discovery; no code edits, no commits/pushes)  
**Authoritative model directory:** `A:\L\Models`  
**Pristine source:** `A:\L\LUCUS\source code\OpenJarvis-main` (untouched)

## 1. Verified Vision Assets (`A:\L\Models`)

| File | Size (bytes) | Size (MiB) | Pair / Role |
| :--- | ---: | ---: | :--- |
| `MiniCPM-V-4_7-1B-Q4_K_M.gguf` | `672,003,680` | `640.9` | **Lightweight candidate** main VLM |
| `mmproj-model-f16.gguf` | `1,110,117,984` | `1,058.7` | MiniCPM-V multimodal projector (FP16) |
| `Qwen2.5-VL-3B-Instruct-Q4_K_M.gguf` | `1,929,901,056` | `1,840.5` | **Higher-capacity candidate** main VLM |
| `mmproj-Qwen2.5-VL-3B-Instruct-Q8_0.gguf` | `844,757,728` | `805.6` | Qwen2.5-VL multimodal projector (Q8_0) |

## 2. Installed Runtime & Python Image Libraries
- **llama.cpp vision binaries (`A:\L\LUCUS\runtime\llama.cpp\`):**
  - `llama-mtmd-cli.exe` (`99,840` bytes) + `mtmd.dll` (`3,519,488` bytes) — unified multimodal CLI (`-m <model> --mmproj <mmproj> --image <file> -p <prompt> --no-mmproj-offload -t 2`).
  - Also present: `llama-qwen2vl-cli.exe`, `llama-minicpmv-cli.exe`, `llama-llava-cli.exe`, `llama-gemma3-cli.exe` (`27,648` bytes each).
- **Python libraries:** `PIL=True`, `mss=True`, `pyautogui=True`, `pygetwindow=True`, `cv2=False`.

## 3. Hardware Feasibility (Intel i3-6100T 2C/4T, 16 GB RAM, No CUDA, ≥3 GiB Reserve)
- **MiniCPM-V-4_7-1B + `mmproj-model-f16.gguf`:** ~`1.70 GiB` combined weights. Estimated peak RSS ~`2.4–3.2 GiB` with `ctx=1024` and resized image (`≤ 768×768`).
- **Qwen2.5-VL-3B + `mmproj-Qwen2.5-VL-3B-Instruct-Q8_0.gguf`:** ~`2.58 GiB` combined weights. Estimated peak RSS ~`3.5–4.5 GiB` with `ctx=1024`.
- **Single-active-model rule:** Vision inference **must not** run concurrently with the primary `Qwen3-1.7B-Q4_K_M.gguf` LLM server; reuse `ModelLifecycleManager` and `CPUWorkScheduler` to unload/serialize heavy models and preserve the `3 GiB` free-RAM reserve.
- **Expected latency:** CPU-only vision encoding + generation on 2 cores will be slow (tens of seconds per screenshot); acceptable for explicit on-demand screen questions, not continuous real-time video.

## 4. Security & Privacy Architecture Proposal
- **Explicit user-triggered capture only** (via `mss` or explicit image upload). No background screenshots, no surveillance, no camera activation.
- **Temporary image lifecycle:** Store strictly inside a dedicated `tempfile.TemporaryDirectory(prefix="lucus_vis_")`, validate magic bytes and dimensions via `PIL.Image`, resize down to bounded resolution, and delete unconditionally in `finally:`.
- **Local-only inference:** Never pass `-hf`, `--mmproj-url`, or invoke cloud vision APIs.
- **Untrusted visual output:** Treat all VLM responses as untrusted input; any subsequent PC action requires `ApprovalGate` and respects `EmergencyStop`.

## 5. Proposed Integration Points
- Provider: `src/openjarvis/vision/local_vlm.py` (wrapping `llama-mtmd-cli.exe` with `cancel_event`, timeout, subprocess cleanup, and 3 GiB RAM check).
- API: `GET /v1/lucus/vision/status`, `POST /v1/lucus/vision/analyze-upload` (bounded, magic-byte + PIL validated), `POST /v1/lucus/vision/capture-once` (explicit single-shot screenshot via `mss`).
- UI: Dedicated **Screen Understanding** section inside `LucusPanel.tsx` with explicit **Capture Screen** / **Upload Image**, preview, prompt input, **Cancel**, and clear local-only/untrusted-output notice.

## 6. Feasibility Verdict
**READY WITH LIMITATIONS** — Compatible local VLM + projector pairs, `llama-mtmd-cli.exe`, `PIL`, and `mss` are already installed. Limitations: CPU-only latency on i3-6100T, mandatory single-active-model serialization against `Qwen3-1.7B`, and no camera/video support in Milestone 6.1.
