# LUCUS — Stage 8: External Connector Ecosystem

**Repository:** `A:\L\LUCUS\work\lucus`  
**Branch:** `stage3/local-only-security`  
**HEAD:** `4981b5108a8a2f6cc20c6aedbf74cccfc0a1eb87` (preserved; no commits or pushes)  
**Pristine source:** `A:\L\LUCUS\source code\OpenJarvis-main` (untouched)

## 1. Architecture
- **Core Module:** `src/openjarvis/connectors/lucus_connectors.py`
  - `DPAPICredentialStore` — Windows DPAPI (`CryptProtectData` / `CryptUnprotectData`) encryption at rest. Secrets never appear in JSON metadata, API responses, React state, logs, or model prompts.
  - `PKCEFlowManager` — cryptographically random `state`, `S256` PKCE challenge/verifier, local loopback redirect validation, single-use replay prevention, and TTL expiration.
  - `ConnectorEcosystemManager` — multi-account management per provider, default-deny granular permissions (`read`, `search`, `create`, `update`, `delete`, `send`, `upload`, `download`, `execute`), `LOW`/`MEDIUM`/`HIGH` risk classification, `ApprovalGate` single-use scoped authorization for `MEDIUM`/`HIGH`, `EmergencyStop` enforcement, SSRF endpoint allowlisting, `256 KiB` response bound, `untrustedContent: True` tagging, and bounded audit history (`200`).
- **Catalog:** `github` (`api.github.com`), `google_workspace` (`www.googleapis.com`), `microsoft_365` (`graph.microsoft.com`), `discord` (`discord.com`), `brave_search` (`api.search.brave.com`), and `ai_provider_external` (disabled by default to preserve local-only inference).
- **API Routes (`src/openjarvis/server/lucus_router.py`):**
  - `GET /v1/lucus/connectors/catalog`
  - `GET /v1/lucus/connectors/accounts`
  - `GET /v1/lucus/connectors/history`
  - `POST /v1/lucus/connectors/accounts/connect`
  - `POST /v1/lucus/connectors/accounts/{account_id}/permissions`
  - `POST /v1/lucus/connectors/accounts/{account_id}/execute`
  - `POST /v1/lucus/connectors/accounts/{account_id}/revoke`
- **Frontend:** `frontend/src/components/LucusConnectorHub.tsx` + `LucusConnectorHub.test.tsx` mounted inside `LucusPanel.tsx`.
