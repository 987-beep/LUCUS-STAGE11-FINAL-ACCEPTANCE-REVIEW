# LUCUS — Milestone 11.7: Installer, Upgrade & Recovery Engineering Report

**Repository:** `A:\L\LUCUS\work\lucus`  
**Branch:** `stage3/local-only-security` | **HEAD:** `4981b5108a8a2f6cc20c6aedbf74cccfc0a1eb87`  
**Status:** **BLOCKED BY ENVIRONMENT** (Packaging configured; native `.msi`/`.exe` installer build blocked by missing MSVC `link.exe`)

## 1. Packaging & Safety Verification
- `frontend/src-tauri/tauri.conf.json`: `productName: "LUCUS"`, `version: "1.0.1"`, `identifier: "com.openjarvis.desktop"`, `updater.active: false`, `createUpdaterArtifacts: false`, strict loopback CSP.
- Models (`A:\L\Models`) and user data (`get_data_dir()`) remain external to the bundle so upgrades/uninstalls do not delete user data or models.
- **Unverified:** Fresh `.msi`/`.exe` installation, upgrade, and uninstaller execution require building on an MSVC-equipped Windows host.
