"""Pure Qwen-ASR-Realtime event parsing and transcript aggregation."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class QwenTranscript:
    segments: list[str] = field(default_factory=list)
    partial_text: str = ""
    finished: bool = False
    error: str = ""

    @property
    def text(self) -> str:
        return "".join(self.segments).strip()

    def consume(self, event: dict[str, Any]) -> tuple[str, str]:
        """Return ``(kind, text)`` for a server event."""
        event_type = str(event.get("type", ""))
        if event_type in {
            "conversation.item.input_audio_transcription.delta",
            "conversation.item.input_audio_transcription.text",
        }:
            stable = str(event.get("text", "") or "")
            tentative = str(event.get("stash", "") or "")
            self.partial_text = self.text + stable + tentative
            return "partial", self.partial_text
        if event_type == "conversation.item.input_audio_transcription.completed":
            text = str(event.get("transcript", "") or "").strip()
            if text:
                self.segments.append(text)
            self.partial_text = self.text
            return "final_segment", text
        if event_type in {"conversation.item.input_audio_transcription.failed", "error"}:
            error = event.get("error", {})
            self.error = str(error.get("message", "识别失败") if isinstance(error, dict) else error)
            return "error", self.error
        if event_type == "session.finished":
            self.finished = True
            return "completed", self.text
        return "ignored", ""


def session_update_event(config: dict[str, Any], event_id: str) -> dict[str, Any]:
    turn_detection = None
    if bool(config.get("server_vad", True)):
        turn_detection = {
            "type": "server_vad",
            "threshold": float(config.get("vad_threshold", 0.2)),
            "silence_duration_ms": int(config.get("silence_duration_ms", 800)),
        }
    return {
        "event_id": event_id,
        "type": "session.update",
        "session": {
            "modalities": ["text"],
            "input_audio_format": "pcm",
            "sample_rate": int(config.get("sample_rate", 16000)),
            "input_audio_transcription": {"language": str(config.get("language", "zh"))},
            "turn_detection": turn_detection,
        },
    }
