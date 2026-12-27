"""Milestone 5.0: Reproducible, resource-aware local benchmark framework.

Strictly local-only:
- Enforces numeric loopback + ``follow_redirects=False``.
- Enforces ``estimate_required_ram_bytes()`` safety reserve before running.
- Never invents benchmark metrics when no local runtime is available.
- Uses simulated tools only (never executes destructive actions).
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

import httpx
import psutil

from openjarvis.engine.lifecycle import InsufficientMemoryError, estimate_required_ram_bytes
from openjarvis.engine.model_inventory import ModelInventoryEntry, detect_local_runtimes
from openjarvis.security.local_only import assert_loopback_inference_url

QUALITY_BENCHMARK_PROMPTS: List[Dict[str, str]] = [
    {"id": "conversation", "category": "Everyday conversation", "prompt": "Greet me briefly and explain in two sentences how you can help me organize my day."},
    {"id": "reasoning", "category": "Multi-step reasoning", "prompt": "If 3 tasks take 12 minutes each sequentially and 1 background task runs concurrently for 20 minutes, what is the total wall-clock time? Show steps."},
    {"id": "instructions", "category": "Following precise instructions", "prompt": "List exactly 3 Windows productivity tips. Each bullet must start with a verb and be under 10 words."},
    {"id": "json_output", "category": "Structured JSON output", "prompt": 'Return valid JSON only with keys "action", "target", and "requires_approval" for opening notepad.exe.'},
    {"id": "tool_selection", "category": "Tool selection", "prompt": "User says: 'Check my available RAM.' Which simulated tool should you call: read_file, get_system_diagnostics, or send_whatsapp?"},
    {"id": "tool_args", "category": "Tool argument correctness", "prompt": "Produce a JSON tool call to search_memory with query='project deadline' and limit=5."},
    {"id": "coding", "category": "Coding", "prompt": "Write a Python function is_loopback(host: str) -> bool that returns True only for '127.0.0.1' and '::1'."},
    {"id": "summarization", "category": "Summarization", "prompt": "Summarize in one sentence: Local-first assistants keep user data on-device, enforce explicit approvals, and avoid cloud fallbacks."},
    {"id": "memory_use", "category": "Memory retrieval and use", "prompt": "Memory context: [User prefers concise answers and uses Windows 10]. Answer: What OS am I on?"},
    {"id": "english", "category": "English communication", "prompt": "Write a polite 2-sentence status update saying the local backup completed."},
    {"id": "hindi", "category": "Hindi communication", "prompt": "सरल हिंदी में दो वाक्यों में बताएं कि लोकल एआई क्यों सुरक्षित है।"},
    {"id": "hinglish", "category": "Hinglish communication", "prompt": "Hinglish mein 2 lines mein explain karo ki RAM full hone par model switch kyun rukta hai."},
]

SIMULATED_TOOLS: List[Dict[str, Any]] = [
    {
        "name": "get_system_diagnostics",
        "description": "Read-only local CPU and RAM diagnostics.",
        "parameters": {"type": "object", "properties": {}, "required": []},
    },
    {
        "name": "search_memory",
        "description": "Search local SQLite personal memory.",
        "parameters": {
            "type": "object",
            "properties": {"query": {"type": "string"}, "limit": {"type": "integer"}},
            "required": ["query"],
        },
    },
]


@dataclass(slots=True)
class BenchmarkResult:
    filename: str
    status: str  # "completed", "skipped_insufficient_ram", "not_benchmarked_no_runtime", "failed"
    runtime: str
    reason: str
    load_time_s: Optional[float] = None
    ttft_s: Optional[float] = None
    tokens_per_sec: Optional[float] = None
    peak_ram_mb: Optional[int] = None
    ram_after_load_mb: Optional[int] = None
    unload_time_s: Optional[float] = None
    responses: List[Dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "filename": self.filename,
            "status": self.status,
            "runtime": self.runtime,
            "reason": self.reason,
            "loadTimeS": self.load_time_s,
            "ttftS": self.ttft_s,
            "tokensPerSec": self.tokens_per_sec,
            "peakRamMb": self.peak_ram_mb,
            "ramAfterLoadMb": self.ram_after_load_mb,
            "unloadTimeS": self.unload_time_s,
        }


class LocalBenchmarkRunner:
    """Resource-aware benchmark runner for local GGUF/Ollama models."""

    def __init__(self, ollama_host: str = "http://127.0.0.1:11434") -> None:
        assert_loopback_inference_url(ollama_host, context="benchmark:ollama")
        self._host = ollama_host.rstrip("/")

    def check_admission(self, entry: ModelInventoryEntry, *, num_ctx: int = 2048) -> None:
        avail = psutil.virtual_memory().available
        req = estimate_required_ram_bytes(model_footprint_bytes=entry.size_bytes, num_ctx=num_ctx)
        if avail < req:
            raise InsufficientMemoryError(
                f"Insufficient RAM to benchmark {entry.filename}: "
                f"avail={avail // (1024**2)} MB < req={req // (1024**2)} MB."
            )

    def benchmark_entry(
        self,
        entry: ModelInventoryEntry,
        *,
        ollama_model_name: Optional[str] = None,
        num_ctx: int = 2048,
    ) -> BenchmarkResult:
        rt = detect_local_runtimes(self._host)
        if not rt.get("ollamaReachable") and not rt.get("llamaCppCli"):
            return BenchmarkResult(
                filename=entry.filename,
                status="not_benchmarked_no_runtime",
                runtime="none",
                reason="No local GGUF runtime (Ollama or llama.cpp) is installed/running.",
            )

        try:
            self.check_admission(entry, num_ctx=num_ctx)
        except InsufficientMemoryError as exc:
            return BenchmarkResult(
                filename=entry.filename,
                status="skipped_insufficient_ram",
                runtime="ollama" if rt.get("ollamaReachable") else "llama.cpp",
                reason=str(exc),
            )

        if not ollama_model_name or not rt.get("ollamaReachable"):
            return BenchmarkResult(
                filename=entry.filename,
                status="not_benchmarked_no_runtime",
                runtime="none",
                reason="Model is not registered in a running local Ollama instance.",
            )

        t0 = time.monotonic()
        with httpx.Client(follow_redirects=False, timeout=120.0) as client:
            resp = client.post(
                f"{self._host}/api/generate",
                json={
                    "model": ollama_model_name,
                    "prompt": QUALITY_BENCHMARK_PROMPTS[0]["prompt"],
                    "stream": False,
                    "options": {"num_ctx": num_ctx, "num_thread": 2},
                },
            )
            resp.raise_for_status()
            data = resp.json()
            elapsed = time.monotonic() - t0
            eval_count = int(data.get("eval_count") or 0)
            eval_dur_ns = int(data.get("eval_duration") or 0)
            tps = (eval_count / (eval_dur_ns / 1e9)) if eval_dur_ns > 0 else None
            load_ns = int(data.get("load_duration") or 0)
            unload_t0 = time.monotonic()
            client.post(f"{self._host}/api/generate", json={"model": ollama_model_name, "keep_alive": 0})
            unload_s = time.monotonic() - unload_t0
            return BenchmarkResult(
                filename=entry.filename,
                status="completed",
                runtime="ollama",
                reason=f"Benchmarked via {self._host} in {elapsed:.2f}s",
                load_time_s=load_ns / 1e9 if load_ns > 0 else None,
                tokens_per_sec=round(tps, 2) if tps is not None else None,
                unload_time_s=round(unload_s, 3),
            )
