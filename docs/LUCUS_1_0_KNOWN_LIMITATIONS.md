# LUCUS 1.0 — Known Limitations

1. **MSVC Build Tools Unavailable (`link.exe` missing):** `cargo check`, `cargo test`, native Tauri `.exe`/`.msi` installer compilation, and live Windows system tray runtime execution are **BLOCKED BY ENVIRONMENT** on this host.
2. **Physical Microphone Input:** `sounddevice.rec()` failed with `Error querying device -1` (no active default physical microphone plugged in); live human English/Hindi/Hinglish speech transcription accuracy remains **NOT TESTED**.
3. **Optional OCR Language Packs:** Hindi OCR language packs are not installed/verified on this Windows host.
4. **Live External Connectors:** All 5 connector adapters (`github`, `google_workspace`, `microsoft_365`, `discord`, `brave_search`) were verified via mocked HTTP/request construction; live external OAuth flows require user credentials (`NOT LIVE-VERIFIED`).
5. **DPAPI Credential Portability:** Connector OAuth/API tokens are DPAPI-protected for the local Windows user/machine and cannot be restored across different machines.
6. **Win32 Background Automation Scope:** Verified for native Win32 `Edit` and `Button` controls (`PostMessageW`); complex custom/Electron/UWP frameworks remain unsupported.
