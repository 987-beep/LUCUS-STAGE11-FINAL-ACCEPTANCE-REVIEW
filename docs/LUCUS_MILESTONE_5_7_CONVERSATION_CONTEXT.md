# LUCUS — Milestone 5.7: Conversation History & Context Management

**Date:** 2026-12-25  
**Repository:** `A:\L\LUCUS\work\lucus`  
**Branch:** `stage3/local-only-security`  
**Baseline HEAD:** `4981b5108a8a2f6cc20c6aedbf74cccfc0a1eb87`  

---

## 1. Architecture & Database Schema (Schema v3)
Extended the single existing SQLite database ([lucus_memory.py](file:///A:/L/LUCUS/work/lucus/src/openjarvis/memory/lucus_memory.py)) to `SCHEMA_VERSION = 3` (automatic `.bak` snapshot before migration, `PRAGMA foreign_keys = ON`, no duplicate DB):
- `conversations` (`id`, `title`, `status`, `model_id`, `created_at`, `updated_at`)
- `conversation_messages` (`id`, `conversation_id` FK `ON DELETE CASCADE`, `role`, `content`, `model_id`, `workflow_id`, `incomplete`, `created_at`) + index `idx_conv_msgs_conv_id`
- `conversation_summaries` (`id`, `conversation_id` FK `ON DELETE CASCADE`, `summary_text`, `from_message_id`, `to_message_id`, `derived_untrusted`, `created_at`)
- **Safety Invariant:** Deleting a conversation cascades only to its messages & summaries — **permanent `memories` are never deleted.**

## 2. Context Management & Security Guarantees
- Added [lucus_conversations.py](file:///A:/L/LUCUS/work/lucus/src/openjarvis/core/lucus_conversations.py) (`LucusConversationStore`, `ContextManager`, `estimate_tokens`).
- Default budget matches `Qwen3-1.7B-Q4_K_M.gguf`: `ctx_size=1024`, `response_reserve_tokens=256`, `prompt_budget_tokens=768`.
- Priority order: (1) system/security prompt → (2) subordinate identity → (3) latest user message (never discarded) → (4) untrusted `<memory_context>` → (5) untrusted derived summary → (6) newest-first recent history fitting remaining budget.

## 3. API & Frontend Helpers
- Added endpoints in [lucus_router.py](file:///A:/L/LUCUS/work/lucus/src/openjarvis/server/lucus_router.py): `POST/GET /conversations`, `GET /conversations/search`, `GET/PUT/DELETE /conversations/{id}`, `GET/POST /conversations/{id}/summaries`, `DELETE /conversations/summaries/{summary_id}`, `GET /context/status`.
- Updated `POST /v1/lucus/orchestrator/chat` to accept optional `conversation_id` and persist user/assistant messages (marking failed/cancelled/awaiting-approval responses with `incomplete=True`).
- Added typed frontend helpers in [lucus-api.ts](file:///A:/L/LUCUS/work/lucus/frontend/src/lib/lucus-api.ts).

## 4. Milestone 5.7A Integration Completion
- **ContextManager Wired Into Real Orchestrator Path:** `LucusOrchestrator.build_context_bundle(user_message, conversation_id=...)` in [lucus_orchestrator.py](file:///A:/L/LUCUS/work/lucus/src/openjarvis/core/lucus_orchestrator.py) now loads recent messages and the latest derived summary from `LucusConversationStore` and assembles the model-bound `assembledContext` through `ContextManager` (enforcing `ctx_size=1024`, `promptBudgetTokens=768`, security prompt first, identity second, untrusted memory/summary, isolated history, and latest user message last).
- **React Conversation UI Integrated:** Added `LucusConversationPanel` inside [LucusPanel.tsx](file:///A:/L/LUCUS/work/lucus/frontend/src/components/LucusPanel.tsx) supporting New, list, switch, load messages, rename, archive/restore, delete with confirmation, search, archived toggle, active indication, and empty/loading/error states.
- **Additional API Helpers:** Added `fetchLucusConversationDetail()` and `updateLucusConversation()` in [lucus-api.ts](file:///A:/L/LUCUS/work/lucus/frontend/src/lib/lucus-api.ts).
- **Tests:** Updated [test_lucus_conversations.py](file:///A:/L/LUCUS/work/lucus/tests/core/test_lucus_conversations.py) and [LucusPanel.test.tsx](file:///A:/L/LUCUS/work/lucus/frontend/src/components/LucusPanel.test.tsx).
- **Known Limitations:** Rust `cargo test` remains `NOT_TESTED` (MSVC `link.exe` unavailable on host).
- **Recommendation:** **ACCEPT** for Milestone 5.7 / 5.7A.
