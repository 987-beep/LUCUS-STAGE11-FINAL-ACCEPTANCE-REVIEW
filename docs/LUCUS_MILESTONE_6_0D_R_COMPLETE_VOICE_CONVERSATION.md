# LUCUS — Milestone 6.0D-R: Complete User-Controlled Voice Conversation

**Repository:** `A:\L\LUCUS\work\lucus`  
**Branch:** `stage3/local-only-security`  
**ASR model:** `A:\L\Models\Qwen3-ASR-0.6B-Q8_0.gguf`  
**Audio projector:** `A:\L\Models\mmproj-Qwen3-ASR-0.6B-Q8_0.gguf`  
**Runtime:** `A:\L\LUCUS\runtime\llama.cpp\llama-mtmd-cli.exe` (`1.2.0-dev`, build `13707`)  
**Pristine source:** `A:\L\LUCUS\source code\OpenJarvis-main` (untouched)

## 1. Files Changed & Created
- `src/openjarvis/server/lucus_router.py` — added stdlib `wave` header validation (`_validate_wav_bytes`) to `POST /v1/lucus/voice/transcribe-upload`: validates channel count (`1`–`2`), sample rate (`8000`–`48000 Hz`), sample width (`1`–`4` bytes), non-zero frames, and duration (`<= 120s`).
- `frontend/src/components/LucusVoiceConversationSection.tsx` — integrated voice conversation UI with ASR/TTS availability indicators, microphone device dropdown, language selector (`auto`, `en`, `hi`, `hinglish`), explicit audio upload, editable transcript review box, **Send Transcript**, and **Cancel** (`interruptLucusVoice`).
- `frontend/src/components/LucusPanel.tsx` — mounted `LucusVoiceConversationSection`.
- `frontend/src/components/LucusVoiceConversationSection.test.tsx` — Vitest render test.
- `tests/speech/test_qwen3_asr.py` — added `test_m60dr_wav_decode_duration_and_channel_validation`.

## 2. Security & Boundaries Preserved
- No arbitrary filesystem path endpoints (`transcribe-file` remains `404`).
- No silent microphone activation, wake word, or auto-submission of transcripts.
- Local-only policy: cloud `edge_tts` remains blocked; TTS is explicitly shown as `Unavailable (local only)`.
- No models downloaded, no packages installed, no commits or pushes.

## 3. Remaining Unverified Items
- Live physical microphone recording and genuine EN/HI/Hinglish Qwen3-ASR inference remain **unverified** (no pre-existing speech sample files in repo).
- `cargo test` remains `NOT_TESTED` (missing MSVC Build Tools `link.exe`).
