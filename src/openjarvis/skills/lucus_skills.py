"""Milestone 1 (Phase 4): LUCUS Skill & Plugin Registry with isolation policy.

Separates trusted built-in skills from untrusted third-party skills.
Third-party skills default to disabled and cannot execute in the main process
without explicit isolation and permission approval.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List


class SkillSecurityError(PermissionError):
    """Raised when attempting an unauthorized or unsafe skill operation."""


@dataclass(slots=True)
class SkillManifest:
    name: str
    description: str
    version: str = "1.0.0"
    category: str = "utility"
    author: str = "LUCUS"
    trusted_builtin: bool = True
    required_permissions: List[str] = field(default_factory=list)
    enabled: bool = False


class SkillManager:
    """Registry managing skill discovery, enable/disable, and trust boundaries."""

    def __init__(self) -> None:
        self._skills: Dict[str, SkillManifest] = {}
        self._register_builtins()

    def _register_builtins(self) -> None:
        builtins = [
            SkillManifest("system_info", "Local CPU/RAM/OS diagnostics", category="system_info", enabled=True),
            SkillManifest("desktop_automation", "Approval-gated PC control", category="desktop_automation", required_permissions=["pc_control"]),
            SkillManifest("file_management", "Scoped local file operations", category="file_management", required_permissions=["file_access"]),
            SkillManifest("local_ai_utilities", "Local Ollama lifecycle & memory", category="local_ai", enabled=True),
            SkillManifest("search", "Opt-in web search", category="search", required_permissions=["allow_web_search"]),
            SkillManifest("messaging", "Opt-in messaging channels", category="messaging", required_permissions=["allow_messaging"]),
            SkillManifest("browser_automation", "Opt-in Playwright browser", category="browser", required_permissions=["allow_browser_automation"]),
        ]
        for s in builtins:
            self._skills[s.name] = s

    def register(self, manifest: SkillManifest) -> None:
        if not manifest.trusted_builtin:
            manifest.enabled = False  # Third-party skills always start disabled
        self._skills[manifest.name] = manifest

    def list_all(self) -> List[SkillManifest]:
        return list(self._skills.values())

    def set_enabled(self, name: str, enabled: bool) -> SkillManifest:
        if name not in self._skills:
            raise KeyError(f"Unknown skill: {name}")
        skill = self._skills[name]
        if enabled and not skill.trusted_builtin:
            raise SkillSecurityError(
                f"Third-party skill '{name}' cannot be enabled in the main process."
            )
        skill.enabled = enabled
        return skill
