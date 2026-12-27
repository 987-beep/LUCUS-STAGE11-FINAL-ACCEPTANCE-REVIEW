# LUCUS — Stage 7: Advanced PC Intelligence & Safe Automation

**Repository:** `A:\L\LUCUS\work\lucus`  
**Branch:** `stage3/local-only-security`  
**HEAD:** `4981b5108a8a2f6cc20c6aedbf74cccfc0a1eb87` (preserved; no commits or pushes)  
**Pristine source:** `A:\L\LUCUS\source code\OpenJarvis-main` (untouched)

## 1. Existing Architecture Reused
- `PCControlManager`, `ApprovalGate`, `EmergencyStop` (`src/openjarvis/automation/pc_control.py`)
- `BackgroundAutomationManager`, `WindowMessageProvider` (`src/openjarvis/automation/background_control.py`)
- `AdapterRegistry` (`src/openjarvis/automation/app_adapters.py`)
- `WindowsUIAutomationProvider` (`src/openjarvis/automation/uia_provider.py`)
- Evidence-based `compatibility.py` registry.

## 2. Stage 7 Additions
- **Module:** `src/openjarvis/automation/pc_intelligence.py`
  - `discover_running_windows()` — enumerates visible top-level Windows applications via `EnumWindows` + `psutil` (`hwnd`, `pid`, `exe`, `title`, `visible`).
  - `launch_allowlisted_app()` — strictly allowlisted built-in Windows apps (`notepad`, `calculator`, `explorer`), rejecting arbitrary paths and respecting `EmergencyStop`.
  - `classify_risk()` — Risk Levels `0` (read-only), `1` (reversible), `2` (content edit), `3` (sensitive/external), `4` (prohibited: credential theft, keylogging, UAC bypass, arbitrary shell — always blocked).
  - `build_action_plan()` — structured preview plans before execution.
  - `BoundedWorkflowManager` — max 10 steps, per-step risk validation, cancellation, and history bounds.
- **API routes (`src/openjarvis/server/lucus_router.py`):**
  - `GET /v1/lucus/pc/apps/running`
  - `POST /v1/lucus/pc/plan`
  - `POST /v1/lucus/pc/workflows`
  - `POST /v1/lucus/pc/workflows/{wf_id}/cancel`
- **Frontend:** `frontend/src/components/LucusPCControlWorkspace.tsx` + `LucusPCControlWorkspace.test.tsx` mounted in `LucusPanel.tsx`.

## 3. Application Compatibility Matrix (Honest Evidence)
| Application | Read-only inspection | UI Automation | Background action | Foreground action | Verified |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **Native Win32 EDIT/BUTTON** | Supported (`EnumWindows`) | Partial (`uia_provider`) | Supported (`PostMessageW`) | Explicit approval only | Yes (`test_live_background_isolation.py`, `test_milestone_42_security.py`) |
| **Notepad / File Explorer** | Supported (`EnumWindows`) | Partial | Limited to native child controls | Explicit approval only | `EnumWindows` discovery verified |
| **Chromium / Electron / Browsers** | Window title/PID only | Limited | **Not claimed** | Explicit approval only | N/A |

## 4. Known Limitations
- Background `PostMessageW` is verified only for native Win32 `EDIT` and `BUTTON` controls, not arbitrary Chromium/Electron apps.
- `cargo test` remains `NOT_TESTED` (missing MSVC Build Tools `link.exe`).
