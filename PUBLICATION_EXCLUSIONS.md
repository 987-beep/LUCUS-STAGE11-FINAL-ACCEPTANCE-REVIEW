# Publication Exclusions

Total excluded entries: **49**

Note: Production Rust security modules (`guardrails.rs`, `scanner.rs`, `taint.rs`) and `docs/user-guide/security.md` were **restored** after confirming they contain only synthetic examples and regex rules.

## Secret Scan Scope & Limitations
- Scanned all text files under 2 MiB in the staging tree for `ghp_/gho_/ghu_/ghs_/ghr_`, `sk-`, `xox*-`, `AIza*`, and PEM private key headers.
- Limitations: Regex scanning detects pattern-matched credentials only and cannot prove absence of arbitrary unformatted secrets; synthetic test patterns inside security scanners (`scanner.rs`, `taint.rs`, `guardrails.rs`, `test_*.py`) are expected.

| Path / Pattern | Reason |
|---|---|
| `.git/` | excluded directory (cache/venv/build/vault/git) |
| `frontend/node_modules/` | excluded directory (cache/venv/build/vault/git) |
| `frontend/src-tauri/target/` | excluded directory (cache/venv/build/vault/git) |
| `src/openjarvis/__pycache__/` | excluded directory (cache/venv/build/vault/git) |
| `src/openjarvis/agents/__pycache__/` | excluded directory (cache/venv/build/vault/git) |
| `src/openjarvis/agents/hybrid/__pycache__/` | excluded directory (cache/venv/build/vault/git) |
| `src/openjarvis/agents/hybrid/skillorchestra/__pycache__/` | excluded directory (cache/venv/build/vault/git) |
| `src/openjarvis/agents/hybrid/skillorchestra/prompts/__pycache__/` | excluded directory (cache/venv/build/vault/git) |
| `src/openjarvis/analytics/__pycache__/` | excluded directory (cache/venv/build/vault/git) |
| `src/openjarvis/automation/__pycache__/` | excluded directory (cache/venv/build/vault/git) |
| `src/openjarvis/channels/__pycache__/` | excluded directory (cache/venv/build/vault/git) |
| `src/openjarvis/cli/__pycache__/` | excluded directory (cache/venv/build/vault/git) |
| `src/openjarvis/connectors/__pycache__/` | excluded directory (cache/venv/build/vault/git) |
| `src/openjarvis/core/__pycache__/` | excluded directory (cache/venv/build/vault/git) |
| `src/openjarvis/engine/__pycache__/` | excluded directory (cache/venv/build/vault/git) |
| `src/openjarvis/intelligence/__pycache__/` | excluded directory (cache/venv/build/vault/git) |
| `src/openjarvis/mcp/__pycache__/` | excluded directory (cache/venv/build/vault/git) |
| `src/openjarvis/memory/__pycache__/` | excluded directory (cache/venv/build/vault/git) |
| `src/openjarvis/mining/__pycache__/` | excluded directory (cache/venv/build/vault/git) |
| `src/openjarvis/proactive/__pycache__/` | excluded directory (cache/venv/build/vault/git) |
| `src/openjarvis/prompt/__pycache__/` | excluded directory (cache/venv/build/vault/git) |
| `src/openjarvis/security/__pycache__/` | excluded directory (cache/venv/build/vault/git) |
| `src/openjarvis/server/__pycache__/` | excluded directory (cache/venv/build/vault/git) |
| `src/openjarvis/server/static/` | excluded directory (cache/venv/build/vault/git) |
| `src/openjarvis/skills/__pycache__/` | excluded directory (cache/venv/build/vault/git) |
| `src/openjarvis/skills/sources/__pycache__/` | excluded directory (cache/venv/build/vault/git) |
| `src/openjarvis/speech/__pycache__/` | excluded directory (cache/venv/build/vault/git) |
| `src/openjarvis/telemetry/__pycache__/` | excluded directory (cache/venv/build/vault/git) |
| `src/openjarvis/tools/__pycache__/` | excluded directory (cache/venv/build/vault/git) |
| `src/openjarvis/tools/storage/__pycache__/` | excluded directory (cache/venv/build/vault/git) |
| `src/openjarvis/traces/__pycache__/` | excluded directory (cache/venv/build/vault/git) |
| `src/openjarvis/vision/__pycache__/` | excluded directory (cache/venv/build/vault/git) |
| `tests/__pycache__/` | excluded directory (cache/venv/build/vault/git) |
| `tests/automation/__pycache__/` | excluded directory (cache/venv/build/vault/git) |
| `tests/channels/__pycache__/` | excluded directory (cache/venv/build/vault/git) |
| `tests/connectors/__pycache__/` | excluded directory (cache/venv/build/vault/git) |
| `tests/core/__pycache__/` | excluded directory (cache/venv/build/vault/git) |
| `tests/e2e/__pycache__/` | excluded directory (cache/venv/build/vault/git) |
| `tests/engine/__pycache__/` | excluded directory (cache/venv/build/vault/git) |
| `tests/memory/__pycache__/` | excluded directory (cache/venv/build/vault/git) |
| `tests/proactive/__pycache__/` | excluded directory (cache/venv/build/vault/git) |
| `tests/security/__pycache__/` | excluded directory (cache/venv/build/vault/git) |
| `tests/server/__pycache__/` | excluded directory (cache/venv/build/vault/git) |
| `tests/skills/__pycache__/` | excluded directory (cache/venv/build/vault/git) |
| `tests/speech/__pycache__/` | excluded directory (cache/venv/build/vault/git) |
| `tests/vision/__pycache__/` | excluded directory (cache/venv/build/vault/git) |
| `.github/workflows/` | upstream GitHub publishing/deployment/Dependabot automation removed for archival review repo |
| `.github/dependabot.yml` | upstream GitHub publishing/deployment/Dependabot automation removed for archival review repo |
| `.github/clone-stats/` | upstream GitHub publishing/deployment/Dependabot automation removed for archival review repo |
