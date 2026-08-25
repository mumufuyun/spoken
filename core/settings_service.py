"""Settings-center bridge and transactional hot-apply coordinator."""

from __future__ import annotations

import copy
import logging
import os
import platform
import sys
from pathlib import Path
from typing import Any, Callable, Optional
from urllib.parse import urlsplit, urlunsplit

from spoken.ai.client import AIClient
from spoken.asr.qwen_realtime import QwenRealtimeEngine
from spoken.ai.prompts import get_system_prompt
from spoken.config.credentials import CredentialStore
from spoken.config.presets import apply_fixed_cloud_preset, apply_fixed_interaction_preset, apply_mode_defaults
from spoken.config.settings import Settings, _validate_config, mask_sensitive

logger = logging.getLogger(__name__)


def _normalize_url(value: Any) -> str:
    """Normalize pasted URLs without silently changing host or path."""
    text = str(value or "").strip().translate(str.maketrans({"：": ":", "／": "/"}))
    parts = urlsplit(text)
    if parts.scheme:
        text = urlunsplit((parts.scheme.lower(), parts.netloc, parts.path, parts.query, parts.fragment))
    return text


class SettingsService:
    def __init__(
        self,
        settings: Settings,
        credentials: CredentialStore,
        *,
        apply_callback: Optional[Callable[[dict[str, Any]], None]] = None,
        status_callback: Optional[Callable[[], dict[str, Any]]] = None,
    ) -> None:
        self._settings = settings
        self._credentials = credentials
        self._apply_callback = apply_callback
        self._status_callback = status_callback

    def get_settings_snapshot(self) -> dict[str, Any]:
        # The settings editor needs the local background text back for editing;
        # diagnostics/log callers still use mask_sensitive's redacted default.
        config = mask_sensitive(
            self._settings.snapshot(), reveal_personal_context=True
        )
        config["mode_defaults"] = {
            mode: get_system_prompt(mode) for mode in ("B", "C", "D", "E", "F", "G")
        }
        for section, path in (("qwen", ("asr", "qwen_realtime")), ("ai", ("ai",))):
            node: Any = config
            for key in path:
                node = node.get(key, {}) if isinstance(node, dict) else {}
            credential_id = str(node.get("credential_id", "")) if isinstance(node, dict) else ""
            config.setdefault("credential_status", {})[section] = self._safe_has(credential_id)
        status = config.setdefault("credential_status", {})
        status["dashscope"] = bool(status.get("qwen") and status.get("ai"))
        config["runtime"] = self._status_callback() if self._status_callback else {}
        return config

    def validate_settings(self, draft: dict[str, Any]) -> dict[str, Any]:
        candidate = copy.deepcopy(draft)
        candidate.pop("mode_defaults", None)
        apply_fixed_cloud_preset(candidate)
        apply_fixed_interaction_preset(candidate)
        apply_mode_defaults(candidate)
        try:
            from spoken.hotkey.manager import normalize_record_hotkey
            candidate.setdefault("hotkey", {})["toggle_record"] = normalize_record_hotkey(
                candidate.get("hotkey", {}).get("toggle_record", "")
            )
        except ValueError as exc:
            hotkey_error = str(exc)
        else:
            hotkey_error = ""
        qwen = candidate.setdefault("asr", {}).setdefault("qwen_realtime", {})
        qwen["base_url"] = _normalize_url(qwen.get("base_url", ""))
        ai = candidate.setdefault("ai", {})
        ai["base_url"] = _normalize_url(ai.get("base_url", ""))
        errors = _validate_config(candidate)
        if hotkey_error:
            errors.append(hotkey_error)
        if candidate.get("asr", {}).get("provider") == "qwen_realtime":
            if urlsplit(str(qwen.get("base_url", ""))).scheme != "wss":
                errors.append("Qwen Base URL 必须以 wss:// 开头（请勿使用中文冒号）")
            if not str(qwen.get("model", "")).strip():
                errors.append("Qwen model 不能为空")
        if ai.get("enabled"):
            if urlsplit(str(ai.get("base_url", ""))).scheme not in {"https", "http"}:
                errors.append("AI Base URL 必须使用 http:// 或 https://")
            if not str(ai.get("model", "")).strip():
                errors.append("启用 AI 时 model 不能为空")
        personal = candidate.get("personal_context")
        if personal is None:
            personal = {"enabled": True, "text": ""}
            candidate["personal_context"] = personal
        elif not isinstance(personal, dict):
            personal = {"enabled": True, "text": ""}
            candidate["personal_context"] = personal
            errors.append("personal_context 必须为对象")
        context_text = personal.get("text", "")
        if isinstance(context_text, str):
            personal["text"] = context_text.strip()
        modes = candidate.get("modes", {})
        if not isinstance(modes, dict) or not modes.get("A", {}).get("enabled", True):
            errors.append("模式 A 必须启用")
        return {"ok": not errors, "errors": errors, "normalized": candidate}

    def test_asr(self, draft: dict[str, Any], transient_secret: str = "") -> dict[str, Any]:
        validation = self.validate_settings(draft)
        if not validation["ok"]:
            return {"ok": False, "error": validation["errors"][0]}
        asr = validation["normalized"].get("asr", {})
        if asr.get("provider") == "windows":
            try:
                from spoken.asr.factory import load_windows_engine
                engine = load_windows_engine(asr)
                if engine is None:
                    return {"ok": False, "error": "Windows Speech 不可用"}
                result = engine.health_check()
                engine.unload()
                return {"ok": True, "details": result}
            except Exception as exc:
                return {"ok": False, "error": str(exc)}
        qwen = asr.get("qwen_realtime", {})
        secret = transient_secret or self._credentials.get(str(qwen.get("credential_id", "")))
        if not secret:
            return {"ok": False, "error": "请先输入 Qwen API Key"}
        engine = QwenRealtimeEngine.from_config(asr, secret)
        try:
            engine.load()
            return engine.test_connection()
        finally:
            engine.unload()

    def test_ai(self, draft: dict[str, Any], transient_secret: str = "") -> dict[str, Any]:
        validation = self.validate_settings(draft)
        if not validation["ok"]:
            return {"ok": False, "error": validation["errors"][0]}
        ai = validation["normalized"].get("ai", {})
        secret = transient_secret or self._credentials.get(str(ai.get("credential_id", "")))
        if not secret:
            return {"ok": False, "error": "请先输入 AI API Key"}
        client = AIClient(
            base_url=str(ai.get("base_url", "https://api.openai.com/v1")),
            api_key=secret,
            model=str(ai.get("model", "")),
            timeout_sec=float(ai.get("timeout_sec", 20)),
            enable_thinking=bool(ai.get("enable_thinking", False)),
        )
        try:
            result = client.request("仅回复 OK", "连接测试", stream=False)
            return {"ok": bool(result.get("text")), "message": "连接成功"}
        except Exception as exc:
            return {"ok": False, "error": self._classify_api_error(exc)}
        finally:
            client.close()

    def save_and_apply(self, draft: dict[str, Any], changed_secrets: dict[str, str]) -> dict[str, Any]:
        validation = self.validate_settings(draft)
        if not validation["ok"]:
            return {"ok": False, "errors": validation["errors"]}
        candidate = validation["normalized"]
        ids = {
            "qwen": str(candidate.get("asr", {}).get("qwen_realtime", {}).get("credential_id", "")),
            "ai": str(candidate.get("ai", {}).get("credential_id", "")),
        }
        if changed_secrets.get("dashscope"):
            shared = str(changed_secrets["dashscope"])
            changed_secrets = {"qwen": shared, "ai": shared}
        old_config = self._settings.snapshot()
        old_secrets = {name: self._credentials.get(cid) for name, cid in ids.items() if cid}
        try:
            for name, secret in changed_secrets.items():
                credential_id = ids.get(name, "")
                if credential_id and secret:
                    self._credentials.set(credential_id, secret)
            if self._apply_callback:
                self._apply_callback(candidate)
            self._settings.replace_and_save(candidate)
            return {"ok": True}
        except Exception as exc:
            logger.exception("应用设置失败，正在回滚")
            for name, secret in old_secrets.items():
                credential_id = ids[name]
                if secret:
                    self._credentials.set(credential_id, secret)
                else:
                    self._credentials.delete(credential_id)
            try:
                if self._apply_callback:
                    self._apply_callback(old_config)
            except Exception:
                logger.exception("回滚运行时设置失败")
            return {"ok": False, "errors": [str(exc)]}

    def get_diagnostics(self) -> dict[str, Any]:
        return {
            "python": sys.version.split()[0],
            "platform": platform.platform(),
            "config_path": str(self._settings.user_config_path),
            "webview2": self._overlay_diagnostics(),
            "runtime": self._status_callback() if self._status_callback else {},
        }

    def export_sanitized_logs(self) -> dict[str, Any]:
        log_path = os.path.expandvars(str(self._settings.get("log", "file", default="")))
        return {"ok": bool(log_path and Path(log_path).exists()), "path": log_path}

    def _safe_has(self, credential_id: str) -> bool:
        try:
            return self._credentials.has(credential_id)
        except Exception:
            return False

    @staticmethod
    def _classify_api_error(exc: Exception) -> str:
        name = type(exc).__name__.lower()
        message = str(exc).lower()
        if "auth" in name or "401" in message or "403" in message:
            return "鉴权失败，请检查 API Key"
        if "notfound" in name or "404" in message:
            return "接口或模型不存在"
        if "rate" in name or "429" in message:
            return "请求被限流，请稍后再试"
        if "timeout" in name:
            return "连接超时"
        if "ssl" in message:
            return "TLS/证书错误"
        return f"连接失败: {type(exc).__name__}"

    @staticmethod
    def _overlay_diagnostics() -> dict[str, Any]:
        try:
            from spoken.overlay.diagnose import diagnose_overlay_environment
            return diagnose_overlay_environment()
        except Exception as exc:
            return {"ready": False, "summary": str(exc)}
