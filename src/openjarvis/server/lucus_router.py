"""Stage 4.5: FastAPI runtime router for LUCUS lifecycle, RAM, and personal memory."""

from __future__ import annotations

import asyncio
import os
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional

import psutil
from fastapi import APIRouter, File, Header, HTTPException, Request, UploadFile
from pydantic import BaseModel

from openjarvis.core.paths import get_data_dir
from openjarvis.engine.lifecycle import (
    InsufficientMemoryError,
    ModelLifecycleError,
    ModelLifecycleManager,
)
from openjarvis.memory.lucus_memory import (
    LucusMemoryStore,
    MemorySecurityError,
)
from openjarvis.security.local_only import LocalOnlyViolationError
from openjarvis.speech.cpu_scheduler import CPUWorkScheduler

lucus_router = APIRouter(prefix="/v1/lucus", tags=["lucus"])

_lifecycle_manager = ModelLifecycleManager()
_cpu_scheduler = CPUWorkScheduler()
_memory_store: Optional[LucusMemoryStore] = None


def get_memory_store() -> LucusMemoryStore:
    global _memory_store
    if _memory_store is None:
        _memory_store = LucusMemoryStore(Path(get_data_dir()) / "lucus_memory.db")
    return _memory_store


class ActivateModelRequest(BaseModel):
    model: str
    model_footprint_bytes: int = 2 * 1024**3
    num_ctx: int = 2048


class MemoryCreateRequest(BaseModel):
    content: str
    provenance: str = "user_explicit"


class MemoryEditRequest(BaseModel):
    content: str


@lucus_router.get("/status")
async def get_lucus_status() -> Dict[str, Any]:
    avail_mb = psutil.virtual_memory().available // (1024 * 1024)
    return {
        "activeModel": _lifecycle_manager.active_model,
        "lifecycleState": _lifecycle_manager.state.value,
        "availableRamMb": avail_mb,
        "queuedRequests": _cpu_scheduler.queued_requests,
        "voiceStatus": _cpu_scheduler.voice_status,
        "errorMessage": None,
    }


_llama_manager = None


def _get_llama_manager():
    global _llama_manager
    if _llama_manager is None:
        from openjarvis.engine.llama_runtime import LlamaServerManager

        _llama_manager = LlamaServerManager()
    return _llama_manager


@lucus_router.get("/runtime/status")
async def get_runtime_status() -> Dict[str, Any]:
    """Return truthful local GGUF runtime status (no fake readiness)."""
    st = _get_llama_manager().status()
    st["lifecycleState"] = _lifecycle_manager.state.value
    st["lifecycleActiveModel"] = _lifecycle_manager.active_model
    st["availableRamMb"] = psutil.virtual_memory().available // (1024 * 1024)
    return st


_identity_store = None


def get_identity_store():
    global _identity_store
    if _identity_store is None:
        from openjarvis.core.lucus_identity import LucusIdentityStore

        _identity_store = LucusIdentityStore()
    return _identity_store


_orchestrator = None


def get_orchestrator():
    global _orchestrator
    if _orchestrator is None:
        from openjarvis.core.lucus_orchestrator import LucusOrchestrator

        _orchestrator = LucusOrchestrator(
            identity_store=get_identity_store(),
            memory_store=get_memory_store(),
            primary_store=get_primary_model_store(),
            pc_control=_get_pc_control(),
            skill_manager=_get_skill_manager(),
            conversation_store=get_conversation_store(),
            specialist_registry=get_specialist_registry(),
        )
    return _orchestrator


_conversation_store = None


def get_conversation_store():
    global _conversation_store
    if _conversation_store is None:
        from openjarvis.core.lucus_conversations import LucusConversationStore

        _conversation_store = LucusConversationStore(get_memory_store())
    return _conversation_store


class ConversationCreateRequest(BaseModel):
    title: str = "New conversation"


class ConversationUpdateRequest(BaseModel):
    title: Optional[str] = None
    status: Optional[str] = None


class ConversationSummaryRequest(BaseModel):
    summary_text: str
    from_message_id: int
    to_message_id: int


@lucus_router.post("/conversations")
async def create_conversation(req: ConversationCreateRequest) -> Dict[str, Any]:
    model_id = get_primary_model_store().load().model_id
    return get_conversation_store().create_conversation(req.title, model_id=model_id)


@lucus_router.get("/conversations")
async def list_conversations(
    include_archived: bool = False,
    limit: int = 50,
    offset: int = 0,
) -> List[Dict[str, Any]]:
    return get_conversation_store().list_conversations(
        include_archived=include_archived, limit=limit, offset=offset
    )


@lucus_router.get("/conversations/search")
async def search_conversations(q: str, limit: int = 20) -> List[Dict[str, Any]]:
    return get_conversation_store().search_conversations(q, limit=limit)


@lucus_router.delete("/conversations/summaries/{summary_id}")
async def delete_conversation_summary(summary_id: int) -> Dict[str, Any]:
    if not get_conversation_store().delete_summary(summary_id):
        raise HTTPException(status_code=404, detail="Summary not found")
    return {"deleted": True}


@lucus_router.get("/conversations/{conversation_id}")
async def get_conversation(
    conversation_id: str,
    limit: int = 50,
    offset: int = 0,
) -> Dict[str, Any]:
    conv = get_conversation_store().get_conversation(conversation_id)
    if conv is None:
        raise HTTPException(status_code=404, detail="Conversation not found")
    conv["messages"] = get_conversation_store().get_messages(
        conversation_id, limit=limit, offset=offset
    )
    return conv


@lucus_router.put("/conversations/{conversation_id}")
async def update_conversation(
    conversation_id: str,
    req: ConversationUpdateRequest,
) -> Dict[str, Any]:
    try:
        ok = get_conversation_store().update_conversation(
            conversation_id, title=req.title, status=req.status
        )
        if not ok:
            raise HTTPException(status_code=404, detail="Conversation not found or no changes")
        return {"updated": True}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc



@lucus_router.post("/vision/cancel")
async def cancel_vision_analysis() -> Dict[str, Any]:
    return _get_vision_provider().cancel()


@lucus_router.post("/vision/analyze-upload")
async def analyze_vision_upload(
    file: UploadFile = File(...),
    prompt: Optional[str] = "What is visible on this image?",
) -> Dict[str, Any]:
    from openjarvis.vision.local_vlm import MAX_IMAGE_BYTES, VisionError

    if _get_pc_control().emergency_stop.is_triggered:
        raise HTTPException(status_code=403, detail="EmergencyStop is active.")
    data = await file.read(MAX_IMAGE_BYTES + 1)
    if len(data) > MAX_IMAGE_BYTES:
        raise HTTPException(status_code=413, detail="Image upload exceeds 15 MiB limit.")
    try:
        return _get_vision_provider().analyze_bytes(data, prompt or "What is visible on this image?")
    except VisionError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


# ---------------------------------------------------------------------------
# Milestone 6.2: Local OCR, UI Understanding & Error Intelligence API
# ---------------------------------------------------------------------------


@lucus_router.get("/vision/ocr/languages")
async def get_vision_ocr_languages() -> Dict[str, Any]:
    from openjarvis.vision.ocr_engine import list_ocr_languages

    return list_ocr_languages()


@lucus_router.post("/vision/ocr")
async def run_vision_ocr(
    file: UploadFile = File(...),
    language: str = "en-US",
) -> Dict[str, Any]:
    from openjarvis.vision.local_vlm import MAX_IMAGE_BYTES, VisionError
    from openjarvis.vision.ocr_engine import extract_text_from_image_bytes

    if _get_pc_control().emergency_stop.is_triggered:
        raise HTTPException(status_code=403, detail="EmergencyStop is active.")
    data = await file.read(MAX_IMAGE_BYTES + 1)
    if len(data) > MAX_IMAGE_BYTES:
        raise HTTPException(status_code=413, detail="Image upload exceeds 15 MiB limit.")
    try:
        return extract_text_from_image_bytes(data, language=language)
    except VisionError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@lucus_router.post("/vision/understand-ui")
async def run_vision_understand_ui(
    file: UploadFile = File(...),
    language: str = "en-US",
) -> Dict[str, Any]:
    from openjarvis.vision.local_vlm import MAX_IMAGE_BYTES, VisionError
    from openjarvis.vision.visual_intelligence import understand_ui_from_image

    if _get_pc_control().emergency_stop.is_triggered:
        raise HTTPException(status_code=403, detail="EmergencyStop is active.")
    data = await file.read(MAX_IMAGE_BYTES + 1)
    if len(data) > MAX_IMAGE_BYTES:
        raise HTTPException(status_code=413, detail="Image upload exceeds 15 MiB limit.")
    try:
        return understand_ui_from_image(data, language=language)
    except VisionError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@lucus_router.post("/vision/explain-error")
async def run_vision_explain_error(
    file: UploadFile = File(...),
    language: str = "en-US",
) -> Dict[str, Any]:
    from openjarvis.vision.local_vlm import MAX_IMAGE_BYTES, VisionError
    from openjarvis.vision.visual_intelligence import explain_error_from_image

    if _get_pc_control().emergency_stop.is_triggered:
        raise HTTPException(status_code=403, detail="EmergencyStop is active.")
    data = await file.read(MAX_IMAGE_BYTES + 1)
    if len(data) > MAX_IMAGE_BYTES:
        raise HTTPException(status_code=413, detail="Image upload exceeds 15 MiB limit.")
    try:
        return explain_error_from_image(data, language=language)
    except VisionError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc




@lucus_router.delete("/conversations/{conversation_id}")
async def delete_conversation(conversation_id: str) -> Dict[str, Any]:
    if not get_conversation_store().delete_conversation(conversation_id):
        raise HTTPException(status_code=404, detail="Conversation not found")
    return {"deleted": True}


@lucus_router.get("/conversations/{conversation_id}/summaries")
async def list_conversation_summaries(conversation_id: str) -> List[Dict[str, Any]]:
    return get_conversation_store().list_summaries(conversation_id)


@lucus_router.post("/conversations/{conversation_id}/summaries")
async def create_conversation_summary(
    conversation_id: str,
    req: ConversationSummaryRequest,
) -> Dict[str, Any]:
    if get_conversation_store().get_conversation(conversation_id) is None:
        raise HTTPException(status_code=404, detail="Conversation not found")
    sid = get_conversation_store().save_summary(
        conversation_id,
        req.summary_text,
        from_message_id=req.from_message_id,
        to_message_id=req.to_message_id,
    )
    return {"id": sid, "derivedUntrusted": True}


@lucus_router.get("/context/status")
async def get_context_status() -> Dict[str, Any]:
    from openjarvis.core.lucus_conversations import ContextManager

    cfg = get_primary_model_store().load()
    return ContextManager(ctx_size=cfg.ctx_size).status()


class OrchestratorChatRequest(BaseModel):
    message: str
    explicitly_approved: bool = False
    conversation_id: Optional[str] = None


_specialist_registry = None


def get_specialist_registry():
    global _specialist_registry
    if _specialist_registry is None:
        from openjarvis.core.lucus_specialists import SpecialistRegistry

        _specialist_registry = SpecialistRegistry(
            memory_store=get_memory_store(),
            pc_control=_get_pc_control(),
            skill_manager=_get_skill_manager(),
        )
    return _specialist_registry


class SpecialistDelegateRequest(BaseModel):
    query: str
    context: Dict[str, Any] = {}
    conversation_id: Optional[str] = None
    explicitly_approved: bool = False


@lucus_router.get("/specialists")
async def list_specialists() -> List[Dict[str, Any]]:
    return [s.to_public_dict() for s in get_specialist_registry().list_all()]


@lucus_router.get("/specialists/delegations")
async def list_specialist_delegations() -> List[Dict[str, Any]]:
    return get_specialist_registry().audit_log()


@lucus_router.get("/specialists/{specialist_id}")
async def get_specialist_detail(specialist_id: str) -> Dict[str, Any]:
    try:
        return get_specialist_registry().get(specialist_id).to_public_dict()
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@lucus_router.post("/specialists/{specialist_id}/toggle")
async def toggle_specialist(specialist_id: str, enabled: bool) -> Dict[str, Any]:
    try:
        return get_specialist_registry().set_enabled(specialist_id, enabled).to_public_dict()
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@lucus_router.post("/specialists/{specialist_id}/delegate")
async def delegate_to_specialist(
    specialist_id: str,
    req: SpecialistDelegateRequest,
) -> Dict[str, Any]:
    from openjarvis.core.lucus_specialists import SpecialistRequest

    res = get_specialist_registry().delegate(
        specialist_id,
        SpecialistRequest(
            query=req.query,
            context=req.context,
            conversation_id=req.conversation_id,
        ),
        explicitly_approved=req.explicitly_approved,
    )
    return res.to_dict()


@lucus_router.get("/tools")
async def list_unified_tools() -> List[Dict[str, Any]]:
    return [t.to_public_dict() for t in get_orchestrator().registry.list_tools()]


@lucus_router.get("/orchestrator/status")
async def get_orchestrator_status() -> Dict[str, Any]:
    return get_orchestrator().status()


@lucus_router.post("/orchestrator/chat")
async def orchestrator_chat(req: OrchestratorChatRequest) -> Dict[str, Any]:
    conv_store = get_conversation_store()
    conv_id = req.conversation_id
    model_id = get_primary_model_store().load().model_id
    if conv_id is not None:
        if conv_store.get_conversation(conv_id) is None:
            raise HTTPException(status_code=404, detail="Conversation not found")
        conv_store.add_message(conv_id, "user", req.message, model_id=model_id)

    wf = get_orchestrator().handle_request(
        req.message,
        explicitly_approved=req.explicitly_approved,
        conversation_id=conv_id,
    )
    if wf.state == "failed":
        _emit_proactive_event(
            event_type="workflow_failed",
            source="orchestrator",
            payload={"workflow_id": wf.workflow_id, "detail": wf.response[:200]},
            priority="HIGH",
            dedup_key=f"wf_fail_{wf.workflow_id}",
        )
    elif wf.state == "completed":
        _emit_proactive_event(
            event_type="workflow_completed",
            source="orchestrator",
            payload={"workflow_id": wf.workflow_id},
            dedup_key=f"wf_ok_{wf.workflow_id}",
        )
    if conv_id is not None:
        conv_store.add_message(
            conv_id,
            "assistant",
            wf.response,
            model_id=model_id,
            workflow_id=wf.workflow_id,
            incomplete=wf.state in ("failed", "cancelled", "awaiting_approval"),
        )
    out = wf.to_dict()
    out["conversationId"] = conv_id
    return out


@lucus_router.get("/workflows")
async def list_workflows() -> List[Dict[str, Any]]:
    return [w.to_dict() for w in get_orchestrator().list_workflows()]


@lucus_router.get("/workflows/{workflow_id}")
async def get_workflow(workflow_id: str) -> Dict[str, Any]:
    try:
        return get_orchestrator().get_workflow(workflow_id).to_dict()
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@lucus_router.post("/workflows/{workflow_id}/cancel")
async def cancel_workflow(workflow_id: str) -> Dict[str, Any]:
    try:
        return get_orchestrator().cancel_workflow(workflow_id).to_dict()
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@lucus_router.get("/identity")
async def get_identity() -> Dict[str, Any]:
    """Return the effective saved assistant identity & personality configuration."""
    return get_identity_store().load().to_api_dict()


@lucus_router.put("/identity")
async def update_identity(payload: Dict[str, Any]) -> Dict[str, Any]:
    """Validate and atomically persist assistant identity & personality settings."""
    from pydantic import ValidationError

    from openjarvis.core.lucus_identity import LucusIdentityConfig

    # Accept camelCase API keys as well as snake_case
    key_map = {
        "schemaVersion": "schema_version",
        "assistantName": "assistant_name",
        "displayName": "display_name",
        "humorLevel": "humor_level",
        "responseLength": "response_length",
        "explanationDepth": "explanation_depth",
        "useExamples": "use_examples",
        "defaultLanguage": "default_language",
        "autoMatchLanguage": "auto_match_language",
        "emojiLevel": "emoji_level",
        "greetingStyle": "greeting_style",
        "proactiveSuggestions": "proactive_suggestions",
        "explainTechnicalTerms": "explain_technical_terms",
    }
    normalized = {key_map.get(k, k): v for k, v in payload.items()}
    try:
        cfg = LucusIdentityConfig.model_validate(normalized)
        saved = get_identity_store().save(cfg)
        return saved.to_api_dict()
    except (ValidationError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@lucus_router.post("/identity/reset")
async def reset_identity() -> Dict[str, Any]:
    """Restore assistant identity & personality settings to defaults."""
    return get_identity_store().reset().to_api_dict()


_primary_store = None


def get_primary_model_store():
    global _primary_store
    if _primary_store is None:
        from openjarvis.engine.primary_model import PrimaryModelStore

        _primary_store = PrimaryModelStore()
    return _primary_store


class SwitchPrimaryModelRequest(BaseModel):
    model_id: str
    ctx_size: int = 1024
    enable_thinking: bool = False


@lucus_router.get("/models/primary")
async def get_primary_model() -> Dict[str, Any]:
    """Return the persisted primary AI model configuration and live lifecycle status."""
    cfg = get_primary_model_store().load()
    data = cfg.to_dict()
    data["active"] = _lifecycle_manager.active_model == cfg.model_id
    data["lifecycleState"] = _lifecycle_manager.state.value
    data["availableRamMb"] = psutil.virtual_memory().available // (1024 * 1024)
    return data


@lucus_router.post("/models/primary/switch")
async def switch_primary_model(req: SwitchPrimaryModelRequest) -> Dict[str, Any]:
    """Deliberately validate, activate, and persist a new primary GGUF model."""
    from openjarvis.engine.primary_model import PrimaryModelError

    model_id = req.model_id.strip()
    if not model_id or any(sep in model_id for sep in ("/", "\\", "..")):
        raise HTTPException(status_code=400, detail="Invalid model filename.")
    models_dir = Path(os.environ.get("LUCUS_MODELS_DIR", r"A:\L\Models"))
    target_path = models_dir / model_id
    try:
        new_cfg = await get_primary_model_store().switch_primary(
            _lifecycle_manager,
            target_path,
            ctx_size=req.ctx_size,
            enable_thinking=req.enable_thinking,
        )
        data = new_cfg.to_dict()
        data["active"] = _lifecycle_manager.active_model == new_cfg.model_id
        data["lifecycleState"] = _lifecycle_manager.state.value
        return data
    except InsufficientMemoryError as exc:
        raise HTTPException(status_code=507, detail=str(exc)) from exc
    except PrimaryModelError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except ModelLifecycleError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@lucus_router.get("/models/inventory")
async def get_model_inventory() -> Dict[str, Any]:
    """Read-only inventory of locally discovered GGUF models in the configured directory."""
    from openjarvis.engine.model_inventory import detect_local_runtimes, scan_model_directory

    models_dir = Path(os.environ.get("LUCUS_MODELS_DIR", r"A:\L\Models"))
    runtimes = detect_local_runtimes()
    primary_cfg = get_primary_model_store().load()
    if not models_dir.exists() or not models_dir.is_dir():
        return {
            "directory": str(models_dir),
            "exists": False,
            "runtimes": runtimes,
            "recommendedPrimary": primary_cfg.model_id,
            "recommendationStatus": "selected",
            "models": [],
        }
    entries = scan_model_directory(models_dir, runtimes=runtimes)
    return {
        "directory": str(models_dir),
        "exists": True,
        "runtimes": runtimes,
        "recommendedPrimary": primary_cfg.model_id,
        "recommendationStatus": "selected",
        "models": [
            {
                "filename": e.filename,
                "sizeBytes": e.size_bytes,
                "sizeGib": round(e.size_gib, 3),
                "family": e.family,
                "parameterCount": e.parameter_count,
                "quantization": e.quantization,
                "architecture": e.architecture,
                "contextLength": e.context_length,
                "category": e.category,
                "metadataStatus": e.metadata_status,
                "runtimeCompatibility": e.runtime_compatibility,
                "benchmarked": e.benchmarked,
            }
            for e in entries
        ],
    }


@lucus_router.post("/model/unload")
async def unload_model() -> Dict[str, Any]:
    """Explicitly unload the active Ollama model and free RAM."""
    try:
        await _lifecycle_manager.unload_active_model()
        return {
            "activeModel": _lifecycle_manager.active_model,
            "lifecycleState": _lifecycle_manager.state.value,
        }
    except ModelLifecycleError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@lucus_router.post("/model/activate")
async def activate_model(req: ActivateModelRequest) -> Dict[str, Any]:
    try:
        model = await _lifecycle_manager.ensure_model_active(
            req.model,
            model_footprint_bytes=req.model_footprint_bytes,
            num_ctx=req.num_ctx,
        )
        return {"activeModel": model, "lifecycleState": _lifecycle_manager.state.value}
    except InsufficientMemoryError as exc:
        raise HTTPException(status_code=507, detail=str(exc)) from exc
    except LocalOnlyViolationError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ModelLifecycleError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@lucus_router.get("/memory")
async def list_memories(
    category: Optional[str] = None,
    project_id: Optional[int] = None,
    q: Optional[str] = None,
    include_archived: bool = False,
) -> List[Dict[str, Any]]:
    store = get_memory_store()
    if q:
        records = store.search_relevant(
            q,
            limit=20,
            project_id=project_id,
            category=category,
            include_archived=include_archived,
        )
    else:
        records = store.inspect_all(
            category=category,
            project_id=project_id,
            include_archived=include_archived,
        )
    return [
        {
            "id": r.id,
            "content": r.content,
            "provenance": r.provenance,
            "category": r.category,
            "title": r.title,
            "project_id": r.project_id,
            "related_ids": r.related_ids,
            "confidence": r.confidence,
            "importance": r.importance,
            "review_at": r.review_at,
            "status": r.status,
            "created_at": r.created_at,
            "updated_at": r.updated_at,
        }
        for r in records
    ]


@lucus_router.post("/memory")
async def create_memory(req: MemoryCreateRequest) -> Dict[str, Any]:
    try:
        mid = get_memory_store().add(req.content, provenance=req.provenance)
        return {"id": mid}
    except (MemorySecurityError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@lucus_router.put("/memory/{memory_id}")
async def update_memory(memory_id: int, req: MemoryEditRequest) -> Dict[str, Any]:
    try:
        ok = get_memory_store().edit(memory_id, req.content)
        if not ok:
            raise HTTPException(status_code=404, detail="Memory not found")
        return {"updated": True}
    except MemorySecurityError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@lucus_router.post("/memory/backup/verify")
async def verify_memory_backup() -> Dict[str, Any]:
    return get_memory_store().verify_backup()


@lucus_router.post("/memory/backup/restore")
async def restore_memory_backup(confirm: bool = False) -> Dict[str, Any]:
    if not confirm:
        raise HTTPException(
            status_code=400,
            detail="Explicit confirm=true is required to restore from backup.",
        )
    try:
        ok = get_memory_store().restore_from_backup()
        return {"restored": ok}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc



@lucus_router.post("/vision/cancel")
async def cancel_vision_analysis() -> Dict[str, Any]:
    return _get_vision_provider().cancel()


@lucus_router.post("/vision/analyze-upload")
async def analyze_vision_upload(
    file: UploadFile = File(...),
    prompt: Optional[str] = "What is visible on this image?",
) -> Dict[str, Any]:
    from openjarvis.vision.local_vlm import MAX_IMAGE_BYTES, VisionError

    if _get_pc_control().emergency_stop.is_triggered:
        raise HTTPException(status_code=403, detail="EmergencyStop is active.")
    data = await file.read(MAX_IMAGE_BYTES + 1)
    if len(data) > MAX_IMAGE_BYTES:
        raise HTTPException(status_code=413, detail="Image upload exceeds 15 MiB limit.")
    try:
        return _get_vision_provider().analyze_bytes(data, prompt or "What is visible on this image?")
    except VisionError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


# ---------------------------------------------------------------------------
# Milestone 6.2: Local OCR, UI Understanding & Error Intelligence API
# ---------------------------------------------------------------------------


@lucus_router.get("/vision/ocr/languages")
async def get_vision_ocr_languages() -> Dict[str, Any]:
    from openjarvis.vision.ocr_engine import list_ocr_languages

    return list_ocr_languages()


@lucus_router.post("/vision/ocr")
async def run_vision_ocr(
    file: UploadFile = File(...),
    language: str = "en-US",
) -> Dict[str, Any]:
    from openjarvis.vision.local_vlm import MAX_IMAGE_BYTES, VisionError
    from openjarvis.vision.ocr_engine import extract_text_from_image_bytes

    if _get_pc_control().emergency_stop.is_triggered:
        raise HTTPException(status_code=403, detail="EmergencyStop is active.")
    data = await file.read(MAX_IMAGE_BYTES + 1)
    if len(data) > MAX_IMAGE_BYTES:
        raise HTTPException(status_code=413, detail="Image upload exceeds 15 MiB limit.")
    try:
        return extract_text_from_image_bytes(data, language=language)
    except VisionError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@lucus_router.post("/vision/understand-ui")
async def run_vision_understand_ui(
    file: UploadFile = File(...),
    language: str = "en-US",
) -> Dict[str, Any]:
    from openjarvis.vision.local_vlm import MAX_IMAGE_BYTES, VisionError
    from openjarvis.vision.visual_intelligence import understand_ui_from_image

    if _get_pc_control().emergency_stop.is_triggered:
        raise HTTPException(status_code=403, detail="EmergencyStop is active.")
    data = await file.read(MAX_IMAGE_BYTES + 1)
    if len(data) > MAX_IMAGE_BYTES:
        raise HTTPException(status_code=413, detail="Image upload exceeds 15 MiB limit.")
    try:
        return understand_ui_from_image(data, language=language)
    except VisionError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@lucus_router.post("/vision/explain-error")
async def run_vision_explain_error(
    file: UploadFile = File(...),
    language: str = "en-US",
) -> Dict[str, Any]:
    from openjarvis.vision.local_vlm import MAX_IMAGE_BYTES, VisionError
    from openjarvis.vision.visual_intelligence import explain_error_from_image

    if _get_pc_control().emergency_stop.is_triggered:
        raise HTTPException(status_code=403, detail="EmergencyStop is active.")
    data = await file.read(MAX_IMAGE_BYTES + 1)
    if len(data) > MAX_IMAGE_BYTES:
        raise HTTPException(status_code=413, detail="Image upload exceeds 15 MiB limit.")
    try:
        return explain_error_from_image(data, language=language)
    except VisionError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc




@lucus_router.post("/memory/{memory_id}/archive")
async def archive_memory(memory_id: int) -> Dict[str, Any]:
    if not get_memory_store().archive(memory_id):
        raise HTTPException(status_code=404, detail="Memory not found")
    return {"archived": True}


@lucus_router.post("/memory/{memory_id}/restore")
async def restore_memory(memory_id: int) -> Dict[str, Any]:
    if not get_memory_store().restore(memory_id):
        raise HTTPException(status_code=404, detail="Memory not found")
    return {"restored": True}


@lucus_router.delete("/memory/{memory_id}")
async def remove_memory(memory_id: int) -> Dict[str, Any]:
    ok = get_memory_store().delete(memory_id)
    if not ok:
        raise HTTPException(status_code=404, detail="Memory not found")
    return {"deleted": True}


@lucus_router.get("/memory/export")
async def export_memories() -> List[Dict[str, Any]]:
    return get_memory_store().export_all()


@lucus_router.get("/memory/integrity")
async def memory_integrity() -> Dict[str, Any]:
    return {"integrity": get_memory_store().integrity_check()}


@lucus_router.get("/memory/export/bundle")
async def export_memory_bundle() -> Dict[str, Any]:
    return get_memory_store().export_bundle()


@lucus_router.post("/memory/import")
async def import_memory_bundle(payload: Dict[str, Any]) -> Dict[str, int]:
    try:
        return get_memory_store().import_bundle(payload)
    except (MemorySecurityError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@lucus_router.get("/memory/detail/{memory_id}")
async def get_memory_detail(memory_id: int) -> Dict[str, Any]:
    r = get_memory_store().get(memory_id)
    if r is None:
        raise HTTPException(status_code=404, detail="Memory not found")
    return {
        "id": r.id,
        "content": r.content,
        "provenance": r.provenance,
        "category": r.category,
        "title": r.title,
        "project_id": r.project_id,
        "related_ids": r.related_ids,
        "confidence": r.confidence,
        "importance": r.importance,
        "review_at": r.review_at,
        "status": r.status,
        "created_at": r.created_at,
        "updated_at": r.updated_at,
    }


class ProjectUpdateRequest(BaseModel):
    name: Optional[str] = None
    description: Optional[str] = None
    objectives: Optional[str] = None
    status: Optional[str] = None


class TaskUpdateRequest(BaseModel):
    title: Optional[str] = None
    description: Optional[str] = None
    priority: Optional[str] = None
    status: Optional[str] = None
    depends_on: Optional[List[int]] = None
    notes: Optional[str] = None
    verified_completed: Optional[bool] = None


class MilestoneUpdateRequest(BaseModel):
    name: Optional[str] = None
    status: Optional[str] = None
    evidence: Optional[str] = None


@lucus_router.put("/projects/{project_id}")
async def update_project(project_id: int, req: ProjectUpdateRequest) -> Dict[str, Any]:
    try:
        ok = get_memory_store().update_project(
            project_id,
            name=req.name,
            description=req.description,
            objectives=req.objectives,
            status=req.status,
        )
        if not ok:
            raise HTTPException(status_code=404, detail="Project not found or no changes")
        return {"updated": True}
    except (MemorySecurityError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@lucus_router.delete("/projects/{project_id}")
async def delete_project(project_id: int) -> Dict[str, Any]:
    if not get_memory_store().delete_project(project_id):
        raise HTTPException(status_code=404, detail="Project not found")
    return {"deleted": True}


@lucus_router.put("/tasks/{task_id}")
async def update_task(task_id: int, req: TaskUpdateRequest) -> Dict[str, Any]:
    try:
        ok = get_memory_store().update_task(
            task_id,
            title=req.title,
            description=req.description,
            priority=req.priority,
            status=req.status,
            depends_on=req.depends_on,
            notes=req.notes,
            verified_completed=req.verified_completed,
        )
        if not ok:
            raise HTTPException(status_code=404, detail="Task not found or no changes")
        return {"updated": True}
    except (MemorySecurityError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@lucus_router.put("/milestones/{milestone_id}")
async def update_milestone(milestone_id: int, req: MilestoneUpdateRequest) -> Dict[str, Any]:
    try:
        ok = get_memory_store().update_milestone(
            milestone_id,
            name=req.name,
            status=req.status,
            evidence=req.evidence,
        )
        if not ok:
            raise HTTPException(status_code=404, detail="Milestone not found or no changes")
        return {"updated": True}
    except (MemorySecurityError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


class ProjectCreateRequest(BaseModel):
    name: str
    description: str = ""
    objectives: str = ""


class TaskCreateRequest(BaseModel):
    title: str
    project_id: Optional[int] = None
    description: str = ""
    priority: str = "medium"
    status: str = "pending"
    depends_on: List[int] = []
    notes: str = ""


class TaskStatusRequest(BaseModel):
    status: str
    verified_completed: bool = False


class MilestoneCreateRequest(BaseModel):
    name: str
    project_id: Optional[int] = None
    status: str = "pending"
    evidence: str = ""


@lucus_router.get("/projects")
async def list_projects() -> List[Dict[str, Any]]:
    return get_memory_store().list_projects()


@lucus_router.post("/projects")
async def create_project(req: ProjectCreateRequest) -> Dict[str, Any]:
    try:
        pid = get_memory_store().create_project(
            req.name, description=req.description, objectives=req.objectives
        )
        _emit_proactive_event(
            event_type="project_updated",
            source="lucus_memory:projects",
            payload={"project_id": pid, "name": req.name},
            dedup_key=f"proj_upd_{pid}",
        )
        return {"id": pid}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@lucus_router.get("/tasks")
async def list_tasks(project_id: Optional[int] = None) -> List[Dict[str, Any]]:
    return get_memory_store().list_tasks(project_id=project_id)


@lucus_router.post("/tasks")
async def create_task(req: TaskCreateRequest) -> Dict[str, Any]:
    try:
        tid = get_memory_store().create_task(
            req.title,
            project_id=req.project_id,
            description=req.description,
            priority=req.priority,
            status=req.status,
            depends_on=req.depends_on,
            notes=req.notes,
        )
        _emit_proactive_event(
            event_type="task_created",
            source="lucus_memory:tasks",
            payload={"task_id": tid, "title": req.title, "priority": req.priority},
            priority="HIGH" if str(req.priority).lower() in {"high", "urgent"} else "NORMAL",
            dedup_key=f"task_created_{tid}",
        )
        return {"id": tid}
    except (MemorySecurityError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@lucus_router.post("/tasks/{task_id}/status")
async def set_task_status(task_id: int, req: TaskStatusRequest) -> Dict[str, Any]:
    try:
        ok = get_memory_store().update_task_status(
            task_id, req.status, verified_completed=req.verified_completed
        )
        if not ok:
            raise HTTPException(status_code=404, detail="Task not found")
        if req.status == "completed":
            _emit_proactive_event(
                event_type="task_completed",
                source="lucus_memory:tasks",
                payload={"task_id": task_id},
                dedup_key=f"task_done_{task_id}",
            )
        return {"updated": True}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc



@lucus_router.post("/vision/cancel")
async def cancel_vision_analysis() -> Dict[str, Any]:
    return _get_vision_provider().cancel()


@lucus_router.post("/vision/analyze-upload")
async def analyze_vision_upload(
    file: UploadFile = File(...),
    prompt: Optional[str] = "What is visible on this image?",
) -> Dict[str, Any]:
    from openjarvis.vision.local_vlm import MAX_IMAGE_BYTES, VisionError

    if _get_pc_control().emergency_stop.is_triggered:
        raise HTTPException(status_code=403, detail="EmergencyStop is active.")
    data = await file.read(MAX_IMAGE_BYTES + 1)
    if len(data) > MAX_IMAGE_BYTES:
        raise HTTPException(status_code=413, detail="Image upload exceeds 15 MiB limit.")
    try:
        return _get_vision_provider().analyze_bytes(data, prompt or "What is visible on this image?")
    except VisionError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


# ---------------------------------------------------------------------------
# Milestone 6.2: Local OCR, UI Understanding & Error Intelligence API
# ---------------------------------------------------------------------------


@lucus_router.get("/vision/ocr/languages")
async def get_vision_ocr_languages() -> Dict[str, Any]:
    from openjarvis.vision.ocr_engine import list_ocr_languages

    return list_ocr_languages()


@lucus_router.post("/vision/ocr")
async def run_vision_ocr(
    file: UploadFile = File(...),
    language: str = "en-US",
) -> Dict[str, Any]:
    from openjarvis.vision.local_vlm import MAX_IMAGE_BYTES, VisionError
    from openjarvis.vision.ocr_engine import extract_text_from_image_bytes

    if _get_pc_control().emergency_stop.is_triggered:
        raise HTTPException(status_code=403, detail="EmergencyStop is active.")
    data = await file.read(MAX_IMAGE_BYTES + 1)
    if len(data) > MAX_IMAGE_BYTES:
        raise HTTPException(status_code=413, detail="Image upload exceeds 15 MiB limit.")
    try:
        return extract_text_from_image_bytes(data, language=language)
    except VisionError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@lucus_router.post("/vision/understand-ui")
async def run_vision_understand_ui(
    file: UploadFile = File(...),
    language: str = "en-US",
) -> Dict[str, Any]:
    from openjarvis.vision.local_vlm import MAX_IMAGE_BYTES, VisionError
    from openjarvis.vision.visual_intelligence import understand_ui_from_image

    if _get_pc_control().emergency_stop.is_triggered:
        raise HTTPException(status_code=403, detail="EmergencyStop is active.")
    data = await file.read(MAX_IMAGE_BYTES + 1)
    if len(data) > MAX_IMAGE_BYTES:
        raise HTTPException(status_code=413, detail="Image upload exceeds 15 MiB limit.")
    try:
        return understand_ui_from_image(data, language=language)
    except VisionError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@lucus_router.post("/vision/explain-error")
async def run_vision_explain_error(
    file: UploadFile = File(...),
    language: str = "en-US",
) -> Dict[str, Any]:
    from openjarvis.vision.local_vlm import MAX_IMAGE_BYTES, VisionError
    from openjarvis.vision.visual_intelligence import explain_error_from_image

    if _get_pc_control().emergency_stop.is_triggered:
        raise HTTPException(status_code=403, detail="EmergencyStop is active.")
    data = await file.read(MAX_IMAGE_BYTES + 1)
    if len(data) > MAX_IMAGE_BYTES:
        raise HTTPException(status_code=413, detail="Image upload exceeds 15 MiB limit.")
    try:
        return explain_error_from_image(data, language=language)
    except VisionError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc




@lucus_router.get("/milestones")
async def list_milestones(project_id: Optional[int] = None) -> List[Dict[str, Any]]:
    return get_memory_store().list_milestones(project_id=project_id)


@lucus_router.post("/milestones")
async def create_milestone(req: MilestoneCreateRequest) -> Dict[str, Any]:
    try:
        mid = get_memory_store().create_milestone(
            req.name, project_id=req.project_id, status=req.status, evidence=req.evidence
        )
        return {"id": mid}
    except (MemorySecurityError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@lucus_router.get("/memory/candidates")
async def list_memory_candidates(status: str = "pending") -> List[Dict[str, Any]]:
    return get_memory_store().list_candidates(status=status)


@lucus_router.post("/memory/candidates/{candidate_id}/review")
async def review_memory_candidate(candidate_id: int, approve: bool) -> Dict[str, Any]:
    try:
        promoted = get_memory_store().review_candidate(candidate_id, approve=approve)
        return {"reviewed": True, "approved": approve, "memoryId": promoted}
    except (MemorySecurityError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


_MAX_AUDIO_BYTES = 10 * 1024 * 1024  # 10 MB strict cap
_AUDIO_MAGIC_PREFIXES = (
    b"RIFF",          # WAV
    b"OggS",          # OGG/Opus
    b"fLaC",          # FLAC
    b"ID3",           # MP3 ID3
    b"\xff\xfb",      # MP3 frame
    b"\x1a\x45\xdf\xa3",  # WebM / Matroska
)


def _is_valid_audio_header(header: bytes) -> bool:
    return any(header.startswith(p) for p in _AUDIO_MAGIC_PREFIXES)


@lucus_router.post("/ptt/transcribe")
async def ptt_transcribe(
    request: Request,
    file: Optional[UploadFile] = File(default=None),
) -> Dict[str, Any]:
    """Run priority PTT transcription through CPUWorkScheduler.

    Validates audio magic bytes & 10 MB size limit, uses FasterWhisperBackend
    with CPU INT8 (2 threads), cleans up temp files, and never auto-submits.
    """
    if file is None:
        # JSON fallback for mocked unit tests without microphone upload
        try:
            body = await request.json()
            override = body.get("transcript_override", "") if isinstance(body, dict) else ""
        except Exception:
            override = ""
        text = await _cpu_scheduler.run_ptt_priority(
            lambda: _async_return(str(override or ""))
        )
        return {"text": text, "autoSubmitted": False}

    chunks: list[bytes] = []
    total = 0
    while True:
        chunk = await file.read(64 * 1024)
        if not chunk:
            break
        total += len(chunk)
        if total > _MAX_AUDIO_BYTES:
            raise HTTPException(status_code=413, detail="Audio upload exceeds 10 MB limit")
        chunks.append(chunk)

    payload = b"".join(chunks)
    if not payload or not _is_valid_audio_header(payload[:8]):
        raise HTTPException(status_code=400, detail="Unsupported or empty audio format")

    tmp_path: Optional[str] = None
    try:
        with tempfile.NamedTemporaryFile(delete=False, suffix=".audio") as tmp:
            tmp.write(payload)
            tmp_path = tmp.name

        def _run_whisper_sync(path: str) -> str:
            # Cleanup happens inside the worker thread's finally block so the
            # file is never unlinked while CTranslate2 is still reading it.
            try:
                from openjarvis.speech.cpu_scheduler import faster_whisper_cpu_defaults
                from openjarvis.speech.faster_whisper import FasterWhisperBackend

                backend = FasterWhisperBackend(**faster_whisper_cpu_defaults())
                result = backend.transcribe(path)
                return getattr(result, "text", str(result))
            finally:
                if os.path.exists(path):
                    try:
                        os.unlink(path)
                    except OSError:
                        pass

        # Ownership of tmp_path transfers to _run_whisper_sync once submitted.
        owned_path = tmp_path
        tmp_path = None
        text = await _cpu_scheduler.run_ptt_thread(lambda: _run_whisper_sync(owned_path))
        return {"text": text, "autoSubmitted": False}
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(
            status_code=503,
            detail=f"Local transcription unavailable: {exc}",
        ) from exc
    finally:
        if tmp_path and os.path.exists(tmp_path):
            try:
                os.unlink(tmp_path)
            except OSError:
                pass


async def _async_return(val: str) -> str:
    return val


@lucus_router.get("/diagnostics")
async def get_diagnostics() -> Dict[str, Any]:
    """First-run & live hardware/security diagnostics (read-only, local-only)."""
    import platform
    import shutil

    from openjarvis.automation.pc_control import PCControlManager
    from openjarvis.security.local_only import LOCAL_ONLY_INFERENCE
    from openjarvis.skills.lucus_skills import SkillManager

    vm = psutil.virtual_memory()
    return {
        "pythonVersion": platform.python_version(),
        "os": f"{platform.system()} {platform.release()}",
        "cpuCoresPhysical": psutil.cpu_count(logical=False) or 0,
        "cpuCoresLogical": psutil.cpu_count(logical=True) or 0,
        "totalRamMb": vm.total // (1024 * 1024),
        "availableRamMb": vm.available // (1024 * 1024),
        "localOnlyInference": LOCAL_ONLY_INFERENCE,
        "activeModel": _lifecycle_manager.active_model,
        "lifecycleState": _lifecycle_manager.state.value,
        "espeakAvailable": shutil.which("espeak-ng") is not None,
        "emergencyStop": _get_pc_control().emergency_stop.is_triggered,
        "skillCount": len(_get_skill_manager().list_all()),
    }


_pc_control = None
_skill_manager = None


def _get_pc_control():
    global _pc_control
    if _pc_control is None:
        from openjarvis.automation.pc_control import PCControlManager

        _pc_control = PCControlManager()
    return _pc_control


def _get_skill_manager():
    global _skill_manager
    if _skill_manager is None:
        from openjarvis.skills.lucus_skills import SkillManager

        _skill_manager = SkillManager()
    return _skill_manager


@lucus_router.post("/pc/emergency-stop")
async def trigger_emergency_stop() -> Dict[str, Any]:
    _get_pc_control().emergency_stop.trigger()
    return {"emergencyStop": True}


@lucus_router.post("/pc/reset")
async def reset_emergency_stop() -> Dict[str, Any]:
    _get_pc_control().emergency_stop.reset()
    return {"emergencyStop": False}


@lucus_router.get("/pc/status")
async def get_pc_status() -> Dict[str, Any]:
    ctrl = _get_pc_control()
    return {
        "emergencyStop": ctrl.emergency_stop.is_triggered,
        "actionCount": len(ctrl.history()),
        "history": [
            {
                "actionType": r.action_type,
                "target": r.target,
                "tier": r.tier,
                "status": r.status,
                "reason": r.reason,
                "timestamp": r.timestamp,
            }
            for r in ctrl.history()[-20:]
        ],
    }


@lucus_router.get("/pc/providers")
async def get_pc_providers() -> Dict[str, Any]:
    """Report available background/foreground automation providers truthfully."""
    from openjarvis.automation.uia_provider import uia_backend_available

    uia_installed = uia_backend_available()
    return {
        "defaultMode": "background",
        "autoFallbackToForeground": False,
        "providers": [
            {
                "id": "win32_uia",
                "mode": "background",
                "installed": uia_installed,
                "initialized": False,
                "available": uia_installed,
                "operational": False,
                "liveTested": False,
                "affectsCursor": False,
                "affectsFocus": False,
            },
            {
                "id": "win32_post_message",
                "mode": "background",
                "installed": True,
                "initialized": True,
                "available": True,
                "operational": True,
                "liveTested": True,
                "affectsCursor": False,
                "affectsFocus": False,
            },
            {
                "id": "foreground_input",
                "mode": "foreground",
                "installed": True,
                "initialized": True,
                "available": True,
                "operational": True,
                "liveTested": False,
                "requiresExplicitApproval": True,
                "affectsCursor": True,
                "affectsFocus": True,
            },
        ],
    }


@lucus_router.get("/pc/compatibility")
async def get_pc_compatibility() -> List[Dict[str, Any]]:
    """Return evidence-based background application compatibility entries."""
    from openjarvis.automation.compatibility import CompatibilityRegistry

    return [
        {
            "appName": e.app_name,
            "windowClass": e.window_class,
            "providerId": e.provider_id,
            "supportedOperations": e.supported_operations,
            "backgroundSafe": e.background_safe,
            "affectsFocus": e.affects_focus,
            "status": e.status.value,
            "evidence": e.evidence,
        }
        for e in CompatibilityRegistry().list_all()
    ]


@lucus_router.get("/pc/adapters")
async def get_pc_adapters() -> List[Dict[str, Any]]:
    """Return registered background application adapters and their capabilities."""
    from openjarvis.automation.app_adapters import AdapterRegistry

    reg = AdapterRegistry(_get_pc_control())
    return [
        {
            "adapterId": a.adapter_id,
            "version": a.version,
            "windowClass": a.window_class,
            "supportedOperations": list(a.supported_operations),
            "requiredPermissions": list(a.required_permissions),
            "backgroundSafe": a.background_safe,
            "healthy": a.health_check(),
            "compatibilityStatus": a.compat_status().value,
        }
        for a in reg.list_all()
    ]


class AdapterExecuteRequest(BaseModel):
    adapter_id: str
    hwnd: int
    operation: str
    params: Dict[str, Any] = {}
    explicitly_approved: bool = False
    session_id: Optional[str] = None
    approval_id: Optional[str] = None
    timeout_s: float = 10.0
    idempotency_key: Optional[str] = None


class ScopedApprovalRequest(BaseModel):
    session_id: str
    adapter_id: str
    hwnd: int
    operation: str
    params: Dict[str, Any] = {}
    ttl_s: float = 60.0


def _extract_actor(request: Request) -> str:
    actor = getattr(request.state, "actor", None) or request.headers.get("X-OpenJarvis-Actor")
    if isinstance(actor, str) and actor.strip():
        return actor.strip()
    return "local-user"


_bg_manager = None


def _get_bg_manager():
    global _bg_manager
    if _bg_manager is None:
        from openjarvis.automation.background_control import BackgroundAutomationManager

        _bg_manager = BackgroundAutomationManager(_get_pc_control())
    return _bg_manager


class CreateSessionRequest(BaseModel):
    target_app: str
    hwnd: int
    ttl_s: float = 300.0


@lucus_router.post("/pc/sessions")
async def create_pc_session(req: CreateSessionRequest) -> Dict[str, Any]:
    s = _get_bg_manager().create_session(
        req.target_app, hwnd=req.hwnd, ttl_s=req.ttl_s
    )
    return {
        "sessionId": s.session_id,
        "targetApp": s.target_app,
        "hwnd": s.hwnd,
        "ownerPid": s.owner_pid,
        "mode": s.mode.value,
    }


@lucus_router.get("/pc/sessions")
async def list_pc_sessions() -> List[Dict[str, Any]]:
    return [
        {
            "sessionId": s.session_id,
            "targetApp": s.target_app,
            "hwnd": s.hwnd,
            "ownerPid": s.owner_pid,
            "cancelled": s.cancelled,
        }
        for s in _get_bg_manager().list_sessions()
    ]


@lucus_router.post("/pc/sessions/{session_id}/cancel")
async def cancel_pc_session(session_id: str) -> Dict[str, Any]:
    _get_bg_manager().cancel_session(session_id)
    return {"sessionId": session_id, "cancelled": True}


@lucus_router.post("/pc/approvals")
async def issue_pc_approval(
    req: ScopedApprovalRequest,
    request: Request,
) -> Dict[str, Any]:
    from openjarvis.automation.background_control import (
        BackgroundUnsupportedError,
        SessionCancelledError,
        SessionExpiredError,
        TargetOwnershipError,
    )
    from openjarvis.automation.pc_control import ApprovalScopeError

    try:
        session = _get_bg_manager().get_session(req.session_id)
        session.validate_target(req.hwnd)
        actor = _extract_actor(request)
        approval = _get_pc_control().approval_gate.issue_scoped_approval(
            actor=actor,
            session_id=req.session_id,
            hwnd=req.hwnd,
            owner_pid=session.owner_pid,
            adapter_id=req.adapter_id,
            operation=req.operation,
            params=req.params,
            ttl_s=req.ttl_s,
        )
        return {
            "approvalId": approval.approval_id,
            "actor": approval.actor,
            "sessionId": approval.session_id,
            "hwnd": approval.hwnd,
            "ownerPid": approval.owner_pid,
            "adapterId": approval.adapter_id,
            "operation": approval.operation,
        }
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except (ApprovalScopeError, TargetOwnershipError) as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except (BackgroundUnsupportedError, SessionCancelledError, SessionExpiredError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@lucus_router.get("/pc/operations")
async def list_pc_operations() -> List[Dict[str, Any]]:
    return [op.to_dict() for op in _get_bg_manager().list_operations()]


@lucus_router.get("/pc/operations/{operation_id}")
async def get_pc_operation(operation_id: str) -> Dict[str, Any]:
    try:
        return _get_bg_manager().get_operation(operation_id).to_dict()
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@lucus_router.post("/pc/operations/{operation_id}/cancel")
async def cancel_pc_operation(operation_id: str) -> Dict[str, Any]:
    try:
        return _get_bg_manager().cancel_operation(operation_id).to_dict()
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@lucus_router.post("/pc/adapters/execute")
async def execute_pc_adapter(
    req: AdapterExecuteRequest,
    request: Request,
) -> Dict[str, Any]:
    """Execute a verified background adapter operation through PCControlManager."""
    from openjarvis.automation.app_adapters import (
        AdapterRegistry,
        UnsupportedAdapterOperationError,
    )
    from openjarvis.automation.background_control import (
        BackgroundUnsupportedError,
        DuplicateOperationError,
        OperationInterruptedError,
        OperationTimeoutError,
        QueueFullError,
        SessionCancelledError,
        SessionExpiredError,
        TargetOwnershipError,
    )
    from openjarvis.automation.pc_control import (
        ApprovalRequiredError,
        ApprovalScopeError,
        EmergencyStopError,
    )

    try:
        mgr = _get_bg_manager()
        ctrl = _get_pc_control()
        adapter = AdapterRegistry(ctrl).get(req.adapter_id)
        approved = req.explicitly_approved

        if req.approval_id is not None:
            if not req.session_id:
                raise ApprovalScopeError("session_id is required when using a scoped approval_id.")
            session = mgr.get_session(req.session_id)
            session.validate_target(req.hwnd)
            ctrl.approval_gate.consume_scoped_approval(
                req.approval_id,
                actor=_extract_actor(request),
                session_id=req.session_id,
                hwnd=req.hwnd,
                owner_pid=session.owner_pid,
                adapter_id=req.adapter_id,
                operation=req.operation,
                params=req.params,
            )
            approved = True

        result_holder: Dict[str, Any] = {}

        def _run_guarded(rec) -> str:
            session_obj = mgr.get_session(req.session_id) if req.session_id else None

            def _step_check() -> None:
                ctrl.emergency_stop.check()
                if session_obj is not None:
                    session_obj.validate_target(req.hwnd)

            def _on_dispatch() -> None:
                rec.dispatched_to_os = True

            res = adapter.execute(
                req.hwnd,
                req.operation,
                params=req.params,
                explicitly_approved=approved,
                cancel_event=rec.cancel_event,
                deadline=rec.deadline,
                step_check=_step_check,
                on_dispatch=_on_dispatch,
            )
            result_holder["res"] = res
            return res.detail

        op_rec = await asyncio.to_thread(
            mgr.execute_guarded_operation,
            session_id=req.session_id,
            adapter_id=req.adapter_id,
            hwnd=req.hwnd,
            operation=req.operation,
            runner=_run_guarded,
            timeout_s=req.timeout_s,
            idempotency_key=req.idempotency_key,
        )
        res = result_holder["res"]
        return {
            "ok": res.ok,
            "operationId": op_rec.operation_id,
            "state": op_rec.state.value,
            "dispatchedToOs": op_rec.dispatched_to_os,
            "cancellable": op_rec.cancellable,
            "adapterId": res.adapter_id,
            "operation": res.operation,
            "detail": op_rec.detail,
            "backgroundSafe": res.background_safe,
        }
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except (
        ApprovalRequiredError,
        ApprovalScopeError,
        EmergencyStopError,
        TargetOwnershipError,
    ) as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except DuplicateOperationError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except QueueFullError as exc:
        raise HTTPException(status_code=429, detail=str(exc)) from exc
    except OperationTimeoutError as exc:
        raise HTTPException(status_code=408, detail=str(exc)) from exc
    except (
        BackgroundUnsupportedError,
        UnsupportedAdapterOperationError,
        SessionCancelledError,
        SessionExpiredError,
        OperationInterruptedError,
        ValueError,
    ) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@lucus_router.get("/skills")
async def list_skills() -> List[Dict[str, Any]]:
    return [
        {
            "name": s.name,
            "description": s.description,
            "version": s.version,
            "category": s.category,
            "trustedBuiltin": s.trusted_builtin,
            "requiredPermissions": s.required_permissions,
            "enabled": s.enabled,
        }
        for s in _get_skill_manager().list_all()
    ]


@lucus_router.post("/skills/{name}/toggle")
async def toggle_skill(name: str, enabled: bool) -> Dict[str, Any]:
    from openjarvis.skills.lucus_skills import SkillSecurityError

    try:
        s = _get_skill_manager().set_enabled(name, enabled)
        return {"name": s.name, "enabled": s.enabled}
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except SkillSecurityError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc


# ---------------------------------------------------------------------------
# Milestone 5.9: Unified Capabilities & Plugin Ecosystem API
# ---------------------------------------------------------------------------

_capability_registry_instance: Any = None


def _get_capability_registry() -> Any:
    global _capability_registry_instance
    if _capability_registry_instance is None:
        from pathlib import Path
        from openjarvis.skills.lucus_capabilities import CapabilityRegistry

        store_path = Path.home() / ".openjarvis" / "lucus_capabilities.json"
        reg = CapabilityRegistry(store_path=store_path)
        adapters = []
        try:
            from openjarvis.automation.app_adapters import AdapterRegistry

            adapters = AdapterRegistry(_get_pc_control()).list_all()
        except Exception:
            pass
        specialists = []
        try:
            specialists = _get_specialist_registry().list_all()
        except Exception:
            pass
        reg.sync_builtins(_get_skill_manager().list_all(), adapters=adapters, specialists=specialists)
        _capability_registry_instance = reg
    return _capability_registry_instance


class CapabilityPermissionPayload(BaseModel):
    permission: str
    grant: bool = True


class CapabilityConfigPayload(BaseModel):
    config: Dict[str, Any] = {}


class CapabilityInstallPayload(BaseModel):
    archive_path: str


@lucus_router.get("/capabilities")
async def list_capabilities() -> List[Dict[str, Any]]:
    return [c.to_dict() for c in _get_capability_registry().list_all()]


@lucus_router.get("/capabilities/audit")
async def list_capability_audit() -> List[Dict[str, Any]]:
    return _get_capability_registry().audit_log()


@lucus_router.get("/capabilities/history")
async def list_capability_history() -> List[Dict[str, Any]]:
    return _get_capability_registry().execution_history()


@lucus_router.get("/capabilities/{cap_id}")
async def get_capability(cap_id: str) -> Dict[str, Any]:
    try:
        return _get_capability_registry().get(cap_id).to_dict()
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@lucus_router.post("/capabilities/{cap_id}/toggle")
async def toggle_capability(cap_id: str, enabled: bool) -> Dict[str, Any]:
    from openjarvis.skills.lucus_capabilities import CapabilitySecurityError

    try:
        return _get_capability_registry().set_enabled(cap_id, enabled).to_dict()
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except CapabilitySecurityError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc


@lucus_router.post("/capabilities/{cap_id}/permissions")
async def update_capability_permission(
    cap_id: str, payload: CapabilityPermissionPayload
) -> Dict[str, Any]:
    from openjarvis.skills.lucus_capabilities import CapabilityValidationError

    try:
        reg = _get_capability_registry()
        cap = (
            reg.grant_permission(cap_id, payload.permission)
            if payload.grant
            else reg.revoke_permission(cap_id, payload.permission)
        )
        return cap.to_dict()
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except CapabilityValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@lucus_router.put("/capabilities/{cap_id}/config")
async def update_capability_config(
    cap_id: str, payload: CapabilityConfigPayload
) -> Dict[str, Any]:
    from openjarvis.skills.lucus_capabilities import CapabilityValidationError

    try:
        return _get_capability_registry().update_config(cap_id, payload.config).to_dict()
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except CapabilityValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@lucus_router.post("/capabilities/install-archive")
async def install_capability_archive(payload: CapabilityInstallPayload) -> Dict[str, Any]:
    from pathlib import Path
    from openjarvis.skills.lucus_capabilities import (
        CapabilitySecurityError,
        CapabilityValidationError,
    )

    try:
        cap = _get_capability_registry().install_from_archive(Path(payload.archive_path))
        return cap.to_dict()
    except CapabilitySecurityError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except CapabilityValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@lucus_router.delete("/capabilities/{cap_id}")
async def uninstall_capability(cap_id: str) -> Dict[str, Any]:
    from openjarvis.skills.lucus_capabilities import CapabilitySecurityError

    try:
        _get_capability_registry().uninstall(cap_id)
        return {"ok": True, "id": cap_id}
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except CapabilitySecurityError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc


class CapabilityExecutePayload(BaseModel):
    params: Dict[str, Any] = {}


@lucus_router.post("/capabilities/{cap_id}/execute")
async def execute_capability(
    cap_id: str, payload: CapabilityExecutePayload
) -> Dict[str, Any]:
    """Execute a trusted built-in capability after final-boundary security checks."""
    import platform
    import os

    reg = _get_capability_registry()
    try:
        cap = reg.get(cap_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    estop = _get_pc_control().emergency_stop.is_triggered
    allowed, reason = reg.check_execution(cap_id, emergency_stop_triggered=estop)
    if not allowed:
        raise HTTPException(status_code=403, detail=reason)

    # Only explicitly supported built-in handlers may execute in-process.
    if cap.id == "skill.system_info":
        output = {
            "os": platform.system(),
            "release": platform.release(),
            "machine": platform.machine(),
            "cpuCount": os.cpu_count(),
            "paramsEchoKeys": sorted(payload.params.keys())[:10],
        }
        return {
            "ok": True,
            "capabilityId": cap.id,
            "executed": True,
            "untrustedContent": True,
            "output": output,
        }

    raise HTTPException(
        status_code=400,
        detail=f"Capability '{cap.id}' does not expose a direct in-process executor.",
    )


# ---------------------------------------------------------------------------
# Milestone 6.0: Local-Only Voice Assistant API
# ---------------------------------------------------------------------------

_voice_manager_instance: Any = None


def _get_voice_manager() -> Any:
    global _voice_manager_instance
    if _voice_manager_instance is None:
        from openjarvis.speech.lucus_voice import VoicePipelineManager

        _voice_manager_instance = VoicePipelineManager()
    return _voice_manager_instance


class VoiceConfigPayload(BaseModel):
    language: Optional[str] = None
    speed: Optional[float] = None
    volume: Optional[float] = None
    input_device_id: Optional[int] = None
    output_device_id: Optional[int] = None
    wake_word_enabled: Optional[bool] = None


@lucus_router.get("/voice/status")
async def get_voice_status() -> Dict[str, Any]:
    from openjarvis.speech.qwen3_asr import Qwen3ASRProvider

    st = _get_voice_manager().status()
    st["qwen3Asr"] = Qwen3ASRProvider().status()
    return st


def _detect_audio_ext(header: bytes) -> Optional[str]:
    """Validate audio container magic bytes; never trust caller filename."""
    if len(header) >= 12 and header[:4] == b"RIFF" and header[8:12] == b"WAVE":
        return ".wav"
    if header[:4] == b"fLaC":
        return ".flac"
    if header[:4] == b"OggS":
        return ".ogg"
    if header[:3] == b"ID3" or (len(header) >= 2 and header[0] == 0xFF and (header[1] & 0xE0) == 0xE0):
        return ".mp3"
    return None


def _validate_wav_bytes(data: bytes, *, max_duration_s: float = 120.0) -> None:
    """Decode WAV header with stdlib wave module to reject malformed/excessive audio."""
    import io
    import wave

    try:
        with wave.open(io.BytesIO(data), "rb") as wf:
            channels = wf.getnchannels()
            sample_rate = wf.getframerate()
            sample_width = wf.getsampwidth()
            n_frames = wf.getnframes()
            raw_frames = wf.readframes(n_frames)
    except (wave.Error, EOFError) as exc:
        raise HTTPException(status_code=400, detail="Malformed or truncated WAV audio.") from exc
    if channels not in (1, 2):
        raise HTTPException(status_code=400, detail=f"Unsupported WAV channel count: {channels}.")
    if not (8000 <= sample_rate <= 48000):
        raise HTTPException(status_code=400, detail=f"Unsupported WAV sample rate: {sample_rate} Hz.")
    if sample_width not in (1, 2, 3, 4):
        raise HTTPException(status_code=400, detail=f"Unsupported WAV sample width: {sample_width} bytes.")
    if n_frames <= 0:
        raise HTTPException(status_code=400, detail="WAV audio contains no frames.")
    expected_bytes = n_frames * channels * sample_width
    if len(raw_frames) < expected_bytes:
        raise HTTPException(status_code=400, detail="WAV audio data is truncated relative to header.")
    duration_s = n_frames / float(sample_rate)
    if duration_s > max_duration_s:
        raise HTTPException(
            status_code=400,
            detail=f"WAV audio duration ({duration_s:.1f}s) exceeds {max_duration_s:.0f}s limit.",
        )


@lucus_router.post("/voice/transcribe-upload")
async def transcribe_voice_upload(
    file: UploadFile = File(...),
    language: Optional[str] = "auto",
) -> Dict[str, Any]:
    """Transcribe a bounded uploaded audio clip with Qwen3-ASR.

    Validates magic bytes (and full WAV header via stdlib wave), writes strictly
    to an internal temp directory with a generated filename, always deletes temp
    files, and never auto-submits.
    """
    import tempfile
    import uuid
    from pathlib import Path
    from openjarvis.speech.qwen3_asr import MAX_AUDIO_BYTES, Qwen3ASRProvider

    data = await file.read(MAX_AUDIO_BYTES + 1)
    if not data:
        raise HTTPException(status_code=400, detail="Empty audio upload.")
    if len(data) > MAX_AUDIO_BYTES:
        raise HTTPException(status_code=413, detail="Audio upload exceeds 25 MiB limit.")

    ext = _detect_audio_ext(data[:16])
    if ext is None:
        raise HTTPException(
            status_code=400,
            detail="Unsupported or invalid audio content (expected WAV, FLAC, OGG, or MP3).",
        )
    if ext == ".wav":
        _validate_wav_bytes(data)

    vm = _get_voice_manager()
    vm.clear_cancel()
    prov = Qwen3ASRProvider()
    with tempfile.TemporaryDirectory(prefix="lucus_ptt_") as tmp_dir:
        tmp_path = Path(tmp_dir) / f"clip_{uuid.uuid4().hex}{ext}"
        tmp_path.write_bytes(data)
        try:
            res = prov.transcribe(
                tmp_path,
                language=language or "auto",
                cancel_event=vm._cancel_event,
            )
            res["autoSubmitted"] = False
            return res
        finally:
            try:
                tmp_path.unlink(missing_ok=True)
            except OSError:
                pass


@lucus_router.get("/voice/devices")
async def get_voice_devices() -> Dict[str, Any]:
    from openjarvis.speech.lucus_voice import list_audio_devices

    return list_audio_devices()


@lucus_router.post("/voice/interrupt")
async def interrupt_voice() -> Dict[str, Any]:
    return _get_voice_manager().interrupt()


@lucus_router.get("/voice/tts/voices")
async def get_local_tts_voices() -> Dict[str, Any]:
    from openjarvis.speech.lucus_voice import list_local_tts_voices

    return list_local_tts_voices()


class VoiceSpeakPayload(BaseModel):
    text: str
    voice_name: Optional[str] = None
    rate: int = 0


@lucus_router.post("/voice/tts/speak")
async def speak_local_tts(payload: VoiceSpeakPayload) -> Any:
    from fastapi.responses import Response
    from openjarvis.speech.lucus_voice import synthesize_sapi_wav_bytes

    if _get_pc_control().emergency_stop.is_triggered:
        raise HTTPException(status_code=403, detail="EmergencyStop is active.")
    try:
        wav_bytes = synthesize_sapi_wav_bytes(
            payload.text, voice_name=payload.voice_name, rate=payload.rate
        )
        return Response(content=wav_bytes, media_type="audio/wav")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@lucus_router.post("/voice/config")
async def update_voice_config(payload: VoiceConfigPayload) -> Dict[str, Any]:
    try:
        cfg = _get_voice_manager().update_config(
            language=payload.language,
            speed=payload.speed,
            volume=payload.volume,
            input_device_id=payload.input_device_id,
            output_device_id=payload.output_device_id,
            wake_word_enabled=payload.wake_word_enabled,
        )
        return cfg.to_dict()
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc



@lucus_router.post("/vision/cancel")
async def cancel_vision_analysis() -> Dict[str, Any]:
    return _get_vision_provider().cancel()


@lucus_router.post("/vision/analyze-upload")
async def analyze_vision_upload(
    file: UploadFile = File(...),
    prompt: Optional[str] = "What is visible on this image?",
) -> Dict[str, Any]:
    from openjarvis.vision.local_vlm import MAX_IMAGE_BYTES, VisionError

    if _get_pc_control().emergency_stop.is_triggered:
        raise HTTPException(status_code=403, detail="EmergencyStop is active.")
    data = await file.read(MAX_IMAGE_BYTES + 1)
    if len(data) > MAX_IMAGE_BYTES:
        raise HTTPException(status_code=413, detail="Image upload exceeds 15 MiB limit.")
    try:
        return _get_vision_provider().analyze_bytes(data, prompt or "What is visible on this image?")
    except VisionError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


# ---------------------------------------------------------------------------
# Milestone 6.2: Local OCR, UI Understanding & Error Intelligence API
# ---------------------------------------------------------------------------


@lucus_router.get("/vision/ocr/languages")
async def get_vision_ocr_languages() -> Dict[str, Any]:
    from openjarvis.vision.ocr_engine import list_ocr_languages

    return list_ocr_languages()


@lucus_router.post("/vision/ocr")
async def run_vision_ocr(
    file: UploadFile = File(...),
    language: str = "en-US",
) -> Dict[str, Any]:
    from openjarvis.vision.local_vlm import MAX_IMAGE_BYTES, VisionError
    from openjarvis.vision.ocr_engine import extract_text_from_image_bytes

    if _get_pc_control().emergency_stop.is_triggered:
        raise HTTPException(status_code=403, detail="EmergencyStop is active.")
    data = await file.read(MAX_IMAGE_BYTES + 1)
    if len(data) > MAX_IMAGE_BYTES:
        raise HTTPException(status_code=413, detail="Image upload exceeds 15 MiB limit.")
    try:
        return extract_text_from_image_bytes(data, language=language)
    except VisionError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@lucus_router.post("/vision/understand-ui")
async def run_vision_understand_ui(
    file: UploadFile = File(...),
    language: str = "en-US",
) -> Dict[str, Any]:
    from openjarvis.vision.local_vlm import MAX_IMAGE_BYTES, VisionError
    from openjarvis.vision.visual_intelligence import understand_ui_from_image

    if _get_pc_control().emergency_stop.is_triggered:
        raise HTTPException(status_code=403, detail="EmergencyStop is active.")
    data = await file.read(MAX_IMAGE_BYTES + 1)
    if len(data) > MAX_IMAGE_BYTES:
        raise HTTPException(status_code=413, detail="Image upload exceeds 15 MiB limit.")
    try:
        return understand_ui_from_image(data, language=language)
    except VisionError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@lucus_router.post("/vision/explain-error")
async def run_vision_explain_error(
    file: UploadFile = File(...),
    language: str = "en-US",
) -> Dict[str, Any]:
    from openjarvis.vision.local_vlm import MAX_IMAGE_BYTES, VisionError
    from openjarvis.vision.visual_intelligence import explain_error_from_image

    if _get_pc_control().emergency_stop.is_triggered:
        raise HTTPException(status_code=403, detail="EmergencyStop is active.")
    data = await file.read(MAX_IMAGE_BYTES + 1)
    if len(data) > MAX_IMAGE_BYTES:
        raise HTTPException(status_code=413, detail="Image upload exceeds 15 MiB limit.")
    try:
        return explain_error_from_image(data, language=language)
    except VisionError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc



# ---------------------------------------------------------------------------
# Milestone 6.1B: Local-Only Vision & Screen Understanding API
# ---------------------------------------------------------------------------

_vision_provider_instance: Any = None


def _get_vision_provider() -> Any:
    global _vision_provider_instance
    if _vision_provider_instance is None:
        from openjarvis.vision.local_vlm import LocalVisionProvider

        _vision_provider_instance = LocalVisionProvider()
    return _vision_provider_instance


@lucus_router.get("/vision/status")
async def get_vision_status() -> Dict[str, Any]:
    return _get_vision_provider().status()


@lucus_router.get("/vision/monitors")
async def get_vision_monitors() -> Dict[str, Any]:
    from openjarvis.vision.local_vlm import list_monitors

    return list_monitors()


@lucus_router.post("/vision/capture-once")
async def capture_vision_monitor(monitor_index: int = 1) -> Dict[str, Any]:
    """Explicit single-shot screenshot capture (never runs automatically)."""
    import base64
    from openjarvis.vision.local_vlm import VisionError, capture_monitor_png

    if _get_pc_control().emergency_stop.is_triggered:
        raise HTTPException(status_code=403, detail="EmergencyStop is active.")
    try:
        res = capture_monitor_png(monitor_index=monitor_index)
        return {
            "ok": True,
            "monitorIndex": res["monitorIndex"],
            "width": res["width"],
            "height": res["height"],
            "imageBase64": base64.b64encode(res["pngBytes"]).decode("ascii"),
            "mimeType": "image/png",
        }
    except VisionError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@lucus_router.post("/vision/cancel")
async def cancel_vision_analysis() -> Dict[str, Any]:
    return _get_vision_provider().cancel()


@lucus_router.post("/vision/analyze-upload")
async def analyze_vision_upload(
    file: UploadFile = File(...),
    prompt: Optional[str] = "What is visible on this image?",
) -> Dict[str, Any]:
    from openjarvis.vision.local_vlm import MAX_IMAGE_BYTES, VisionError

    if _get_pc_control().emergency_stop.is_triggered:
        raise HTTPException(status_code=403, detail="EmergencyStop is active.")
    data = await file.read(MAX_IMAGE_BYTES + 1)
    if len(data) > MAX_IMAGE_BYTES:
        raise HTTPException(status_code=413, detail="Image upload exceeds 15 MiB limit.")
    try:
        return _get_vision_provider().analyze_bytes(data, prompt or "What is visible on this image?")
    except VisionError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


# ---------------------------------------------------------------------------
# Milestone 6.2: Local OCR, UI Understanding & Error Intelligence API
# ---------------------------------------------------------------------------


@lucus_router.get("/vision/ocr/languages")
async def get_vision_ocr_languages() -> Dict[str, Any]:
    from openjarvis.vision.ocr_engine import list_ocr_languages

    return list_ocr_languages()


@lucus_router.post("/vision/ocr")
async def run_vision_ocr(
    file: UploadFile = File(...),
    language: str = "en-US",
) -> Dict[str, Any]:
    from openjarvis.vision.local_vlm import MAX_IMAGE_BYTES, VisionError
    from openjarvis.vision.ocr_engine import extract_text_from_image_bytes

    if _get_pc_control().emergency_stop.is_triggered:
        raise HTTPException(status_code=403, detail="EmergencyStop is active.")
    data = await file.read(MAX_IMAGE_BYTES + 1)
    if len(data) > MAX_IMAGE_BYTES:
        raise HTTPException(status_code=413, detail="Image upload exceeds 15 MiB limit.")
    try:
        return extract_text_from_image_bytes(data, language=language)
    except VisionError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@lucus_router.post("/vision/understand-ui")
async def run_vision_understand_ui(
    file: UploadFile = File(...),
    language: str = "en-US",
) -> Dict[str, Any]:
    from openjarvis.vision.local_vlm import MAX_IMAGE_BYTES, VisionError
    from openjarvis.vision.visual_intelligence import understand_ui_from_image

    if _get_pc_control().emergency_stop.is_triggered:
        raise HTTPException(status_code=403, detail="EmergencyStop is active.")
    data = await file.read(MAX_IMAGE_BYTES + 1)
    if len(data) > MAX_IMAGE_BYTES:
        raise HTTPException(status_code=413, detail="Image upload exceeds 15 MiB limit.")
    try:
        return understand_ui_from_image(data, language=language)
    except VisionError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@lucus_router.post("/vision/explain-error")
async def run_vision_explain_error(
    file: UploadFile = File(...),
    language: str = "en-US",
) -> Dict[str, Any]:
    from openjarvis.vision.local_vlm import MAX_IMAGE_BYTES, VisionError
    from openjarvis.vision.visual_intelligence import explain_error_from_image

    if _get_pc_control().emergency_stop.is_triggered:
        raise HTTPException(status_code=403, detail="EmergencyStop is active.")
    data = await file.read(MAX_IMAGE_BYTES + 1)
    if len(data) > MAX_IMAGE_BYTES:
        raise HTTPException(status_code=413, detail="Image upload exceeds 15 MiB limit.")
    try:
        return explain_error_from_image(data, language=language)
    except VisionError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


# ---------------------------------------------------------------------------
# Milestone 6.2: Local OCR, UI Understanding & Error Intelligence API
# ---------------------------------------------------------------------------


@lucus_router.get("/vision/ocr/languages")
async def get_vision_ocr_languages() -> Dict[str, Any]:
    from openjarvis.vision.ocr_engine import list_ocr_languages

    return list_ocr_languages()


@lucus_router.post("/vision/ocr")
async def run_vision_ocr(
    file: UploadFile = File(...),
    language: str = "en-US",
) -> Dict[str, Any]:
    from openjarvis.vision.local_vlm import MAX_IMAGE_BYTES, VisionError
    from openjarvis.vision.ocr_engine import extract_text_from_image_bytes

    if _get_pc_control().emergency_stop.is_triggered:
        raise HTTPException(status_code=403, detail="EmergencyStop is active.")
    data = await file.read(MAX_IMAGE_BYTES + 1)
    if len(data) > MAX_IMAGE_BYTES:
        raise HTTPException(status_code=413, detail="Image upload exceeds 15 MiB limit.")
    try:
        return extract_text_from_image_bytes(data, language=language)
    except VisionError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@lucus_router.post("/vision/understand-ui")
async def run_vision_understand_ui(
    file: UploadFile = File(...),
    language: str = "en-US",
) -> Dict[str, Any]:
    from openjarvis.vision.local_vlm import MAX_IMAGE_BYTES, VisionError
    from openjarvis.vision.visual_intelligence import understand_ui_from_image

    if _get_pc_control().emergency_stop.is_triggered:
        raise HTTPException(status_code=403, detail="EmergencyStop is active.")
    data = await file.read(MAX_IMAGE_BYTES + 1)
    if len(data) > MAX_IMAGE_BYTES:
        raise HTTPException(status_code=413, detail="Image upload exceeds 15 MiB limit.")
    try:
        return understand_ui_from_image(data, language=language)
    except VisionError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@lucus_router.post("/vision/explain-error")
async def run_vision_explain_error(
    file: UploadFile = File(...),
    language: str = "en-US",
) -> Dict[str, Any]:
    from openjarvis.vision.local_vlm import MAX_IMAGE_BYTES, VisionError
    from openjarvis.vision.visual_intelligence import explain_error_from_image

    if _get_pc_control().emergency_stop.is_triggered:
        raise HTTPException(status_code=403, detail="EmergencyStop is active.")
    data = await file.read(MAX_IMAGE_BYTES + 1)
    if len(data) > MAX_IMAGE_BYTES:
        raise HTTPException(status_code=413, detail="Image upload exceeds 15 MiB limit.")
    try:
        return explain_error_from_image(data, language=language)
    except VisionError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


# ---------------------------------------------------------------------------
# Stage 7: Unified PC Intelligence, Discovery, Planning & Workflows API
# ---------------------------------------------------------------------------

_workflow_manager_instance: Any = None


def _get_workflow_manager() -> Any:
    global _workflow_manager_instance
    if _workflow_manager_instance is None:
        from openjarvis.automation.pc_intelligence import BoundedWorkflowManager

        _workflow_manager_instance = BoundedWorkflowManager()
    return _workflow_manager_instance


class ActionPlanPayload(BaseModel):
    request: str
    target_app: str
    target_hwnd: int = 0
    adapter_id: str = "win32_button"
    operation: str = "click"
    params: Dict[str, Any] = {}


class WorkflowCreatePayload(BaseModel):
    name: str
    steps: List[Dict[str, Any]] = []


@lucus_router.get("/pc/apps/running")
async def list_running_pc_apps() -> List[Dict[str, Any]]:
    from openjarvis.automation.pc_intelligence import discover_running_windows

    return discover_running_windows()


@lucus_router.post("/pc/plan")
async def create_pc_action_plan(payload: ActionPlanPayload) -> Dict[str, Any]:
    from openjarvis.automation.pc_intelligence import (
        PCIntelligenceSecurityError,
        build_action_plan,
    )

    try:
        plan = build_action_plan(
            request=payload.request,
            target_app=payload.target_app,
            target_hwnd=payload.target_hwnd,
            adapter_id=payload.adapter_id,
            operation=payload.operation,
            params=payload.params,
        )
        return plan.to_dict()
    except PCIntelligenceSecurityError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc


class WorkflowExecutePayload(BaseModel):
    session_id: str = ""
    approval_ids: List[str] = []
    timeout_s: float = 30.0


@lucus_router.get("/pc/workflows")
async def list_pc_workflows() -> List[Dict[str, Any]]:
    return _get_workflow_manager().list_all()


@lucus_router.get("/pc/history")
async def get_pc_workflow_history() -> List[Dict[str, Any]]:
    return _get_workflow_manager().audit_history()


@lucus_router.post("/pc/workflows")
async def create_pc_workflow(
    payload: WorkflowCreatePayload,
    x_openjarvis_actor: Optional[str] = Header(default="local-user"),
) -> Dict[str, Any]:
    from openjarvis.automation.pc_intelligence import PCIntelligenceSecurityError

    try:
        return _get_workflow_manager().create(
            payload.name, payload.steps, owner=x_openjarvis_actor or "local-user"
        )
    except PCIntelligenceSecurityError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@lucus_router.post("/pc/workflows/{wf_id}/execute")
async def execute_pc_workflow(
    wf_id: str,
    payload: WorkflowExecutePayload,
    x_openjarvis_actor: Optional[str] = Header(default="local-user"),
) -> Dict[str, Any]:
    from openjarvis.automation.pc_control import (
        ApprovalRequiredError,
        ApprovalScopeError,
        EmergencyStopError,
    )
    from openjarvis.automation.pc_intelligence import PCIntelligenceSecurityError

    try:
        return _get_workflow_manager().execute(
            wf_id,
            pc_control=_get_pc_control(),
            actor=x_openjarvis_actor or "local-user",
            session_id=payload.session_id,
            approval_ids=payload.approval_ids,
            timeout_s=payload.timeout_s,
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except (PCIntelligenceSecurityError, ApprovalRequiredError, ApprovalScopeError, EmergencyStopError) as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@lucus_router.post("/pc/workflows/{wf_id}/cancel")
async def cancel_pc_workflow(
    wf_id: str,
    x_openjarvis_actor: Optional[str] = Header(default="local-user"),
) -> Dict[str, Any]:
    from openjarvis.automation.pc_intelligence import PCIntelligenceSecurityError

    try:
        return _get_workflow_manager().cancel(wf_id, actor=x_openjarvis_actor or "local-user")
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except PCIntelligenceSecurityError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc


# ---------------------------------------------------------------------------
# Stage 8: External Connector Ecosystem & Account Authorization API
# ---------------------------------------------------------------------------

_connector_manager_instance: Any = None


def _get_connector_manager() -> Any:
    global _connector_manager_instance
    if _connector_manager_instance is None:
        from openjarvis.connectors.lucus_connectors import ConnectorEcosystemManager

        data_dir = get_data_dir()
        _connector_manager_instance = ConnectorEcosystemManager(
            store_path=data_dir / "lucus_connectors.json",
            vault_dir=data_dir / "connector_vault",
        )
    return _connector_manager_instance


class ConnectorConnectPayload(BaseModel):
    provider_id: str
    label: str = "default"
    account_identity: str
    auth_method: str = "api_token"
    secret: str
    scopes: List[str] = []


class ConnectorPermissionUpdatePayload(BaseModel):
    permissions: List[str] = []
    enabled_tools: List[str] = []


class ConnectorExecutePayload(BaseModel):
    tool: str
    params: Dict[str, Any] = {}
    session_id: str = ""
    approval_id: Optional[str] = None


@lucus_router.get("/connectors/catalog")
async def get_connector_catalog() -> List[Dict[str, Any]]:
    return _get_connector_manager().catalog()


@lucus_router.get("/connectors/accounts")
async def list_connector_accounts(
    x_openjarvis_actor: Optional[str] = Header(default="local-user"),
) -> List[Dict[str, Any]]:
    return _get_connector_manager().list_accounts(owner=x_openjarvis_actor or "local-user")


@lucus_router.get("/connectors/history")
async def get_connector_history() -> List[Dict[str, Any]]:
    return _get_connector_manager().audit_history()


@lucus_router.post("/connectors/accounts/connect")
async def connect_connector_account(
    payload: ConnectorConnectPayload,
    x_openjarvis_actor: Optional[str] = Header(default="local-user"),
) -> Dict[str, Any]:
    from openjarvis.connectors.lucus_connectors import (
        ConnectorSecurityError,
        ConnectorValidationError,
    )

    try:
        acc = _get_connector_manager().connect_account(
            provider_id=payload.provider_id,
            owner=x_openjarvis_actor or "local-user",
            label=payload.label,
            account_identity=payload.account_identity,
            auth_method=payload.auth_method,
            secret=payload.secret,
            scopes=payload.scopes,
        )
        return acc.to_safe_dict()
    except ConnectorSecurityError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ConnectorValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@lucus_router.post("/connectors/accounts/{account_id}/permissions")
async def update_connector_permissions(
    account_id: str,
    payload: ConnectorPermissionUpdatePayload,
    x_openjarvis_actor: Optional[str] = Header(default="local-user"),
) -> Dict[str, Any]:
    from openjarvis.connectors.lucus_connectors import (
        ConnectorSecurityError,
        ConnectorValidationError,
    )

    try:
        return _get_connector_manager().configure_permissions(
            account_id,
            actor=x_openjarvis_actor or "local-user",
            permissions=payload.permissions,
            enabled_tools=payload.enabled_tools,
        ).to_safe_dict()
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ConnectorSecurityError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ConnectorValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@lucus_router.post("/connectors/accounts/{account_id}/execute")
async def execute_connector_tool(
    account_id: str,
    payload: ConnectorExecutePayload,
    x_openjarvis_actor: Optional[str] = Header(default="local-user"),
) -> Dict[str, Any]:
    from openjarvis.connectors.lucus_connectors import (
        ConnectorError,
        ConnectorSecurityError,
        ConnectorValidationError,
    )

    try:
        return _get_connector_manager().execute_tool(
            account_id,
            actor=x_openjarvis_actor or "local-user",
            tool=payload.tool,
            params=payload.params,
            pc_control=_get_pc_control(),
            session_id=payload.session_id,
            approval_id=payload.approval_id,
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ConnectorSecurityError as exc:
        _emit_proactive_event(
            event_type="connector_failure",
            source="connectors",
            owner=x_openjarvis_actor or "local-user",
            payload={"account_id": account_id, "tool": payload.tool, "detail": str(exc)},
            priority="HIGH",
        )
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ConnectorValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except ConnectorError as exc:
        _emit_proactive_event(
            event_type="connector_failure",
            source="connectors",
            owner=x_openjarvis_actor or "local-user",
            payload={"account_id": account_id, "tool": payload.tool, "detail": str(exc)},
            priority="HIGH",
        )
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@lucus_router.post("/connectors/accounts/{account_id}/revoke")
async def revoke_connector_account(
    account_id: str,
    x_openjarvis_actor: Optional[str] = Header(default="local-user"),
) -> Dict[str, Any]:
    from openjarvis.connectors.lucus_connectors import ConnectorSecurityError

    try:
        res = _get_connector_manager().revoke_account(
            account_id, actor=x_openjarvis_actor or "local-user"
        ).to_safe_dict()
        _emit_proactive_event(
            event_type="connector_revoked",
            source="connectors",
            owner=x_openjarvis_actor or "local-user",
            payload={"account_id": account_id},
            priority="HIGH",
            dedup_key=f"conn_rev_{account_id}",
        )
        return res
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ConnectorSecurityError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc


# ---------------------------------------------------------------------------
# Stage 9: Proactive Intelligence, Scheduler & Notification API
# ---------------------------------------------------------------------------

_proactive_engine_instance: Any = None


def _emit_proactive_event(
    *,
    event_type: str,
    source: str,
    owner: str = "local-user",
    payload: Optional[Dict[str, Any]] = None,
    priority: str = "NORMAL",
    dedup_key: Optional[str] = None,
) -> None:
    """Best-effort event emission into Stage 9 ProactiveIntelligenceEngine."""
    try:
        _get_proactive_engine().ingest_event(
            event_type=event_type,
            source=source,
            owner=owner,
            payload=payload,
            priority=priority,
            dedup_key=dedup_key,
        )
    except Exception:
        pass


def _get_proactive_engine() -> Any:
    global _proactive_engine_instance
    if _proactive_engine_instance is None:
        from openjarvis.proactive.lucus_proactive import ProactiveIntelligenceEngine

        _proactive_engine_instance = ProactiveIntelligenceEngine(
            get_data_dir() / "lucus_proactive.db",
            memory_store=get_memory_store(),
            connector_manager=_get_connector_manager(),
            pc_control=_get_pc_control(),
        )
    return _proactive_engine_instance


class ProactiveConfigPayload(BaseModel):
    enabled: Optional[bool] = None
    paused: Optional[bool] = None
    profile: Optional[str] = None
    quiet_hours_start: Optional[int] = None
    quiet_hours_end: Optional[int] = None
    min_interval_s: Optional[int] = None
    allow_connector_checks: Optional[bool] = None


class ProactiveJobPayload(BaseModel):
    name: str
    handler: str = "task_reminder"
    recurrence: str = "once"
    interval_s: int = 3600
    requires_approval: bool = False
    params: Dict[str, Any] = {}


@lucus_router.get("/proactive/status")
async def get_proactive_status(
    x_openjarvis_actor: Optional[str] = Header(default="local-user"),
) -> Dict[str, Any]:
    return _get_proactive_engine().status_summary(owner=x_openjarvis_actor or "local-user")


@lucus_router.post("/proactive/config")
async def update_proactive_config(payload: ProactiveConfigPayload) -> Dict[str, Any]:
    from openjarvis.proactive.lucus_proactive import ProactiveValidationError

    try:
        return _get_proactive_engine().update_config(
            enabled=payload.enabled,
            paused=payload.paused,
            profile=payload.profile,
            quiet_hours_start=payload.quiet_hours_start,
            quiet_hours_end=payload.quiet_hours_end,
            min_interval_s=payload.min_interval_s,
            allow_connector_checks=payload.allow_connector_checks,
        ).to_dict()
    except ProactiveValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@lucus_router.get("/proactive/jobs")
async def list_proactive_jobs(
    x_openjarvis_actor: Optional[str] = Header(default="local-user"),
) -> List[Dict[str, Any]]:
    return _get_proactive_engine().list_jobs(owner=x_openjarvis_actor or "local-user")


@lucus_router.post("/proactive/jobs")
async def create_proactive_job(
    payload: ProactiveJobPayload,
    x_openjarvis_actor: Optional[str] = Header(default="local-user"),
) -> Dict[str, Any]:
    from openjarvis.proactive.lucus_proactive import (
        ProactiveSecurityError,
        ProactiveValidationError,
    )

    try:
        return _get_proactive_engine().create_job(
            owner=x_openjarvis_actor or "local-user",
            name=payload.name,
            handler=payload.handler,
            recurrence=payload.recurrence,
            interval_s=payload.interval_s,
            requires_approval=payload.requires_approval,
            params=payload.params,
        )
    except ProactiveSecurityError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ProactiveValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@lucus_router.post("/proactive/jobs/{job_id}/status")
async def set_proactive_job_status(
    job_id: str,
    status: str,
    x_openjarvis_actor: Optional[str] = Header(default="local-user"),
) -> Dict[str, Any]:
    from openjarvis.proactive.lucus_proactive import (
        ProactiveSecurityError,
        ProactiveValidationError,
    )

    try:
        return _get_proactive_engine().set_job_status(
            job_id, status, owner=x_openjarvis_actor or "local-user"
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ProactiveSecurityError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ProactiveValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@lucus_router.post("/proactive/jobs/run-due")
async def run_due_proactive_jobs() -> List[Dict[str, Any]]:
    estop = _get_pc_control().emergency_stop.is_triggered
    return _get_proactive_engine().run_due_jobs(emergency_stop_triggered=estop)


@lucus_router.get("/proactive/suggestions")
async def list_proactive_suggestions(
    x_openjarvis_actor: Optional[str] = Header(default="local-user"),
) -> List[Dict[str, Any]]:
    return _get_proactive_engine().list_suggestions(owner=x_openjarvis_actor or "local-user")


@lucus_router.post("/proactive/suggestions/{suggestion_id}/{action}")
async def act_proactive_suggestion(
    suggestion_id: str,
    action: str,
    x_openjarvis_actor: Optional[str] = Header(default="local-user"),
) -> Dict[str, Any]:
    from openjarvis.proactive.lucus_proactive import (
        ProactiveSecurityError,
        ProactiveValidationError,
    )

    try:
        return _get_proactive_engine().act_on_suggestion(
            suggestion_id, action, owner=x_openjarvis_actor or "local-user"
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ProactiveSecurityError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ProactiveValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@lucus_router.get("/proactive/notifications")
async def list_proactive_notifications(
    x_openjarvis_actor: Optional[str] = Header(default="local-user"),
) -> List[Dict[str, Any]]:
    return _get_proactive_engine().list_notifications(owner=x_openjarvis_actor or "local-user")


@lucus_router.post("/proactive/notifications/{notification_id}/{action}")
async def act_proactive_notification(
    notification_id: str,
    action: str,
    x_openjarvis_actor: Optional[str] = Header(default="local-user"),
) -> Dict[str, Any]:
    from openjarvis.proactive.lucus_proactive import (
        ProactiveSecurityError,
        ProactiveValidationError,
    )

    try:
        return _get_proactive_engine().update_notification(
            notification_id, action, owner=x_openjarvis_actor or "local-user"
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ProactiveSecurityError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ProactiveValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@lucus_router.get("/proactive/history")
async def list_proactive_history(
    limit: int = 50,
    x_openjarvis_actor: Optional[str] = Header(default="local-user"),
) -> List[Dict[str, Any]]:
    return _get_proactive_engine().list_history(
        owner=x_openjarvis_actor or "local-user", limit=limit
    )


@lucus_router.get("/proactive/events")
async def list_proactive_events(
    limit: int = 50,
    x_openjarvis_actor: Optional[str] = Header(default="local-user"),
) -> List[Dict[str, Any]]:
    return _get_proactive_engine().list_events(
        owner=x_openjarvis_actor or "local-user", limit=limit
    )


# ---------------------------------------------------------------------------
# Stage 10.2: Model Fallback Policy, Unified Backup/Restore & Diagnostics
# ---------------------------------------------------------------------------


class ModelPolicyPayload(BaseModel):
    fallback_model_id: Optional[str] = None
    fallback_model_path: Optional[str] = None
    fallback_enabled: Optional[bool] = None
    primary_enabled: Optional[bool] = None
    user_override: Optional[str] = None


class ModelActivatePolicyPayload(BaseModel):
    task: str = "chat"


@lucus_router.get("/model/policy")
async def get_model_policy() -> Dict[str, Any]:
    return get_primary_model_store().load().to_dict()


@lucus_router.post("/model/policy")
async def update_model_policy(payload: ModelPolicyPayload) -> Dict[str, Any]:
    return get_primary_model_store().update_policy(
        fallback_model_id=payload.fallback_model_id,
        fallback_model_path=payload.fallback_model_path,
        fallback_enabled=payload.fallback_enabled,
        primary_enabled=payload.primary_enabled,
        user_override=payload.user_override,
    ).to_dict()


@lucus_router.post("/model/policy/restore-recommended")
async def restore_recommended_model_policy() -> Dict[str, Any]:
    return get_primary_model_store().restore_recommended().to_dict()


@lucus_router.post("/model/activate-policy")
async def activate_model_with_policy(payload: ModelActivatePolicyPayload) -> Dict[str, Any]:
    from openjarvis.engine.lifecycle import InsufficientMemoryError
    from openjarvis.engine.llama_runtime import find_llama_server
    from openjarvis.engine.primary_model import PrimaryModelError

    try:
        return await get_primary_model_store().activate_with_fallback(
            _lifecycle_manager,
            task=payload.task,
            runtime_available=find_llama_server() is not None,
        )
    except InsufficientMemoryError as exc:
        raise HTTPException(status_code=507, detail=str(exc)) from exc
    except PrimaryModelError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


def _get_backup_service() -> Any:
    from openjarvis.core.lucus_backup_diagnostics import LucusBackupService

    cap_path = Path.home() / ".openjarvis" / "lucus_capabilities.json"
    return LucusBackupService(get_data_dir(), extra_config_paths=[cap_path])


class BackupCreatePayload(BaseModel):
    label: str = "manual"


class BackupConfirmPayload(BaseModel):
    confirm: bool = False


@lucus_router.get("/backups")
async def list_lucus_backups() -> Dict[str, Any]:
    svc = _get_backup_service()
    return {
        "backups": svc.list_backups(),
        "estimate": svc.estimate_storage_bytes(),
        "backupRoot": str(svc.backup_root),
    }


@lucus_router.post("/backups")
async def create_lucus_backup(payload: BackupCreatePayload) -> Dict[str, Any]:
    from openjarvis.core.lucus_backup_diagnostics import BackupError

    try:
        return _get_backup_service().create_backup(label=payload.label)
    except BackupError as exc:
        raise HTTPException(status_code=507, detail=str(exc)) from exc


@lucus_router.get("/backups/{backup_id}/validate")
async def validate_lucus_backup(backup_id: str) -> Dict[str, Any]:
    from openjarvis.core.lucus_backup_diagnostics import BackupValidationError

    try:
        return _get_backup_service().validate_backup(backup_id)
    except BackupValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@lucus_router.post("/backups/{backup_id}/restore")
async def restore_lucus_backup(backup_id: str, payload: BackupConfirmPayload) -> Dict[str, Any]:
    from openjarvis.core.lucus_backup_diagnostics import BackupError, BackupValidationError

    global _proactive_engine_instance, _memory_store
    was_worker_running = bool(
        _proactive_engine_instance is not None
        and _proactive_engine_instance._worker_thread is not None
        and _proactive_engine_instance._worker_thread.is_alive()
    )

    def _close_all() -> None:
        global _proactive_engine_instance, _memory_store
        if _proactive_engine_instance is not None:
            _proactive_engine_instance.close()
            _proactive_engine_instance = None
        _memory_store = None

    def _reopen_all() -> None:
        if was_worker_running:
            _get_proactive_engine().start_worker()

    try:
        return _get_backup_service().restore_backup(
            backup_id,
            confirm=payload.confirm,
            close_callbacks=[_close_all],
            reopen_callbacks=[_reopen_all],
        )
    except BackupValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except BackupError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@lucus_router.delete("/backups/{backup_id}")
async def delete_lucus_backup(backup_id: str, confirm: bool = False) -> Dict[str, Any]:
    from openjarvis.core.lucus_backup_diagnostics import BackupValidationError

    try:
        return _get_backup_service().delete_backup(backup_id, confirm=confirm)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except BackupValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


def _companion_config_path() -> Path:
    return get_data_dir() / "lucus_companion.json"


def _load_companion_config() -> Dict[str, Any]:
    import json

    p = _companion_config_path()
    default_cfg = {
        "enabled": False,
        "paused": False,
        "visible": True,
        "reducedMotion": False,
    }
    if not p.is_file():
        return default_cfg
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
        return {
            "enabled": bool(raw.get("enabled", False)),
            "paused": bool(raw.get("paused", False)),
            "visible": bool(raw.get("visible", True)),
            "reducedMotion": bool(raw.get("reducedMotion", False)),
        }
    except Exception:
        return default_cfg


@lucus_router.get("/companion/config")
async def get_companion_config() -> Dict[str, Any]:
    return _load_companion_config()


@lucus_router.post("/companion/config")
async def update_companion_config(payload: Dict[str, Any]) -> Dict[str, Any]:
    import json

    cur = _load_companion_config()
    for k in ("enabled", "paused", "visible", "reducedMotion"):
        if k in payload:
            cur[k] = bool(payload[k])
    p = _companion_config_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(cur, indent=2), encoding="utf-8")
    return cur


@lucus_router.get("/diagnostics/export")
async def export_redacted_diagnostics(
    x_openjarvis_actor: Optional[str] = Header(default="local-user"),
) -> Dict[str, Any]:
    from openjarvis.core.lucus_backup_diagnostics import LucusDiagnosticsService
    from openjarvis.engine.llama_runtime import find_llama_server

    svc = LucusDiagnosticsService(get_data_dir())
    actor = x_openjarvis_actor or "local-user"
    return svc.build_package(
        model_info=get_primary_model_store().load().to_dict(),
        lifecycle_info={
            "activeModel": _lifecycle_manager.active_model,
            "state": _lifecycle_manager.state.value,
        },
        runtime_available=find_llama_server() is not None,
        connector_accounts=_get_connector_manager().list_accounts(owner=actor),
        proactive_status=_get_proactive_engine().status_summary(owner=actor),
        emergency_stop=_get_pc_control().emergency_stop.is_triggered,
        companion_status=_load_companion_config(),
    )
