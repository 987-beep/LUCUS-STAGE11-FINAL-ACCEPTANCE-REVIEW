# LUCUS — Stage 9 Proactive Intelligence & Connector Monitoring

**Repository:** `A:\L\LUCUS\work\lucus`  
**Branch:** `stage3/local-only-security`  
**HEAD:** `4981b5108a8a2f6cc20c6aedbf74cccfc0a1eb87`

## 1. Proactive Engine & Scheduler
- **File:** `src/openjarvis/proactive/lucus_proactive.py` (`ProactiveIntelligenceEngine`, `SCHEMA_VERSION = 1`).
- **Privacy-first defaults:** `MonitoringConfig.enabled = False`, `profile = "disabled"`, `allow_connector_checks = False`, `quiet_hours_start = 22`, `quiet_hours_end = 7`.
- **Registered Handlers (`REGISTERED_HANDLERS`):** `task_reminder`, `project_review`, `connector_check`, `resource_check`. Arbitrary code/shell handlers raise `ProactiveSecurityError`.
- **Dismissed Suppression & Stale Filtering:** `create_suggestion()` checks `status IN ('pending','accepted','snoozed','dismissed')` so dismissed suggestions are not regenerated; `project_review` excludes `archived`/`completed`/`done` projects.

## 2. EmergencyStop & ResourceGuard
- **EmergencyStop:** Checked at worker tick, top of `run_due_jobs()`, before every job in the due-job loop, and inside `connector_check` before and after `ConnectorEcosystemManager.execute_tool()`.
  - Before dispatch: records `cancelled_emergency_stop` and halts remaining queued jobs.
  - After external dispatch already ran: honestly records `completed_before_stop` rather than falsely claiming cancellation.
- **ResourceGuard:** `has_sufficient_ram()` enforces `MIN_FREE_RAM_BYTES` (`3 GiB`). Under low RAM, `run_due_jobs()` defers execution (`deferred_low_ram`) and records `lastResourcePauseReason`.

## 3. Connector Monitoring Matrix (Stage 8 Reuse)
All `connector_check` dispatches route through `ConnectorEcosystemManager.execute_tool()` (`src/openjarvis/connectors/lucus_connectors.py`), using DPAPI credential storage, per-account permissions, SSRF host allowlists, redirect blocking, 256 KiB response caps, and secret redaction (`_sanitize_text`).

| Provider | Supported Tools | Auth Method | Verification Type |
|---|---|---|---|
| `github` | `list_repos`, `search_issues`, `create_issue` | `oauth2_pkce` / `api_token` | Mocked `http_client` + revocation E2E |
| `google_workspace` | `list_drive_files`, `list_calendar_events` | `oauth2_pkce` | Mocked request construction (Stage 8) |
| `microsoft_365` | `list_onedrive_files`, `list_mail_messages` | `oauth2_pkce` | Mocked request construction (Stage 8) |
| `discord` | `list_guilds`, `send_message` | `oauth2_pkce` / `bot_token` | Mocked request construction (Stage 8) |
| `brave_search` | `web_search` | `api_token` | Mocked request construction (Stage 8) |

*Note:* Live external provider calls require user-supplied credentials and explicit opt-in (`allow_connector_checks = True`); automated tests use mocked `http_client` callbacks to avoid external network side effects.
