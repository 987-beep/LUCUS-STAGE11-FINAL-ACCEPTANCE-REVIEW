# LUCUS — Milestone 6.0: Natural Voice Assistant

**Repository:** `A:\L\LUCUS\work\lucus`  
**Branch:** `stage3/local-only-security`  
**Pristine source:** `A:\L\LUCUS\source code\OpenJarvis-main` (untouched)

## 1. Installed Asset & Library Audit
- **`A:\L\Models` scan (read-only):** 0 speech/STT/TTS models present (only the 13 GGUF LLM files).
- **Python audio libraries:**
  - Installed: `sounddevice`, `torch`, `numpy`, `edge_tts` (**blocked** — cloud service).
  - Missing local STT/TTS: `faster-whisper`, `whisper`, `kokoro`, `pyttsx3`, `piper`, `vosk`, `pyaudio`.
- No models were downloaded and no external packages were installed.

## 2. Implemented Architecture
- Module: `src/openjarvis/speech/lucus_voice.py`
  - `VoicePipelineManager` (thread-safe state, `VoiceConfig`, interruption/cancellation via `threading.Event`).
  - `assert_local_speech_provider()` — strictly blocks cloud speech providers (`edge_tts`, `deepgram`, `elevenlabs`, `openai_tts`, `cartesia_tts`).
  - `list_audio_devices()` — real local device enumeration via `sounddevice.query_devices()` with graceful fallback.
  - Privacy defaults: `wake_word_enabled=False`, `persist_raw_audio=False`, `mode="push_to_talk"`.
- API endpoints in `src/openjarvis/server/lucus_router.py`:
  - `GET /v1/lucus/voice/status`
  - `GET /v1/lucus/voice/devices`
  - `POST /v1/lucus/voice/interrupt`
  - `POST /v1/lucus/voice/config`

## 3. Multilingual Status & Limitations
- English, Hindi, and Hinglish language preferences (`auto`, `en`, `hi`, `hinglish`) are supported in config/API metadata.
- **Honest status:** Actual local STT and TTS inference for English, Hindi, and Hinglish are **not yet verified** because local `faster-whisper` and `kokoro`/`piper` packages and model weights are not installed on this host.
- `edge_tts` is installed in Python but intentionally blocked under LUCUS's strict local-only policy.
- `cargo test` remains `NOT_TESTED` due to missing MSVC Build Tools (`link.exe`).
