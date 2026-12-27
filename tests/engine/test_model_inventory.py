"""Milestone 5.0: Unit, metadata, resource admission, and inventory endpoint tests."""

from __future__ import annotations

import os
import struct
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from openjarvis.engine.benchmark import LocalBenchmarkRunner
from openjarvis.engine.lifecycle import InsufficientMemoryError
from openjarvis.engine.model_inventory import (
    ModelInventoryEntry,
    inspect_gguf_metadata,
    scan_model_directory,
)
from openjarvis.server import lucus_router as lr


def _write_minimal_gguf(path: Path, kv_pairs: dict) -> None:
    def _pack_str(s: str) -> bytes:
        b = s.encode("utf-8")
        return struct.pack("<Q", len(b)) + b

    buf = bytearray()
    buf += b"GGUF"
    buf += struct.pack("<I", 3)  # version 3
    buf += struct.pack("<Q", 0)  # tensor_count
    buf += struct.pack("<Q", len(kv_pairs))  # kv_count
    for k, (vtype, val) in kv_pairs.items():
        buf += _pack_str(k)
        buf += struct.pack("<I", vtype)
        if vtype == 8:  # string
            buf += _pack_str(val)
        elif vtype == 4:  # uint32
            buf += struct.pack("<I", val)
    path.write_bytes(bytes(buf))


class TestModelInventoryAndBenchmark(unittest.TestCase):
    def test_gguf_metadata_parser_and_classification(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            p_llm = Path(tmp) / "Qwen3-1.7B-Q4_K_M.gguf"
            _write_minimal_gguf(
                p_llm,
                {
                    "general.architecture": (8, "qwen3"),
                    "general.name": (8, "Qwen3-1.7B"),
                    "general.file_type": (4, 15),
                    "qwen3.context_length": (4, 40960),
                    "tokenizer.chat_template": (8, "{% for m in messages %}{% endfor %}"),
                },
            )
            p_mm = Path(tmp) / "mmproj-Qwen2.5-VL-3B-Instruct-Q8_0.gguf"
            _write_minimal_gguf(
                p_mm,
                {
                    "general.architecture": (8, "clip"),
                    "general.name": (8, "Qwen2.5-VL"),
                    "general.file_type": (4, 7),
                },
            )
            meta = inspect_gguf_metadata(p_llm)
            self.assertEqual(meta["general.architecture"], "qwen3")
            self.assertEqual(meta["qwen3.context_length"], 40960)
            self.assertTrue(meta["has_chat_template"])

            entries = scan_model_directory(
                Path(tmp),
                runtimes={"ollamaExe": None, "ollamaReachable": False, "llamaCppCli": None},
            )
            by_name = {e.filename: e for e in entries}
            self.assertEqual(by_name["Qwen3-1.7B-Q4_K_M.gguf"].category, "Instruction-tuned LLM")
            self.assertEqual(by_name["Qwen3-1.7B-Q4_K_M.gguf"].quantization, "Q4_K_M")
            self.assertEqual(by_name["mmproj-Qwen2.5-VL-3B-Instruct-Q8_0.gguf"].category, "Multimodal projector")
            self.assertEqual(by_name["Qwen3-1.7B-Q4_K_M.gguf"].runtime_compatibility, "Requires unavailable runtime")

    def test_benchmark_runner_respects_ram_and_missing_runtime(self) -> None:
        entry = ModelInventoryEntry(
            filename="phi-4-mini-instruct-q4_k_m.gguf",
            full_path=r"A:\L\Models\phi-4-mini-instruct-q4_k_m.gguf",
            size_bytes=2_491_874_624,
            size_gib=2.32,
            family="Phi-4",
            parameter_count="mini",
            quantization="Q4_K_M",
            architecture="phi3",
            context_length=131072,
            vocab_size=200064,
            tokenizer_model="gpt2",
            has_chat_template=True,
            category="Instruction-tuned LLM",
            intended_use="General LLM",
            metadata_status="ok",
            runtime_compatibility="Requires unavailable runtime",
        )
        runner = LocalBenchmarkRunner()
        with patch("openjarvis.engine.benchmark.psutil.virtual_memory") as vm_mock:
            vm_mock.return_value.available = 512 * 1024 * 1024
            vm_mock.return_value.total = 16 * 1024**3
            with self.assertRaises(InsufficientMemoryError):
                runner.check_admission(entry)

        with patch(
            "openjarvis.engine.benchmark.detect_local_runtimes",
            return_value={"ollamaExe": None, "ollamaReachable": False, "llamaCppCli": None},
        ):
            res = runner.benchmark_entry(entry)
            self.assertEqual(res.status, "not_benchmarked_no_runtime")

    def test_read_only_inventory_endpoint(self) -> None:
        app = FastAPI()
        app.include_router(lr.lucus_router)
        client = TestClient(app)
        with tempfile.TemporaryDirectory() as tmp:
            p_emb = Path(tmp) / "qwen3-embedding-0.6b-q8_0.gguf"
            _write_minimal_gguf(
                p_emb,
                {"general.architecture": (8, "qwen3"), "general.name": (8, "Qwen3-Embedding")},
            )
            with patch.dict(os.environ, {"LUCUS_MODELS_DIR": tmp}):
                resp = client.get("/v1/lucus/models/inventory")
            self.assertEqual(resp.status_code, 200)
            data = resp.json()
            self.assertTrue(data["exists"])
            self.assertEqual(data["recommendedPrimary"], "Qwen3-1.7B-Q4_K_M.gguf")
            self.assertEqual(data["recommendationStatus"], "selected")
            self.assertEqual(data["models"][0]["category"], "Embedding model")
