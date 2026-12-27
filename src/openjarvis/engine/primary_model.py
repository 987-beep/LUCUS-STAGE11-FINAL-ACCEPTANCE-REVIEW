"""Milestone 5.3: Persistent primary AI model configuration for LUCUS.

Default selected primary brain (evidence-based Milestone 5.3 decision):
    Qwen3-1.7B-Q4_K_M.gguf (llama.cpp b13707, ctx=1024, threads=2, enable_thinking=False)

Guarantees:
- Persists to JSON inside ``get_data_dir()``.
- Validates model file existence, GGUF metadata, and 3 GiB RAM reserve before activation.
- Never silently downloads models, never falls back to cloud, never auto-switches.
- Updates persistent config ONLY after successful activation through ``ModelLifecycleManager``.
"""

from __future__ import annotations

import json
import threading
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

import psutil

from openjarvis.core.paths import get_data_dir
from openjarvis.engine.lifecycle import (
    InsufficientMemoryError,
    ModelLifecycleManager,
    estimate_required_ram_bytes,
)
from openjarvis.engine.llama_runtime import MIN_SAFETY_RESERVE_MB
from openjarvis.engine.model_inventory import inspect_gguf_metadata

DEFAULT_PRIMARY_MODEL_ID = "Qwen3-1.7B-Q4_K_M.gguf"
DEFAULT_FALLBACK_MODEL_ID = "Qwen3-0.6B-tools-Q4_K_M.gguf"
DEFAULT_MODELS_DIR = Path(r"A:\L\Models")

MODEL_POLICY_STATES = frozenset({
    "PRIMARY_ACTIVE",
    "FALLBACK_ACTIVE",
    "LOADING",
    "UNAVAILABLE",
    "INSUFFICIENT_MEMORY",
    "LOAD_FAILED",
    "NO_SAFE_FALLBACK",
})


class PrimaryModelError(RuntimeError):
    """Raised when the configured primary model is missing, invalid, or unsupported."""


@dataclass(slots=True)
class PrimaryModelConfig:
    model_id: str = DEFAULT_PRIMARY_MODEL_ID
    model_path: str = str(DEFAULT_MODELS_DIR / DEFAULT_PRIMARY_MODEL_ID)
    runtime: str = "llama.cpp"
    ctx_size: int = 1024
    threads: int = 2
    batch_size: int = 256
    enable_thinking: bool = False
    last_activated_at: Optional[str] = None
    fallback_model_id: Optional[str] = DEFAULT_FALLBACK_MODEL_ID
    fallback_model_path: Optional[str] = str(DEFAULT_MODELS_DIR / DEFAULT_FALLBACK_MODEL_ID)
    fallback_enabled: bool = True
    primary_enabled: bool = True
    task_compatibility: List[str] = field(default_factory=lambda: ["chat", "reasoning", "tools"])
    fallback_task_compatibility: List[str] = field(default_factory=lambda: ["chat", "tools"])
    selection_status: str = "UNAVAILABLE"
    last_activation_result: Optional[str] = None
    last_failure_reason: Optional[str] = None
    user_override: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        p = Path(self.model_path)
        size_bytes = p.stat().st_size if p.is_file() else 0
        fb_p = Path(self.fallback_model_path) if self.fallback_model_path else None
        fb_bytes = fb_p.stat().st_size if (fb_p is not None and fb_p.is_file()) else 0
        return {
            "modelId": self.model_id,
            "modelPath": self.model_path,
            "runtime": self.runtime,
            "ctxSize": self.ctx_size,
            "threads": self.threads,
            "batchSize": self.batch_size,
            "enableThinking": self.enable_thinking,
            "lastActivatedAt": self.last_activated_at,
            "exists": p.is_file(),
            "sizeBytes": size_bytes,
            "sizeGib": round(size_bytes / (1024**3), 3) if size_bytes else 0.0,
            "fallbackModelId": self.fallback_model_id,
            "fallbackModelPath": self.fallback_model_path,
            "fallbackExists": bool(fb_p is not None and fb_p.is_file()),
            "fallbackSizeBytes": fb_bytes,
            "fallbackEnabled": self.fallback_enabled,
            "primaryEnabled": self.primary_enabled,
            "taskCompatibility": list(self.task_compatibility),
            "fallbackTaskCompatibility": list(self.fallback_task_compatibility),
            "selectionStatus": self.selection_status,
            "lastActivationResult": self.last_activation_result,
            "lastFailureReason": self.last_failure_reason,
            "userOverride": self.user_override,
        }


class PrimaryModelStore:
    """Manages loading, validating, persisting, and deliberately switching the primary model."""

    def __init__(self, config_path: Optional[Path] = None) -> None:
        self._path = config_path or (Path(get_data_dir()) / "lucus_primary_model.json")
        self._io_lock = threading.RLock()

    @property
    def path(self) -> Path:
        return self._path

    def load(self) -> PrimaryModelConfig:
        with self._io_lock:
            if not self._path.is_file():
                return PrimaryModelConfig()
            try:
                raw = json.loads(self._path.read_text(encoding="utf-8"))
                return PrimaryModelConfig(
                    model_id=str(raw.get("model_id", DEFAULT_PRIMARY_MODEL_ID)),
                    model_path=str(raw.get("model_path", DEFAULT_MODELS_DIR / DEFAULT_PRIMARY_MODEL_ID)),
                    runtime=str(raw.get("runtime", "llama.cpp")),
                    ctx_size=int(raw.get("ctx_size", 1024)),
                    threads=int(raw.get("threads", 2)),
                    batch_size=int(raw.get("batch_size", 256)),
                    enable_thinking=bool(raw.get("enable_thinking", False)),
                    last_activated_at=raw.get("last_activated_at"),
                    fallback_model_id=raw.get("fallback_model_id", DEFAULT_FALLBACK_MODEL_ID),
                    fallback_model_path=raw.get(
                        "fallback_model_path", str(DEFAULT_MODELS_DIR / DEFAULT_FALLBACK_MODEL_ID)
                    ),
                    fallback_enabled=bool(raw.get("fallback_enabled", True)),
                    primary_enabled=bool(raw.get("primary_enabled", True)),
                    task_compatibility=list(raw.get("task_compatibility") or ["chat", "reasoning", "tools"]),
                    fallback_task_compatibility=list(
                        raw.get("fallback_task_compatibility") or ["chat", "tools"]
                    ),
                    selection_status=str(raw.get("selection_status", "UNAVAILABLE")),
                    last_activation_result=raw.get("last_activation_result"),
                    last_failure_reason=raw.get("last_failure_reason"),
                    user_override=raw.get("user_override"),
                )
            except Exception:
                return PrimaryModelConfig()

    def save(self, cfg: PrimaryModelConfig) -> None:
        with self._io_lock:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            self._path.write_text(json.dumps(asdict(cfg), indent=2), encoding="utf-8")

    def validate_candidate(
        self,
        model_path: Path,
        *,
        ctx_size: int = 1024,
        check_ram: bool = True,
    ) -> int:
        if not model_path.is_file():
            raise PrimaryModelError(f"Model file not found: {model_path}")
        try:
            meta = inspect_gguf_metadata(model_path)
        except Exception as exc:
            raise PrimaryModelError(f"Invalid GGUF model '{model_path.name}': {exc}") from exc
        arch = str(meta.get("general.architecture", "")).lower()
        if not arch or arch == "clip":
            raise PrimaryModelError(
                f"Unsupported primary model architecture '{arch}' for '{model_path.name}'."
            )
        footprint = model_path.stat().st_size
        if check_ram:
            avail = psutil.virtual_memory().available
            req = estimate_required_ram_bytes(
                model_footprint_bytes=footprint,
                num_ctx=ctx_size,
                configured_reserve_mb=MIN_SAFETY_RESERVE_MB,
            )
            if avail < req:
                raise InsufficientMemoryError(
                    f"Insufficient RAM for '{model_path.name}': "
                    f"available={avail // (1024**2)} MB < required={req // (1024**2)} MB."
                )
        return footprint

    async def switch_primary(
        self,
        lifecycle: ModelLifecycleManager,
        model_path: Path,
        *,
        ctx_size: int = 1024,
        threads: int = 2,
        batch_size: int = 256,
        enable_thinking: bool = False,
        load_fn: Optional[Callable[[str], Any]] = None,
        unload_fn: Optional[Callable[[str], Any]] = None,
    ) -> PrimaryModelConfig:
        """Validate candidate, switch through ModelLifecycleManager, then persist config."""
        footprint = self.validate_candidate(model_path, ctx_size=ctx_size, check_ram=True)
        await lifecycle.ensure_model_active(
            model_path.name,
            model_footprint_bytes=footprint,
            num_ctx=ctx_size,
            load_fn=load_fn,
            unload_fn=unload_fn,
        )
        new_cfg = PrimaryModelConfig(
            model_id=model_path.name,
            model_path=str(model_path),
            runtime="llama.cpp",
            ctx_size=ctx_size,
            threads=threads,
            batch_size=batch_size,
            enable_thinking=enable_thinking,
            last_activated_at=datetime.now(timezone.utc).isoformat(),
        )
        self.save(new_cfg)
        return new_cfg

    def update_policy(
        self,
        *,
        fallback_model_id: Optional[str] = None,
        fallback_model_path: Optional[str] = None,
        fallback_enabled: Optional[bool] = None,
        primary_enabled: Optional[bool] = None,
        user_override: Optional[str] = None,
    ) -> PrimaryModelConfig:
        cfg = self.load()
        if fallback_model_id is not None:
            cfg.fallback_model_id = fallback_model_id
        if fallback_model_path is not None:
            cfg.fallback_model_path = fallback_model_path
        if fallback_enabled is not None:
            cfg.fallback_enabled = bool(fallback_enabled)
        if primary_enabled is not None:
            cfg.primary_enabled = bool(primary_enabled)
        if user_override is not None:
            cfg.user_override = user_override.strip() or None
        self.save(cfg)
        return cfg

    def restore_recommended(self) -> PrimaryModelConfig:
        cfg = PrimaryModelConfig()
        self.save(cfg)
        return cfg

    async def activate_with_fallback(
        self,
        lifecycle: ModelLifecycleManager,
        *,
        task: str = "chat",
        runtime_available: bool = True,
        available_bytes_override: Optional[int] = None,
        load_fn: Optional[Callable[[str], Any]] = None,
        unload_fn: Optional[Callable[[str], Any]] = None,
        shutdown_event: Optional[Any] = None,
    ) -> Dict[str, Any]:
        """Deterministically select & activate primary or fallback local model."""
        cfg = self.load()
        decisions: List[Dict[str, Any]] = []

        if shutdown_event is not None and shutdown_event.is_set():
            cfg.selection_status = "UNAVAILABLE"
            cfg.last_failure_reason = "Application shutting down"
            cfg.last_activation_result = "aborted_shutdown"
            self.save(cfg)
            raise PrimaryModelError("Model activation aborted: application is shutting down.")

        if not runtime_available:
            cfg.selection_status = "UNAVAILABLE"
            cfg.last_failure_reason = "Local llama.cpp runtime unavailable"
            cfg.last_activation_result = "runtime_missing"
            self.save(cfg)
            raise PrimaryModelError("Local llama.cpp runtime is unavailable.")

        candidates: List[tuple[str, str, Optional[str], bool, List[str]]] = [
            ("primary", cfg.model_id, cfg.model_path, cfg.primary_enabled, cfg.task_compatibility),
        ]
        if cfg.fallback_enabled and cfg.fallback_model_path:
            candidates.append(
                (
                    "fallback",
                    cfg.fallback_model_id or Path(cfg.fallback_model_path).name,
                    cfg.fallback_model_path,
                    True,
                    cfg.fallback_task_compatibility,
                )
            )

        saw_low_ram = False
        last_err = "No eligible local model"

        for role, mid, mpath_str, enabled, compat in candidates:
            if not enabled or not mpath_str:
                decisions.append({"role": role, "modelId": mid, "accepted": False, "reason": "disabled_or_unset"})
                continue
            if task and compat and task not in compat:
                decisions.append({"role": role, "modelId": mid, "accepted": False, "reason": f"incompatible_task:{task}"})
                last_err = f"Model '{mid}' incompatible with task '{task}'"
                continue

            mpath = Path(mpath_str)
            try:
                footprint = self.validate_candidate(mpath, ctx_size=cfg.ctx_size, check_ram=False)
            except PrimaryModelError as exc:
                decisions.append({"role": role, "modelId": mid, "accepted": False, "reason": str(exc)})
                last_err = str(exc)
                continue

            avail = available_bytes_override if available_bytes_override is not None else psutil.virtual_memory().available
            req = estimate_required_ram_bytes(
                model_footprint_bytes=footprint,
                num_ctx=cfg.ctx_size,
                configured_reserve_mb=MIN_SAFETY_RESERVE_MB,
            )
            if avail < req:
                saw_low_ram = True
                reason = (
                    f"Insufficient RAM ({avail // (1024**2)} MB < {req // (1024**2)} MB including 3 GiB reserve)"
                )
                decisions.append({"role": role, "modelId": mid, "accepted": False, "reason": reason})
                last_err = reason
                continue

            cfg.selection_status = "LOADING"
            try:
                await lifecycle.ensure_model_active(
                    mid,
                    model_footprint_bytes=footprint,
                    num_ctx=cfg.ctx_size,
                    load_fn=load_fn,
                    unload_fn=unload_fn,
                )
                cfg.selection_status = "PRIMARY_ACTIVE" if role == "primary" else "FALLBACK_ACTIVE"
                cfg.last_activated_at = datetime.now(timezone.utc).isoformat()
                cfg.last_activation_result = f"{role}_activated"
                if role == "primary":
                    cfg.last_failure_reason = None
                decisions.append({"role": role, "modelId": mid, "accepted": True, "reason": "activated"})
                self.save(cfg)
                return {
                    "selectedModel": mid,
                    "role": role,
                    "status": cfg.selection_status,
                    "fallbackUsed": role == "fallback",
                    "decisions": decisions,
                }
            except InsufficientMemoryError as exc:
                saw_low_ram = True
                decisions.append({"role": role, "modelId": mid, "accepted": False, "reason": str(exc)})
                last_err = str(exc)
            except Exception as exc:
                decisions.append({"role": role, "modelId": mid, "accepted": False, "reason": f"load_failed:{exc}"})
                last_err = f"Load failed for '{mid}': {exc}"

        cfg.selection_status = "INSUFFICIENT_MEMORY" if saw_low_ram else "NO_SAFE_FALLBACK"
        cfg.last_failure_reason = last_err
        cfg.last_activation_result = "failed"
        self.save(cfg)
        if saw_low_ram:
            raise InsufficientMemoryError(last_err)
        raise PrimaryModelError(last_err)
