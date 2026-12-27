# LUCUS — Milestone 6.0C-R: Voice API Security & Real Push-to-Talk Capture

**Repository:** `A:\L\LUCUS\work\lucus`  
**Branch:** `stage3/local-only-security`  
**ASR model:** `A:\L\Models\Qwen3-ASR-0.6B-Q8_0.gguf`  
**Audio projector:** `A:\L\Models\mmproj-Qwen3-ASR-0.6B-Q8_0.gguf`  
**Pristine source:** `A:\L\LUCUS\source code\OpenJarvis-main` (untouched)

## 1. Security Fix Applied
- **Removed** the arbitrary-path endpoint `POST /v1/lucus/voice/transcribe-file` (eliminates local filesystem probing / path traversal / UNC / symlink exposure).
- **Added** `POST /v1/lucus/voice/transcribe-upload` (`multipart/form-data`) in `src/openjarvis/server/lucus_router.py`:
  - Bounds upload size to `25 MiB` (`413` on overflow, `400` on empty).
  - Validates container **magic bytes** (`RIFF....WAVE`, `fLaC`, `OggS`, `ID3` / MPEG sync) rather than trusting caller filenames (`400` on mismatch).
  - Writes strictly to an internally generated filename (`clip_<uuid>.<ext>`) inside a dedicated `tempfile.TemporaryDirectory(prefix="lucus_ptt_")` and deletes it unconditionally in `finally:`.
  - Links cancellation to `VoicePipelineManager._cancel_event`.
  - Always returns `autoSubmitted: false`.

## 2. Verification & Remaining Limitations
- Security tests added in `tests/speech/test_qwen3_asr.py` (`test_m60cr_upload_security_and_arbitrary_path_removed`).
- **Real audio / physical microphone inference:** Unverified (no pre-existing speech sample files in repo; microphone never silently activated).
- **Local TTS:** Unavailable (no local TTS voice assets in `A:\L\Models`; cloud `edge_tts` remains blocked).
- **Rust `cargo test`:** `NOT_TESTED` (missing MSVC Build Tools `link.exe`).
