"""Centralized local-only AI security guard for LUCUS.

Enforces the immutable local-only inference invariant:
- Cloud AI inference is permanently blocked regardless of config, env vars, or API keys.
- Local inference accepts only numeric loopback IP literals (``127.0.0.1`` and ``::1``).
- Remote endpoints, hostnames, DNS names, and unspecified addresses are rejected.
- Optional internet-capable features use independent permission flags (default ``False``).
"""

from __future__ import annotations

import ipaddress
import logging
from typing import Any, Final
from urllib.parse import urlsplit

logger = logging.getLogger(__name__)

# Immutable invariant — agents, tools, plugins, and config cannot disable this.
LOCAL_ONLY_INFERENCE: Final[bool] = True

# Engines permanently blocked under local-only inference.
BLOCKED_CLOUD_ENGINES: Final[frozenset[str]] = frozenset(
    {
        "cloud",
        "litellm",
        "openai",
        "anthropic",
        "google",
        "openrouter",
        "minimax",
        "atlascloud",
        "deepseek",
    }
)

# Speech backends permitted locally.
ALLOWED_LOCAL_SPEECH_BACKENDS: Final[frozenset[str]] = frozenset(
    {
        "faster-whisper",
        "kokoro",
    }
)

# Exact numeric loopback IP literals allowed for local inference transport.
_ALLOWED_LOOPBACK_IPS: Final[frozenset[str]] = frozenset({"127.0.0.1", "::1"})


class LocalOnlyViolationError(PermissionError):
    """Raised when an operation violates LUCUS local-only security policy."""

    def __init__(self, message: str, *, category: str = "local_only") -> None:
        self.category = category
        super().__init__(message)


def is_numeric_loopback_url(endpoint: object) -> bool:
    """Return True iff ``endpoint`` specifies a literal ``127.0.0.1`` or ``::1`` host.

    Does NOT perform DNS resolution, does NOT accept hostnames like ``localhost``,
    and does NOT accept unspecified addresses (``0.0.0.0``, ``::``).
    """
    if not isinstance(endpoint, str) or not endpoint:
        return False
    if any(c.isspace() or ord(c) < 32 or ord(c) == 127 for c in endpoint):
        return False
    try:
        parsed = urlsplit(endpoint if "://" in endpoint else f"http://{endpoint}")
        if parsed.scheme not in ("http", "https", "ws", "wss"):
            return False
        hostname = parsed.hostname
        _ = parsed.port  # validate port range
        if not hostname:
            return False
        addr = ipaddress.ip_address(hostname)
        if isinstance(addr, ipaddress.IPv6Address) and addr.ipv4_mapped:
            addr = addr.ipv4_mapped
        return str(addr) in _ALLOWED_LOOPBACK_IPS
    except ValueError:
        return False


def assert_loopback_inference_url(endpoint: object, *, context: str = "inference") -> None:
    """Fail closed unless ``endpoint`` is a numeric loopback URL."""
    if not is_numeric_loopback_url(endpoint):
        logger.warning(
            "LocalOnlyGuard blocked non-loopback %s endpoint: %r",
            context,
            endpoint,
        )
        raise LocalOnlyViolationError(
            f"Blocked non-loopback {context} endpoint under local-only policy. "
            "Only numeric loopback addresses (127.0.0.1, ::1) are permitted.",
            category="non_loopback_endpoint",
        )


def assert_engine_allowed(engine_key: str, *, endpoint: str | None = None) -> None:
    """Fail closed if ``engine_key`` is a cloud backend or uses a non-loopback host."""
    key = (engine_key or "").strip().lower()
    if key in BLOCKED_CLOUD_ENGINES:
        logger.warning("LocalOnlyGuard blocked cloud engine: %s", key)
        raise LocalOnlyViolationError(
            f"Cloud inference engine '{key}' is permanently blocked under LUCUS local-only policy.",
            category="cloud_engine",
        )
    if endpoint is not None:
        assert_loopback_inference_url(endpoint, context=f"engine:{key}")


def assert_cloud_router_disabled() -> None:
    """Unconditionally block the direct HTTP cloud router."""
    logger.warning("LocalOnlyGuard blocked direct cloud_router.py invocation.")
    raise LocalOnlyViolationError(
        "Direct cloud API routing (cloud_router.py) is permanently blocked under "
        "LUCUS local-only policy. API keys in environment or cloud-keys.env are ignored.",
        category="cloud_router",
    )


def assert_speech_backend_allowed(backend_id: str) -> None:
    """Allow only local speech backends (``faster-whisper``, ``kokoro``)."""
    bid = (backend_id or "").strip().lower()
    if bid and bid not in ALLOWED_LOCAL_SPEECH_BACKENDS:
        logger.warning("LocalOnlyGuard blocked non-local speech backend: %s", bid)
        raise LocalOnlyViolationError(
            f"Speech backend '{bid}' is blocked under LUCUS local-only policy. "
            f"Allowed local backends: {sorted(ALLOWED_LOCAL_SPEECH_BACKENDS)}.",
            category="cloud_speech",
        )


def assert_permission(config: Any, flag_name: str, *, context: str = "") -> None:
    """Enforce an independent optional permission flag (default ``False``).

    One permission never implicitly grants another.
    """
    sec = getattr(config, "security", None) if config is not None else None
    allowed = bool(getattr(sec, flag_name, False)) if sec is not None else False
    if not allowed:
        target = f" ({context})" if context else ""
        logger.warning(
            "LocalOnlyGuard denied permission '%s'%s.",
            flag_name,
            target,
        )
        raise LocalOnlyViolationError(
            f"Permission '{flag_name}' is disabled{target}. "
            "Enable it explicitly to allow this feature.",
            category=f"permission:{flag_name}",
        )
