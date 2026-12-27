"""Stage 4.1: Resource-aware single-active-model lifecycle manager for LUCUS.

Enforces:
- One global model lifecycle lock.
- Single-active-model invariant.
- Explicit states: IDLE, LOADING, ACTIVE, UNLOADING, FAILED.
- Dynamic psutil RAM admission (no double-counting process RSS).
- Explicit Ollama ``keep_alive: 0`` unload + ``/api/ps`` verification.
- Fail-closed ``InsufficientMemoryError``; never triggers automatic model downloads.
"""

from __future__ import annotations

import asyncio
import enum
import logging
from typing import Any, Callable, Optional

import httpx
import psutil

from openjarvis.security.local_only import assert_loopback_inference_url

logger = logging.getLogger(__name__)


class ModelLifecycleState(str, enum.Enum):
    IDLE = "IDLE"
    LOADING = "LOADING"
    ACTIVE = "ACTIVE"
    UNLOADING = "UNLOADING"
    FAILED = "FAILED"


class InsufficientMemoryError(MemoryError):
    """Raised when available system RAM cannot safely accommodate a model load."""


class ModelLifecycleError(RuntimeError):
    """Raised when model load/unload verification fails or times out."""


def estimate_required_ram_bytes(
    *,
    model_footprint_bytes: int,
    num_ctx: int = 2048,
    voice_ram_bytes: int = 0,
    configured_reserve_mb: int = 3072,
    total_ram_bytes: Optional[int] = None,
) -> int:
    """Compute required available RAM for safe model admission."""
    total = total_ram_bytes if total_ram_bytes is not None else psutil.virtual_memory().total
    safety_reserve = max(configured_reserve_mb * 1024 * 1024, int(0.15 * total))
    # Conservative KV-cache estimate (~0.5 MB per token for small quantized models)
    kv_cache_bytes = max(0, num_ctx) * 512 * 1024
    switch_headroom = int(0.25 * max(0, model_footprint_bytes))
    return (
        max(0, model_footprint_bytes)
        + kv_cache_bytes
        + max(0, voice_ram_bytes)
        + switch_headroom
        + safety_reserve
    )


class ModelLifecycleManager:
    """Coordinates single-active-model loading, unloading, and RAM admission."""

    def __init__(
        self,
        ollama_host: str = "http://127.0.0.1:11434",
        *,
        unload_timeout_s: float = 10.0,
        poll_interval_s: float = 0.25,
        transport: Optional[httpx.AsyncBaseTransport] = None,
    ) -> None:
        assert_loopback_inference_url(ollama_host, context="lifecycle:ollama")
        self._host = ollama_host.rstrip("/")
        self._unload_timeout_s = unload_timeout_s
        self._poll_interval_s = poll_interval_s
        self._transport = transport
        self._lock = asyncio.Lock()
        self.state: ModelLifecycleState = ModelLifecycleState.IDLE
        self.active_model: Optional[str] = None

    async def _is_model_loaded(self, client: httpx.AsyncClient, model: str) -> bool:
        resp = await client.get(f"{self._host}/api/ps")
        resp.raise_for_status()
        data = resp.json()
        models = data.get("models") or []
        return any(m.get("name") == model or m.get("model") == model for m in models)

    async def unload_active_model(
        self,
        unload_fn: Optional[Callable[[str], Any]] = None,
    ) -> None:
        """Explicitly unload the active model and verify via ``/api/ps`` or ``unload_fn``."""
        if not self.active_model:
            self.state = ModelLifecycleState.IDLE
            return

        target = self.active_model
        self.state = ModelLifecycleState.UNLOADING
        if unload_fn is not None:
            res = unload_fn(target)
            if asyncio.iscoroutine(res):
                await res
            self.active_model = None
            self.state = ModelLifecycleState.IDLE
            return

        async with httpx.AsyncClient(
            follow_redirects=False,
            timeout=5.0,
            transport=self._transport,
        ) as client:
            await client.post(
                f"{self._host}/api/generate",
                json={"model": target, "keep_alive": 0},
            )
            deadline = asyncio.get_running_loop().time() + self._unload_timeout_s
            while asyncio.get_running_loop().time() < deadline:
                if not await self._is_model_loaded(client, target):
                    self.active_model = None
                    self.state = ModelLifecycleState.IDLE
                    return
                await asyncio.sleep(self._poll_interval_s)

        self.state = ModelLifecycleState.FAILED
        raise ModelLifecycleError(
            f"Timed out waiting for '{target}' to unload from {self._host}/api/ps."
        )

    async def ensure_model_active(
        self,
        model: str,
        *,
        model_footprint_bytes: int,
        num_ctx: int = 2048,
        voice_ram_bytes: int = 0,
        load_fn: Optional[Callable[[str], Any]] = None,
        unload_fn: Optional[Callable[[str], Any]] = None,
    ) -> str:
        """Acquire global lock, evict prior model if needed, check RAM, and activate."""
        async with self._lock:
            if self.active_model == model and self.state == ModelLifecycleState.ACTIVE:
                return model

            if self.active_model is not None:
                await self.unload_active_model(unload_fn=unload_fn)

            avail = psutil.virtual_memory().available
            required = estimate_required_ram_bytes(
                model_footprint_bytes=model_footprint_bytes,
                num_ctx=num_ctx,
                voice_ram_bytes=voice_ram_bytes,
            )
            if avail < required:
                self.state = ModelLifecycleState.FAILED
                raise InsufficientMemoryError(
                    f"Insufficient RAM for '{model}': available={avail // (1024*1024)} MB, "
                    f"required={required // (1024*1024)} MB."
                )

            self.state = ModelLifecycleState.LOADING
            try:
                if load_fn is not None:
                    res = load_fn(model)
                    if asyncio.iscoroutine(res):
                        await res
                self.active_model = model
                self.state = ModelLifecycleState.ACTIVE
                return model
            except asyncio.CancelledError:
                self.state = ModelLifecycleState.FAILED
                raise
            except Exception:
                self.state = ModelLifecycleState.FAILED
                raise
