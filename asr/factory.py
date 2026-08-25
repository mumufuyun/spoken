"""ASR provider construction for Windows Speech and Qwen Realtime."""

from __future__ import annotations

import logging
from typing import Callable, Optional

from .engine import ASREngine

logger = logging.getLogger(__name__)


def load_windows_engine(
    asr_cfg: dict,
    on_partial_text: Optional[Callable[[str], None]] = None,
    on_final_text: Optional[Callable[[str], None]] = None,
) -> Optional[ASREngine]:
    try:
        from .windows_speech import WindowsSpeechEngine
        engine = WindowsSpeechEngine.from_config(asr_cfg, on_partial_text, on_final_text)
        engine.load()
        return engine
    except Exception as exc:
        logger.warning("Windows Speech 加载失败: %s", exc)
        return None


def load_qwen_engine(
    asr_cfg: dict,
    api_key: str,
) -> Optional[ASREngine]:
    try:
        from .qwen_realtime import QwenRealtimeEngine
        engine = QwenRealtimeEngine.from_config(asr_cfg, api_key)
        engine.load()
        return engine
    except Exception as exc:
        logger.warning("Qwen Realtime 加载失败: %s", exc)
        return None


def create_engine_by_provider(
    provider: str,
    asr_cfg: dict,
    *,
    api_key: str = "",
    on_partial_text: Optional[Callable[[str], None]] = None,
    on_final_text: Optional[Callable[[str], None]] = None,
) -> Optional[ASREngine]:
    if provider == "windows":
        return load_windows_engine(asr_cfg, on_partial_text, on_final_text)
    if provider == "qwen_realtime":
        return load_qwen_engine(asr_cfg, api_key)
    logger.warning("未知 ASR provider: %s", provider)
    return None
