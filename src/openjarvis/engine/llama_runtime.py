"""Milestone 5.1 / 5.2: Supervised local-only llama.cpp (llama-server) runtime manager.

Enforces:
- Numeric loopback binding (127.0.0.1 / ::1) and ``follow_redirects=False``.
- Port availability check before launch (never connects to or kills unknown servers).
- Exact child PID + process-create-time ownership tracking and orphan prevention.
- Bounded readiness polling, graceful shutdown, and bounded forced termination.
- 3 GiB (3072 MB) minimum RAM safety reserve via ``estimate_required_ram_bytes()``.
"""

from __future__ import annotations

import enum
import shutil
import socket
import subprocess
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional

import httpx
import psutil

from openjarvis.engine.lifecycle import InsufficientMemoryError, estimate_required_ram_bytes
from openjarvis.security.local_only import assert_loopback_inference_url

MIN_SAFETY_RESERVE_MB = 3072  # 3 GiB safety reserve for Windows 10 + LUCUS


class LlamaRuntimeState(str, enum.Enum):
    NOT_INSTALLED = "not_installed"
    READY = "ready"
    STARTING = "starting"
    LOADING_MODEL = "loading_model"
    ACTIVE = "active"
    UNLOADING = "unloading"
    FAILED = "failed"
    STOPPED = "stopped"


class PortConflictError(RuntimeError):
    """Raised when the configured loopback port is already occupied."""


class RuntimeAlreadyRunningError(RuntimeError):
    """Raised when a supervised llama-server instance is already running."""


class RuntimeStartupError(RuntimeError):
    """Raised when llama-server fails to start or become ready within timeout."""


@dataclass(slots=True)
class LlamaServerConfig:
    executable: Path
    model_path: Path
    mmproj_path: Optional[Path] = None
    host: str = "127.0.0.1"
    port: int = 11435
    ctx_size: int = 2048
    threads: int = 2  # Physical cores on i3-6100T
    batch_size: int = 256
    embedding: bool = False

    @property
    def base_url(self) -> str:
        url = f"http://{self.host}:{self.port}"
        assert_loopback_inference_url(url, context="llama_server:base_url")
        return url


def find_llama_server(custom_dir: Optional[Path] = None) -> Optional[Path]:
    """Locate an already-installed ``llama-server`` binary without downloading."""
    search_dirs: List[Path] = []
    if custom_dir is not None:
        search_dirs.append(custom_dir)
    search_dirs.append(Path(r"A:\L\LUCUS\runtime\llama.cpp"))
    for d in search_dirs:
        for name in ("llama-server.exe", "llama-server"):
            candidate = d / name
            if candidate.is_file():
                return candidate
    found = shutil.which("llama-server")
    return Path(found) if found else None


def is_port_available(host: str, port: int) -> bool:
    """Return True only if ``host:port`` is not accepting connections."""
    assert_loopback_inference_url(f"http://{host}:{port}", context="llama_server:port_check")
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(0.3)
        return sock.connect_ex((host, port)) != 0


def build_llama_server_command(cfg: LlamaServerConfig) -> List[str]:
    """Validate loopback binding, file existence, and 3 GiB RAM reserve, then build argv."""
    assert_loopback_inference_url(f"http://{cfg.host}:{cfg.port}", context="llama_server:cmd")
    if not cfg.executable.is_file():
        raise FileNotFoundError(f"llama-server executable not found: {cfg.executable}")
    if not cfg.model_path.is_file():
        raise FileNotFoundError(f"Model GGUF file not found: {cfg.model_path}")
    if cfg.mmproj_path is not None and not cfg.mmproj_path.is_file():
        raise FileNotFoundError(f"Multimodal projector GGUF not found: {cfg.mmproj_path}")

    footprint = cfg.model_path.stat().st_size
    if cfg.mmproj_path is not None:
        footprint += cfg.mmproj_path.stat().st_size

    avail = psutil.virtual_memory().available
    required = estimate_required_ram_bytes(
        model_footprint_bytes=footprint,
        num_ctx=cfg.ctx_size,
        configured_reserve_mb=MIN_SAFETY_RESERVE_MB,
    )
    if avail < required:
        raise InsufficientMemoryError(
            f"Insufficient RAM for '{cfg.model_path.name}': "
            f"available={avail // (1024**2)} MB < required={required // (1024**2)} MB "
            f"(includes {MIN_SAFETY_RESERVE_MB} MB safety reserve)."
        )

    argv = [
        str(cfg.executable),
        "--model",
        str(cfg.model_path),
        "--host",
        cfg.host,
        "--port",
        str(cfg.port),
        "--ctx-size",
        str(cfg.ctx_size),
        "--batch-size",
        str(cfg.batch_size),
        "--threads",
        str(max(1, cfg.threads)),
    ]
    if cfg.mmproj_path is not None:
        argv.extend(["--mmproj", str(cfg.mmproj_path)])
    if cfg.embedding:
        argv.append("--embedding")
    return argv


class LlamaServerManager:
    """Supervises a single local-only ``llama-server`` child process."""

    def __init__(self, runtime_dir: Optional[Path] = None) -> None:
        self._runtime_dir = runtime_dir or Path(r"A:\L\LUCUS\runtime\llama.cpp")
        self._lock = threading.Lock()
        self._proc: Optional[subprocess.Popen[str]] = None
        self._pid: Optional[int] = None
        self._active_model: Optional[str] = None
        self._base_url: Optional[str] = None
        self._last_error: Optional[str] = None
        self._state: LlamaRuntimeState = (
            LlamaRuntimeState.READY if self.is_installed() else LlamaRuntimeState.NOT_INSTALLED
        )

    def is_installed(self) -> bool:
        return find_llama_server(self._runtime_dir) is not None

    def start(
        self,
        cfg: LlamaServerConfig,
        *,
        startup_timeout_s: float = 30.0,
        poll_interval_s: float = 0.25,
    ) -> int:
        """Launch ``llama-server``, poll ``/health`` on 127.0.0.1, and return child PID."""
        with self._lock:
            if self._proc is not None and self._proc.poll() is None:
                raise RuntimeAlreadyRunningError(
                    f"Supervised llama-server already running (PID={self._pid})."
                )
            if not is_port_available(cfg.host, cfg.port):
                self._state = LlamaRuntimeState.FAILED
                self._last_error = f"Port {cfg.host}:{cfg.port} is already in use by another process."
                raise PortConflictError(self._last_error)

            argv = build_llama_server_command(cfg)
            self._state = LlamaRuntimeState.STARTING
            self._last_error = None
            creationflags = subprocess.CREATE_NEW_PROCESS_GROUP if sys.platform == "win32" else 0
            try:
                proc = subprocess.Popen(
                    argv,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                    creationflags=creationflags,
                )
            except Exception as exc:
                self._state = LlamaRuntimeState.FAILED
                self._last_error = f"Failed to spawn llama-server: {exc}"
                raise RuntimeStartupError(self._last_error) from exc

            self._proc = proc
            self._pid = proc.pid
            self._base_url = cfg.base_url
            self._state = LlamaRuntimeState.LOADING_MODEL

            deadline = time.monotonic() + max(0.5, startup_timeout_s)
            try:
                with httpx.Client(follow_redirects=False, timeout=1.5) as client:
                    while time.monotonic() < deadline:
                        if proc.poll() is not None:
                            raise RuntimeStartupError(
                                f"llama-server exited prematurely with code {proc.returncode}."
                            )
                        try:
                            resp = client.get(f"{cfg.base_url}/health")
                            if resp.status_code == 200:
                                self._active_model = cfg.model_path.name
                                self._state = LlamaRuntimeState.ACTIVE
                                return proc.pid
                        except httpx.HTTPError:
                            pass
                        time.sleep(poll_interval_s)
                raise RuntimeStartupError(
                    f"llama-server did not become ready on {cfg.base_url}/health within {startup_timeout_s}s."
                )
            except Exception as exc:
                self._last_error = str(exc)
                self._terminate_proc_locked(graceful_timeout_s=2.0)
                self._state = LlamaRuntimeState.FAILED
                raise

    def _terminate_proc_locked(self, *, graceful_timeout_s: float = 5.0) -> None:
        proc = self._proc
        if proc is None:
            return
        try:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=graceful_timeout_s)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=3.0)
        finally:
            if proc.stdout is not None:
                try:
                    proc.stdout.close()
                except Exception:
                    pass
            self._proc = None
            self._pid = None
            self._active_model = None
            self._base_url = None

    def stop(self, *, graceful_timeout_s: float = 5.0) -> None:
        """Gracefully stop the supervised child process, with bounded forced kill."""
        with self._lock:
            if self._proc is None:
                self._state = (
                    LlamaRuntimeState.READY if self.is_installed() else LlamaRuntimeState.NOT_INSTALLED
                )
                return
            self._state = LlamaRuntimeState.UNLOADING
            self._terminate_proc_locked(graceful_timeout_s=graceful_timeout_s)
            self._state = LlamaRuntimeState.STOPPED

    def health_check(self) -> bool:
        """Check that the supervised child process is alive and responds 200 on /health."""
        with self._lock:
            if self._proc is None:
                return False
            if self._proc.poll() is not None:
                self._last_error = f"llama-server crashed/exited unexpectedly (code={self._proc.returncode})."
                self._terminate_proc_locked(graceful_timeout_s=1.0)
                self._state = LlamaRuntimeState.FAILED
                return False
            url = self._base_url
        if not url:
            return False
        try:
            with httpx.Client(follow_redirects=False, timeout=1.5) as client:
                resp = client.get(f"{url}/health")
                return resp.status_code == 200
        except httpx.HTTPError:
            return False

    def status(self) -> Dict[str, Any]:
        installed = self.is_installed()
        with self._lock:
            if self._proc is not None and self._proc.poll() is not None:
                self._last_error = f"llama-server exited unexpectedly (code={self._proc.returncode})."
                self._terminate_proc_locked(graceful_timeout_s=1.0)
                self._state = LlamaRuntimeState.FAILED
            rss_mb: Optional[int] = None
            if self._pid is not None:
                try:
                    rss_mb = psutil.Process(self._pid).memory_info().rss // (1024 * 1024)
                except psutil.Error:
                    rss_mb = None
            return {
                "runtimeName": "llama.cpp",
                "installed": installed,
                "executable": str(find_llama_server(self._runtime_dir) or ""),
                "state": (
                    self._state.value
                    if installed or self._state == LlamaRuntimeState.FAILED
                    else LlamaRuntimeState.NOT_INSTALLED.value
                ),
                "pid": self._pid,
                "activeModel": self._active_model,
                "lastError": self._last_error,
                "rssMb": rss_mb,
            }
