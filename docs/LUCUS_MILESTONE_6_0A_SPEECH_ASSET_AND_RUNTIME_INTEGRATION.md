# LUCUS — Milestone 6.0A: Existing Speech Asset Verification & Local Engine Integration

**Repository:** `A:\L\LUCUS\work\lucus`  
**Branch:** `stage3/local-only-security`  
**Authoritative model directory:** `A:\L\Models` (read-only)  
**Pristine source:** `A:\L\LUCUS\source code\OpenJarvis-main` (untouched)

## 1. Corrected Speech Asset Inventory (`A:\L\Models`)
The Milestone 6.0 scan used the regex `whisper|kokoro|piper|tts|stt|vosk|speech|voice`, which **omitted `asr`**. A fresh full recursive inventory of all 13 `.gguf` files confirms:

| File | Size (bytes) | Role |
| :--- | ---: | :--- |
| `A:\L\Models\Qwen3-ASR-0.6B-Q8_0.gguf` | `804,749,536` | Local ASR language/decoder model |
| `A:\L\Models\mmproj-Qwen3-ASR-0.6B-Q8_0.gguf` | `214,392,544` | Local ASR audio multimodal projector |

No TTS voice models (e.g., Kokoro, Piper, OuteTTS) exist in `A:\L\Models`.

## 2. Installed Local Runtime Binaries (`A:\L\LUCUS\runtime\llama.cpp\`)
- `llama-server.exe` (`10,240` bytes) + `llama-server-impl.dll` (`10,701,312` bytes) — matched 16 lines for `mmproj|audio|asr|speech|whisper|mtmd` in `--help`.
- `llama-mtmd-cli.exe` (`99,840` bytes) + `mtmd.dll` (`3,519,488` bytes) — multimodal CLI for `--mmproj` audio/vision inference.
- `llama-tts.exe` (`50,176` bytes) — bundled TTS CLI (requires a compatible local TTS GGUF model, none currently present in `A:\L\Models`).

## 3. Local TTS Asset Status & Recommendations
- Installed Python packages: `sounddevice`, `torch`, `numpy`, `edge_tts` (**blocked** — cloud service).
- Missing local TTS packages: `kokoro`, `piper`, `pyttsx3`.
- Missing local TTS voice assets in `A:\L\Models`: **0 TTS models present**.
- **Separate user authorization required** before downloading any TTS model/voice assets or installing `kokoro`/`piper`/`faster-whisper`.

## 4. Safety & Execution Boundaries Preserved
- No models downloaded, moved, renamed, or deleted.
- No packages installed; `edge_tts` remains blocked.
- No commits, pushes, or pristine-source changes.
