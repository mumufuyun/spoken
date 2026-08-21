"""Runtime ASR provider switching, fallback and cooldown policy."""

from __future__ import annotations

import logging
import threading
import time
from typing import Callable, Optional

from spoken.asr.engine import ASREngine, RealtimeASRCallbacks
from spoken.asr.factory import create_engine_by_provider
from spoken.config.credentials import CredentialStore

logger = logging.getLogger(__name__)


class ASRService:
    def __init__(
        self,
        config: dict,
        credentials: CredentialStore,
        *,
        on_fallback: Optional[Callable[[str], None]] = None,
    ) -> None:
        self._config = config
        self._credentials = credentials
        self._on_fallback = on_fallback
        self._engine: Optional[ASREngine] = None
        self._provider = ""
        self._lock = threading.RLock()
        self._cooldown_until = 0.0
        self._last_error = ""
        self._cancel_requested = threading.Event()

    @property
    def engine(self) -> Optional[ASREngine]:
        return self._engine

    @property
    def provider(self) -> str:
        return self._provider

    @property
    def is_loaded(self) -> bool:
        return bool(self._engine and self._engine.is_loaded)

    @property
    def is_recording(self) -> bool:
        return bool(self._engine and getattr(self._engine, "is_recording", False))

    def prepare_start(self) -> None:
        """Clear cancellation before a newly accepted recording session."""
        self._cancel_requested.clear()

    def load(self) -> ASREngine:
        requested = str(self._config.get("provider", "windows"))
        if requested == "qwen_realtime" and time.monotonic() < self._cooldown_until:
            requested = "windows"
        engine = self._create(requested)
        if engine is None and requested != "windows":
            self._mark_failure("Qwen 引擎初始化失败")
            engine = self._create("windows")
            requested = "windows"
        if engine is None:
            raise RuntimeError("没有可用的语音识别引擎")
        with self._lock:
            old, self._engine = self._engine, engine
            self._provider = requested
        if old and old is not engine:
            try:
                old.unload()
            except Exception:
                logger.debug("释放旧 ASR 引擎失败", exc_info=True)
        return engine

    def start(self, callbacks: Optional[RealtimeASRCallbacks] = None) -> None:
        with self._lock:
            engine = self._engine or self.load()
            provider = self._provider
        effective_callbacks = callbacks
        if provider == "qwen_realtime" and callbacks is not None:
            def on_error(message: str) -> None:
                self._mark_failure(message)
                callbacks.error(message)
            effective_callbacks = RealtimeASRCallbacks(
                partial=callbacks.partial,
                final_segment=callbacks.final_segment,
                completed=callbacks.completed,
                error=on_error,
            )
        try:
            engine.start(effective_callbacks)  # type: ignore[attr-defined]
        except Exception as exc:
            if self._cancel_requested.is_set():
                raise RuntimeError("ASR 启动已取消") from exc
            if provider != "qwen_realtime":
                raise
            self._mark_failure(f"Qwen 启动失败: {type(exc).__name__}")
            fallback = self._create("windows")
            if fallback is None:
                raise
            try:
                engine.unload()
            except Exception:
                pass
            with self._lock:
                self._engine = fallback
                self._provider = "windows"
            if self._on_fallback:
                self._on_fallback("Qwen 不可用，本次录音已降级到 Windows Speech")
            fallback.start(callbacks)  # type: ignore[attr-defined]
        if self._cancel_requested.is_set():
            with self._lock:
                current = self._engine
            if current is not None:
                current.cancel()
            raise RuntimeError("ASR 启动已取消")

    def stop(self) -> str:
        with self._lock:
            engine = self._engine
        return engine.stop() if engine is not None else ""  # type: ignore[attr-defined]

    def cancel(self) -> None:
        self._cancel_requested.set()
        with self._lock:
            engine = self._engine
        if engine is not None:
            engine.cancel()

    def unload(self) -> None:
        with self._lock:
            engine, self._engine = self._engine, None
            self._provider = ""
        if engine is not None:
            engine.unload()

    def apply_config(self, config: dict) -> ASREngine:
        """Prepare a replacement before publishing config; old engine survives failure."""
        requested = str(config.get("provider", "windows"))
        candidate = self._create(requested, config=config)
        if candidate is None:
            raise RuntimeError(f"无法加载 ASR provider: {requested}")
        with self._lock:
            old = self._engine
            self._config = config
            self._engine = candidate
            self._provider = requested
        if old:
            old.unload()
        return candidate

    def health_check(self) -> dict:
        with self._lock:
            engine = self._engine
        result = engine.health_check() if engine else {"loaded": False}
        result.update({
            "provider": self._provider,
            "requested_provider": self._config.get("provider", "windows"),
            "cooldown_remaining_sec": max(0, round(self._cooldown_until - time.monotonic())),
            "last_error": self._last_error or result.get("last_error", ""),
        })
        return result

    def _create(self, provider: str, *, config: Optional[dict] = None) -> Optional[ASREngine]:
        cfg = config or self._config
        api_key = ""
        if provider == "qwen_realtime":
            credential_id = str(cfg.get("qwen_realtime", {}).get("credential_id", ""))
            api_key = self._credentials.get(credential_id)
        return create_engine_by_provider(provider, cfg, api_key=api_key)

    def _mark_failure(self, message: str) -> None:
        self._last_error = message
        cooldown = max(5.0, float(self._config.get("fallback_cooldown_sec", 60)))
        self._cooldown_until = time.monotonic() + cooldown
        logger.warning("%s；%.0f 秒内使用 Windows Speech", message, cooldown)
