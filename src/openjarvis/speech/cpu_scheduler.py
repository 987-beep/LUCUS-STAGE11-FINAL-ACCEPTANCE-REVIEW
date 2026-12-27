"""Stage 4.3 / Stage 5: Shared CPU-work scheduler for 2-core / 4-thread i3-6100T.

Coordinates Ollama inference, Faster-Whisper CPU INT8, and Kokoro TTS so
heavy CPU tasks never run concurrently.

Important Python threading guarantee:
A worker thread started for blocking transcription cannot be forcibly killed on
``asyncio.CancelledError``. ``run_ptt_thread()`` holds ``self._lock`` via
``asyncio.shield()`` until the underlying thread **actually finishes**, so a
second CPU-heavy task cannot start prematurely and temporary files passed into
the thread are only cleaned up inside the worker's ``finally`` block.
"""

from __future__ import annotations

import asyncio
from concurrent.futures import ThreadPoolExecutor
from typing import Awaitable, Callable, Optional, TypeVar

T = TypeVar("T")


def faster_whisper_cpu_defaults() -> dict[str, object]:
    """Return CPU-safe Faster-Whisper defaults for i3-6100T (no CUDA)."""
    return {
        "device": "cpu",
        "compute_type": "int8",
        "cpu_threads": 2,
    }


class CPUWorkScheduler:
    """Serializes heavy CPU work and gives Push-to-Talk cancellation priority."""

    def __init__(self) -> None:
        self._lock = asyncio.Lock()
        self._active_task: Optional[asyncio.Task[object]] = None
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="lucus-cpu")
        self._active_thread_future: Optional[asyncio.Future[object]] = None
        self.voice_status: str = "idle"
        self.queued_requests: int = 0

    async def _cancel_active_async_task(self) -> None:
        active = self._active_task
        if active is not None and not active.done():
            active.cancel()
            try:
                await active
            except (asyncio.CancelledError, Exception):
                pass

    async def _await_active_thread(self) -> None:
        fut = self._active_thread_future
        if fut is not None and not fut.done():
            try:
                await asyncio.shield(fut)
            except (asyncio.CancelledError, Exception):
                pass

    async def run_background(self, coro: Awaitable[object]) -> object:
        """Run a normal-priority CPU task (LLM inference or Kokoro TTS)."""
        self.queued_requests += 1
        queued = True
        try:
            async with self._lock:
                self.queued_requests = max(0, self.queued_requests - 1)
                queued = False
                await self._await_active_thread()
                task = asyncio.create_task(coro)  # type: ignore[arg-type]
                self._active_task = task
                try:
                    return await task
                finally:
                    if self._active_task is task:
                        self._active_task = None
        finally:
            if queued:
                self.queued_requests = max(0, self.queued_requests - 1)

    async def run_ptt_priority(
        self,
        transcribe_fn: Callable[[], Awaitable[str]],
    ) -> str:
        """Cancel any active LLM/TTS task, wait for completion, then transcribe.

        Transcription alone never automatically triggers an LLM response or TTS.
        """
        await self._cancel_active_async_task()
        self.voice_status = "transcribing"
        try:
            async with self._lock:
                await self._await_active_thread()
                return await transcribe_fn()
        except BaseException:
            self.voice_status = "error"
            raise
        else:
            self.voice_status = "idle"

    async def run_ptt_thread(self, fn: Callable[[], T]) -> T:
        """Run a blocking CPU-bound callable on a dedicated single worker thread.

        If the awaiting coroutine is cancelled, ``self._lock`` is NOT released
        until the underlying OS thread actually completes.
        """
        await self._cancel_active_async_task()
        self.voice_status = "transcribing"
        loop = asyncio.get_running_loop()
        await self._lock.acquire()
        thread_fut: Optional[asyncio.Future[object]] = None
        lock_transferred = False
        try:
            await self._await_active_thread()
            thread_fut = loop.run_in_executor(self._executor, fn)  # type: ignore[arg-type]
            self._active_thread_future = thread_fut

            def _release_when_done(_fut: asyncio.Future[object]) -> None:
                if self._active_thread_future is _fut:
                    self._active_thread_future = None
                if self.voice_status == "transcribing":
                    self.voice_status = "error" if _fut.exception() is not None else "idle"
                if self._lock.locked():
                    self._lock.release()

            thread_fut.add_done_callback(_release_when_done)
            lock_transferred = True
            return await asyncio.shield(thread_fut)  # type: ignore[return-value]
        except BaseException:
            if not lock_transferred:
                self.voice_status = "error"
                if self._lock.locked():
                    self._lock.release()
            raise

    def shutdown(self, *, wait: bool = True) -> None:
        """Shut down the dedicated CPU worker thread cleanly."""
        self._executor.shutdown(wait=wait, cancel_futures=True)
