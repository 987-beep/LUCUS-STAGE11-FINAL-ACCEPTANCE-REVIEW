# LUCUS — Milestone 6.0B: Qwen3-ASR Real Inference & Voice Pipeline Integration

**Repository:** `A:\L\LUCUS\work\lucus`  
**Branch:** `stage3/local-only-security`  
**ASR model:** `A:\L\Models\Qwen3-ASR-0.6B-Q8_0.gguf` (`804,749,536` bytes)  
**Audio projector:** `A:\L\Models\mmproj-Qwen3-ASR-0.6B-Q8_0.gguf` (`214,392,544` bytes)  
**Runtime:** `A:\L\LUCUS\runtime\llama.cpp\llama-mtmd-cli.exe` (`99,840` bytes)  
**Pristine source:** `A:\L\LUCUS\source code\OpenJarvis-main` (untouched)

## 1. Runtime Compatibility Evidence
`llama-mtmd-cli.exe --help` explicitly documents:
```
Usage: A:\L\LUCUS\runtime\llama.cpp\llama-mtmd-cli.exe [options] -m <model> --mmproj <mmproj> --image <image> --audio <audio> -p <prompt>
  -m and --mmproj are required
  to disable using GPU for mmproj model, add --no-mmproj-offload
```
Local-only flags used by `Qwen3ASRProvider`: `-m`, `--mmproj`, `--audio`, `-p`, `--no-mmproj-offload`, `-t 2`, `-c 1024`. Never passes `-hf` or `--mmproj-url`.

## 2. Implemented Provider
- Module: `src/openjarvis/speech/qwen3_asr.py`
  - `Qwen3ASRProvider` with explicit asset validation (`status()`), bounded audio size (`25 MiB`), extension allowlist (`.wav`, `.mp3`, `.flac`, `.ogg`), cancellation via `threading.Event`, timeout enforcement, and guaranteed subprocess cleanup.
- Tests: `tests/speech/test_qwen3_asr.py`.

## 3. Physical Audio & TTS Status
- Physical microphone recording and live EN/HI/Hinglish speech recognition tests were **not** executed automatically (no silent microphone activation; no pre-existing speech sample files in the repo).
- Local TTS remains pending (no local TTS voice model weights in `A:\L\Models`; cloud `edge_tts` remains blocked).
- `cargo test` remains `NOT_TESTED` (missing MSVC Build Tools `link.exe`).
