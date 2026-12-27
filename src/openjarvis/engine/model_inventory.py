"""Milestone 5.0: Pure-Python GGUF metadata inspector, model inventory, and runtime check.

Strictly read-only on model files:
- Never modifies, downloads, or deletes model files.
- Never calls cloud inference or external URLs.
- Uses numeric loopback + ``follow_redirects=False`` when probing local Ollama.
"""

from __future__ import annotations

import os
import shutil
import struct
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, BinaryIO, Dict, List, Optional, Tuple

import httpx
import psutil

from openjarvis.engine.lifecycle import estimate_required_ram_bytes
from openjarvis.security.local_only import assert_loopback_inference_url

GGUF_MAGIC = b"GGUF"

# GGUF metadata value types
_GGUF_TYPE_UINT8 = 0
_GGUF_TYPE_INT8 = 1
_GGUF_TYPE_UINT16 = 2
_GGUF_TYPE_INT16 = 3
_GGUF_TYPE_UINT32 = 4
_GGUF_TYPE_INT32 = 5
_GGUF_TYPE_FLOAT32 = 6
_GGUF_TYPE_BOOL = 7
_GGUF_TYPE_STRING = 8
_GGUF_TYPE_ARRAY = 9
_GGUF_TYPE_UINT64 = 10
_GGUF_TYPE_INT64 = 11
_GGUF_TYPE_FLOAT64 = 12

_SCALAR_FORMATS: Dict[int, Tuple[str, int]] = {
    _GGUF_TYPE_UINT8: ("<B", 1),
    _GGUF_TYPE_INT8: ("<b", 1),
    _GGUF_TYPE_UINT16: ("<H", 2),
    _GGUF_TYPE_INT16: ("<h", 2),
    _GGUF_TYPE_UINT32: ("<I", 4),
    _GGUF_TYPE_INT32: ("<i", 4),
    _GGUF_TYPE_FLOAT32: ("<f", 4),
    _GGUF_TYPE_BOOL: ("<?", 1),
    _GGUF_TYPE_UINT64: ("<Q", 8),
    _GGUF_TYPE_INT64: ("<q", 8),
    _GGUF_TYPE_FLOAT64: ("<d", 8),
}

# Common GGUF general.file_type enum values
_FILE_TYPE_MAP: Dict[int, str] = {
    0: "ALL_F32",
    1: "MOSTLY_F16",
    2: "MOSTLY_Q4_0",
    3: "MOSTLY_Q4_1",
    7: "MOSTLY_Q8_0",
    8: "MOSTLY_Q5_0",
    9: "MOSTLY_Q5_1",
    10: "MOSTLY_Q2_K",
    11: "MOSTLY_Q3_K_S",
    12: "MOSTLY_Q3_K_M",
    13: "MOSTLY_Q3_K_L",
    14: "MOSTLY_Q4_K_S",
    15: "MOSTLY_Q4_K_M",
    16: "MOSTLY_Q5_K_S",
    17: "MOSTLY_Q5_K_M",
    18: "MOSTLY_Q6_K",
    19: "MOSTLY_IQ2_XXS",
    20: "MOSTLY_IQ2_XS",
    21: "MOSTLY_Q2_K_S",
    22: "MOSTLY_IQ3_XS",
    23: "MOSTLY_IQ3_XXS",
    24: "MOSTLY_IQ1_S",
    25: "MOSTLY_IQ4_NL",
    26: "MOSTLY_IQ3_S",
    27: "MOSTLY_IQ3_M",
    28: "MOSTLY_IQ2_S",
    29: "MOSTLY_IQ2_M",
    30: "MOSTLY_IQ4_XS",
    31: "MOSTLY_IQ1_M",
    32: "MOSTLY_BF16",
}


def _read_exact(f: BinaryIO, n: int) -> bytes:
    buf = f.read(n)
    if len(buf) != n:
        raise EOFError(f"Unexpected EOF reading {n} bytes (got {len(buf)}).")
    return buf


def _read_gguf_string(f: BinaryIO) -> str:
    (length,) = struct.unpack("<Q", _read_exact(f, 8))
    if length > 16 * 1024 * 1024:
        raise ValueError(f"Unreasonable GGUF string length: {length}")
    raw = _read_exact(f, length)
    return raw.decode("utf-8", errors="replace")


def _skip_gguf_value(f: BinaryIO, vtype: int) -> None:
    if vtype in _SCALAR_FORMATS:
        f.seek(_SCALAR_FORMATS[vtype][1], os.SEEK_CUR)
        return
    if vtype == _GGUF_TYPE_STRING:
        (length,) = struct.unpack("<Q", _read_exact(f, 8))
        f.seek(length, os.SEEK_CUR)
        return
    if vtype == _GGUF_TYPE_ARRAY:
        elem_type, count = struct.unpack("<IQ", _read_exact(f, 12))
        if elem_type in _SCALAR_FORMATS:
            f.seek(_SCALAR_FORMATS[elem_type][1] * count, os.SEEK_CUR)
            return
        for _ in range(count):
            _skip_gguf_value(f, elem_type)
        return
    raise ValueError(f"Unsupported GGUF value type: {vtype}")


def _read_gguf_value(f: BinaryIO, vtype: int, *, skip_large_arrays: bool = True) -> Any:
    if vtype in _SCALAR_FORMATS:
        fmt, size = _SCALAR_FORMATS[vtype]
        return struct.unpack(fmt, _read_exact(f, size))[0]
    if vtype == _GGUF_TYPE_STRING:
        return _read_gguf_string(f)
    if vtype == _GGUF_TYPE_ARRAY:
        elem_type, count = struct.unpack("<IQ", _read_exact(f, 12))
        if skip_large_arrays and count > 64:
            if elem_type in _SCALAR_FORMATS:
                f.seek(_SCALAR_FORMATS[elem_type][1] * count, os.SEEK_CUR)
            else:
                for _ in range(count):
                    _skip_gguf_value(f, elem_type)
            return f"<array len={count} type={elem_type}>"
        return [_read_gguf_value(f, elem_type, skip_large_arrays=skip_large_arrays) for _ in range(count)]
    raise ValueError(f"Unsupported GGUF value type: {vtype}")


def inspect_gguf_metadata(path: Path) -> Dict[str, Any]:
    """Read GGUF header and key metadata fields without loading tensor weights."""
    with path.open("rb") as f:
        magic = _read_exact(f, 4)
        if magic != GGUF_MAGIC:
            raise ValueError(f"Not a valid GGUF file (magic={magic!r}).")
        (version,) = struct.unpack("<I", _read_exact(f, 4))
        if version not in (2, 3):
            raise ValueError(f"Unsupported GGUF version: {version}")
        tensor_count, kv_count = struct.unpack("<QQ", _read_exact(f, 16))
        meta: Dict[str, Any] = {
            "gguf_version": version,
            "tensor_count": tensor_count,
            "kv_count": kv_count,
        }
        for _ in range(kv_count):
            key = _read_gguf_string(f)
            (vtype,) = struct.unpack("<I", _read_exact(f, 4))
            # Skip huge token arrays quickly while recording their length
            if key in {"tokenizer.ggml.tokens", "tokenizer.ggml.scores", "tokenizer.ggml.token_type", "tokenizer.ggml.merges"}:
                if vtype == _GGUF_TYPE_ARRAY:
                    elem_type, count = struct.unpack("<IQ", _read_exact(f, 12))
                    if elem_type in _SCALAR_FORMATS:
                        f.seek(_SCALAR_FORMATS[elem_type][1] * count, os.SEEK_CUR)
                    else:
                        for _ in range(count):
                            _skip_gguf_value(f, elem_type)
                    meta[f"{key}.count"] = count
                    continue
            val = _read_gguf_value(f, vtype)
            if key == "tokenizer.chat_template":
                meta["has_chat_template"] = bool(val)
                meta["chat_template_len"] = len(val) if isinstance(val, str) else 0
            else:
                meta[key] = val
        return meta


@dataclass(slots=True)
class ModelInventoryEntry:
    filename: str
    full_path: str
    size_bytes: int
    size_gib: float
    family: str
    parameter_count: Optional[str]
    quantization: str
    architecture: str
    context_length: Optional[int]
    vocab_size: Optional[int]
    tokenizer_model: Optional[str]
    has_chat_template: bool
    category: str
    intended_use: str
    metadata_status: str
    runtime_compatibility: str
    benchmarked: bool = False
    compatibility_notes: str = ""
    raw_metadata_summary: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "filename": self.filename,
            "fullPath": self.full_path,
            "sizeBytes": self.size_bytes,
            "sizeGib": round(self.size_gib, 3),
            "family": self.family,
            "parameterCount": self.parameter_count,
            "quantization": self.quantization,
            "architecture": self.architecture,
            "contextLength": self.context_length,
            "vocabSize": self.vocab_size,
            "tokenizerModel": self.tokenizer_model,
            "hasChatTemplate": self.has_chat_template,
            "category": self.category,
            "intendedUse": self.intended_use,
            "metadataStatus": self.metadata_status,
            "runtimeCompatibility": self.runtime_compatibility,
            "benchmarked": self.benchmarked,
            "compatibilityNotes": self.compatibility_notes,
        }


def detect_local_runtimes(ollama_host: str = "http://127.0.0.1:11434") -> Dict[str, Any]:
    """Detect locally installed inference runtimes without downloading anything."""
    assert_loopback_inference_url(ollama_host, context="inventory:ollama")
    ollama_exe = shutil.which("ollama")
    llama_cli = shutil.which("llama-cli") or shutil.which("llama-server")
    ollama_reachable = False
    ollama_models: List[str] = []
    try:
        with httpx.Client(follow_redirects=False, timeout=1.0) as client:
            resp = client.get(f"{ollama_host.rstrip('/')}/api/tags")
            if resp.status_code == 200:
                ollama_reachable = True
                ollama_models = [m.get("name", "") for m in (resp.json().get("models") or [])]
    except Exception:
        pass
    return {
        "ollamaExe": ollama_exe,
        "ollamaReachable": ollama_reachable,
        "ollamaModels": ollama_models,
        "llamaCppCli": llama_cli,
    }


def _classify_model(filename: str, meta: Dict[str, Any]) -> Tuple[str, str]:
    low = filename.lower()
    arch = str(meta.get("general.architecture", "")).lower()
    name = str(meta.get("general.name", "")).lower()

    if low.startswith("mmproj-") or arch == "clip":
        if "asr" in low or meta.get("clip.has_audio_encoder"):
            return "Multimodal projector", "Audio/speech encoder projector (mmproj) paired with Qwen3-ASR"
        return "Multimodal projector", "Vision encoder projector (mmproj) required alongside a VLM"
    if "asr" in low:
        return "Speech recognition model", "Automatic speech recognition (ASR) model"
    if "embedding" in low or "embed" in name:
        return "Embedding model", "Text embedding model for semantic/vector retrieval"
    if "vl" in low or "minicpm-v" in low or "vision" in low:
        return "Vision-language model", "Multimodal vision-language model (requires matching mmproj)"
    if "coder" in low:
        return "Coding model", "Instruction-tuned code generation & debugging LLM"
    if "math" in low:
        return "Reasoning model", "Specialized mathematical reasoning LLM"
    if "tools" in low:
        return "Tool-calling model", "Lightweight tool-calling / function-routing LLM"
    if "instruct" in low or meta.get("has_chat_template"):
        return "Instruction-tuned LLM", "General instruction-following & conversational LLM"
    return "General-purpose LLM", "General-purpose local language model"


def _infer_quantization(filename: str, meta: Dict[str, Any]) -> str:
    ft = meta.get("general.file_type")
    if isinstance(ft, int) and ft in _FILE_TYPE_MAP:
        return _FILE_TYPE_MAP[ft].replace("MOSTLY_", "")
    low = filename.lower()
    for q in ("q4_k_m", "q4_k_s", "q8_0", "f16", "q5_k_m", "q6_k", "q3_k_m"):
        if q in low:
            return q.upper()
    return "unknown"


def _infer_param_count(filename: str, meta: Dict[str, Any]) -> Optional[str]:
    raw_p = meta.get("general.parameter_count")
    if isinstance(raw_p, int) and raw_p > 0:
        return f"{raw_p / 1e9:.2f}B"
    size_label = meta.get("general.size_label")
    if isinstance(size_label, str) and size_label.strip():
        return size_label.strip()
    low = filename.lower()
    for token in ("0.6b", "1.5b", "1.7b", "1b", "3b", "3.8b", "4b"):
        if token in low:
            return token.upper()
    return None


def scan_model_directory(
    directory: Path,
    *,
    runtimes: Optional[Dict[str, Any]] = None,
) -> List[ModelInventoryEntry]:
    """Recursively scan ``directory`` for GGUF and relevant local model files."""
    if not directory.exists() or not directory.is_dir():
        raise FileNotFoundError(f"Model directory not found: {directory}")

    rt = runtimes if runtimes is not None else detect_local_runtimes()
    has_gguf_runtime = bool(rt.get("ollamaReachable") or rt.get("ollamaExe") or rt.get("llamaCppCli"))

    entries: List[ModelInventoryEntry] = []
    for path in sorted(directory.rglob("*")):
        if not path.is_file():
            continue
        size_bytes = path.stat().st_size
        size_gib = size_bytes / (1024**3)
        if path.suffix.lower() != ".gguf":
            continue
        try:
            meta = inspect_gguf_metadata(path)
            status = "ok"
        except Exception as exc:
            meta = {}
            status = f"error: {exc}"

        arch = str(meta.get("general.architecture", "unknown"))
        family = str(meta.get("general.basename") or meta.get("general.name") or arch)
        ctx = meta.get(f"{arch}.context_length")
        vocab = meta.get("tokenizer.ggml.tokens.count")
        tok_model = meta.get("tokenizer.ggml.model")
        has_tmpl = bool(meta.get("has_chat_template", False))
        category, intended_use = _classify_model(path.name, meta)
        quant = _infer_quantization(path.name, meta)
        params = _infer_param_count(path.name, meta)

        # Compatibility assessment
        avail_bytes = psutil.virtual_memory().available
        req_bytes = estimate_required_ram_bytes(model_footprint_bytes=size_bytes, num_ctx=2048)
        if status != "ok":
            compat = "Unsupported"
            notes = f"Metadata inspection failed: {status}"
        elif not has_gguf_runtime:
            compat = "Requires unavailable runtime"
            notes = "No local GGUF runtime (Ollama or llama.cpp) is installed/running on this host."
        elif avail_bytes < req_bytes:
            compat = "Compatible with limitations"
            notes = f"Available RAM ({avail_bytes // (1024**2)} MB) below conservative admission ({req_bytes // (1024**2)} MB)."
        else:
            compat = "Compatible"
            notes = "GGUF metadata valid and fits available RAM."

        entries.append(
            ModelInventoryEntry(
                filename=path.name,
                full_path=str(path),
                size_bytes=size_bytes,
                size_gib=size_gib,
                family=family,
                parameter_count=params,
                quantization=quant,
                architecture=arch,
                context_length=int(ctx) if isinstance(ctx, int) else None,
                vocab_size=int(vocab) if isinstance(vocab, int) else None,
                tokenizer_model=str(tok_model) if tok_model else None,
                has_chat_template=has_tmpl,
                category=category,
                intended_use=intended_use,
                metadata_status=status,
                runtime_compatibility=compat,
                benchmarked=False,
                compatibility_notes=notes,
                raw_metadata_summary={
                    k: v
                    for k, v in meta.items()
                    if k
                    in {
                        "gguf_version",
                        "tensor_count",
                        "kv_count",
                        "general.architecture",
                        "general.name",
                        "general.basename",
                        "general.size_label",
                        "general.file_type",
                        "clip.has_vision_encoder",
                        "clip.has_audio_encoder",
                    }
                },
            )
        )
    return entries
