"""Tests for Stage 4.3 / Stage 5 CPUWorkScheduler."""

from __future__ import annotations

import asyncio
import threading
import time
import unittest

from openjarvis.speech.cpu_scheduler import (
    CPUWorkScheduler,
    faster_whisper_cpu_defaults,
)


class TestCPUWorkScheduler(unittest.TestCase):
    def test_faster_whisper_cpu_int8_defaults(self) -> None:
        cfg = faster_whisper_cpu_defaults()
        self.assertEqual(cfg["device"], "cpu")
        self.assertEqual(cfg["compute_type"], "int8")
        self.assertEqual(cfg["cpu_threads"], 2)

    def test_ptt_cancels_active_background_task(self) -> None:
        sched = CPUWorkScheduler()
        cancelled = False

        async def _run() -> str:
            nonlocal cancelled

            async def _slow_llm() -> str:
                nonlocal cancelled
                try:
                    await asyncio.sleep(5)
                    return "done"
                except asyncio.CancelledError:
                    cancelled = True
                    raise

            bg = asyncio.create_task(sched.run_background(_slow_llm()))
            await asyncio.sleep(0.02)
            text = await sched.run_ptt_priority(lambda: asyncio.sleep(0, result="hello"))
            try:
                await bg
            except asyncio.CancelledError:
                pass
            return text

        out = asyncio.run(_run())
        self.assertEqual(out, "hello")
        self.assertTrue(cancelled)
        sched.shutdown(wait=True)

    def test_cancelled_ptt_thread_holds_lock_until_thread_exits(self) -> None:
        sched = CPUWorkScheduler()
        started = threading.Event()
        release = threading.Event()
        events: list[str] = []

        def _blocking_whisper() -> str:
            started.set()
            events.append("thread_start")
            release.wait(timeout=2.0)
            events.append("thread_end")
            return "ok"

        async def _run() -> None:
            ptt = asyncio.create_task(sched.run_ptt_thread(_blocking_whisper))
            # Wait until worker thread is genuinely executing
            await asyncio.to_thread(started.wait, 1.0)
            # Cancel the awaiting coroutine while the thread is still blocked
            ptt.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await ptt

            # Start a second CPU task — it MUST NOT run until thread_end fires
            async def _second_task() -> str:
                events.append("second_start")
                return "second"

            bg = asyncio.create_task(sched.run_background(_second_task()))
            await asyncio.sleep(0.05)
            self.assertNotIn(
                "second_start",
                events,
                "Second CPU task started while cancelled PTT thread was still running!",
            )
            release.set()
            res = await bg
            self.assertEqual(res, "second")

        asyncio.run(_run())
        self.assertLess(events.index("thread_end"), events.index("second_start"))
        sched.shutdown(wait=True)


if __name__ == "__main__":
    unittest.main()
