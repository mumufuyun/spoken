"""Fixed cloud preset for the personal Spoken build."""

from __future__ import annotations

from typing import Any

QWEN_BASE_URL = "wss://dashscope.aliyuncs.com/api-ws/v1/realtime"
QWEN_MODEL = "qwen3-asr-flash-realtime"
QWEN_CREDENTIAL_ID = "Spoken/asr/qwen"

AI_BASE_URL = "https://dashscope.aliyuncs.com/compatible-mode/v1"
AI_MODEL = "deepseek-v4-flash-0731"
AI_CREDENTIAL_ID = "Spoken/ai/openai-compatible"

_MODE_DEFAULTS = {
    "A": ("原样转写", 10),
    "B": ("日常聊天", 20),
    "C": ("工作沟通", 30),
    "D": ("正式材料", 40),
    "E": ("会议记录", 50),
    "F": ("内容分享", 60),
    "G": ("Agent 指令", 70),
}
_LEGACY_MODE_NAMES = {
    "A": {"直出", "直接输出", "直接注入", "原声直出"},
    "B": {"润色", "AI 润色", "润色优化"},
    "C": {"转 Prompt", "转Prompt"},
    "D": {"文档写作", "正式表达", "翻译英文"},
    "E": {"摘要", "会议纪要"},
    "F": {"英文翻译", "结构化纪要", "结构化整理", "内容结构化"},
    "G": {"AI 指令", "Prompt", "转 Prompt", "转Prompt"},
}


def apply_fixed_cloud_preset(config: dict[str, Any]) -> dict[str, Any]:
    """Apply non-editable endpoints/models while preserving local preferences."""
    asr = config.setdefault("asr", {})
    asr["provider"] = "qwen_realtime"
    asr["fallback_provider"] = "windows"
    asr["language"] = "zh"
    qwen = asr.setdefault("qwen_realtime", {})
    qwen.update({
        "base_url": QWEN_BASE_URL,
        "model": QWEN_MODEL,
        "credential_id": QWEN_CREDENTIAL_ID,
        "sample_rate": 16000,
        "server_vad": True,
        "vad_threshold": 0.2,
        "silence_duration_ms": 500,
    })

    ai = config.setdefault("ai", {})
    ai.update({
        "enabled": True,
        "base_url": AI_BASE_URL,
        "model": AI_MODEL,
        "credential_id": AI_CREDENTIAL_ID,
        "stream": True,
        "enable_thinking": False,
    })
    ai.setdefault("output_language", "original")
    return config


def apply_fixed_interaction_preset(config: dict[str, Any]) -> dict[str, Any]:
    """Keep toggle/Esc semantics fixed while allowing the record combo to vary."""
    hotkey = config.setdefault("hotkey", {})
    hotkey["record_mode"] = "toggle"
    hotkey["toggle_record"] = str(hotkey.get("toggle_record") or "alt+a").strip().lower()
    hotkey["switch_mode"] = ""
    hotkey["interrupt"] = "esc"
    return config


def apply_mode_defaults(config: dict[str, Any]) -> dict[str, Any]:
    """Fill missing mode metadata and upgrade only known legacy default names."""
    modes = config.setdefault("modes", {})
    for mode_id, (default_name, default_order) in _MODE_DEFAULTS.items():
        mode = modes.setdefault(mode_id, {})
        current_name = str(mode.get("name") or "").strip()
        if not current_name or current_name in _LEGACY_MODE_NAMES.get(mode_id, set()):
            mode["name"] = default_name
        mode.setdefault("enabled", True)
        mode.setdefault("order", default_order)
        mode.setdefault("prompt", "")
    return config
