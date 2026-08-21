"""Configuration migration helpers for the credential-free v4 schema."""

from __future__ import annotations

import copy
from typing import Any

from .settings import _migrate_v4


def detect_config_version(config: dict[str, Any]) -> str:
    version = config.get("app", {}).get("config_version") if isinstance(config.get("app"), dict) else None
    if version == 4 or "provider" in config.get("asr", {}):
        return "v4"
    if "fallback_order" in config.get("asr", {}):
        return "v3"
    return "v2"


def migrate_to_v4(config: dict[str, Any]) -> dict[str, Any]:
    migrated, _ = _migrate_v4(config)
    asr = migrated.setdefault("asr", {})
    asr.setdefault("mode", "realtime")
    asr.setdefault("provider", "windows")
    asr.setdefault("fallback_provider", "windows")
    asr.setdefault("language", "zh")
    modes = migrated.setdefault("modes", {})
    names = {
        "A": "原声直出", "B": "日常聊天", "C": "工作沟通",
        "D": "AI 指令", "E": "文档写作", "F": "英文翻译",
    }
    for index, mode in enumerate("ABCDEF", start=1):
        entry = modes.setdefault(mode, {})
        entry.setdefault("name", names[mode])
        entry.setdefault("enabled", True)
        entry.setdefault("order", index * 10)
        entry.setdefault("prompt", "")
    modes["A"]["enabled"] = True
    migrated.setdefault("app", {})["config_version"] = 4
    return migrated


def migrate_if_needed(config: dict[str, Any]) -> dict[str, Any]:
    return migrate_to_v4(copy.deepcopy(config))


# Legacy import compatibility.  Both now produce v4.
def migrate_v2_to_v3(config: dict[str, Any]) -> dict[str, Any]:
    return migrate_to_v4(config)
