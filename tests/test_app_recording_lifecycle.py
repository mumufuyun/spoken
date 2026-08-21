"""No-audio integration tests for the hotkey-to-recording application flow."""

from __future__ import annotations

import threading
import time
from pathlib import Path
from unittest.mock import MagicMock

from spoken.__main__ import SpokenApp
from spoken.state import AppState, StateController


class FakePipeline:
    def __init__(self) -> None:
        self.is_processing = False
        self.current_mode = "A"
        self.asr_engine = None
        self.ran = threading.Event()

    def try_start(self) -> bool:
        if self.is_processing:
            return False
        self.is_processing = True
        return True

    def run_realtime(self) -> None:
        self.ran.set()
        self.is_processing = False

    def finish(self) -> None:
        self.is_processing = False


class FakeASRService:
    def __init__(self, *, prewarmed: bool = True) -> None:
        self.engine = object()
        self.is_recording = False
        self.prewarmed = prewarmed
        self.started = threading.Event()
        self.cancelled = threading.Event()
        self.start_gate = None

    def prepare_start(self) -> None:
        self.cancelled.clear()

    def health_check(self) -> dict:
        return {"prewarmed": self.prewarmed}

    def start(self, _callbacks) -> None:
        self.started.set()
        if self.start_gate is not None:
            self.start_gate.wait(timeout=2)
        self.is_recording = True

    def cancel(self) -> None:
        self.is_recording = False
        self.cancelled.set()


def make_app() -> SpokenApp:
    app = SpokenApp()
    app._state_ctrl = StateController(initial_mode="A")
    app._pipeline = FakePipeline()
    app._asr_service = FakeASRService()
    app._asr_engine = app._asr_service.engine
    app._dispatcher = MagicMock()
    app._overlay = MagicMock()
    app._settings = MagicMock()
    app._settings.get.return_value = ""
    app._toggle_hotkey = MagicMock()
    return app


def test_hotkey_start_reaches_recognizing_without_audio_or_network():
    app = make_app()
    app._on_record_start()

    assert app._asr_start_done.wait(1)
    assert app._asr_service.started.is_set()
    assert app._state_ctrl.state is AppState.RECOGNIZING
    assert app._pipeline.is_processing
    app._dispatcher.capture_focus.assert_called_once()
    app._overlay.show.assert_called_once_with(
        icon="🎙️",
        state="starting",
        text="连接已就绪，正在打开麦克风...",
    )
    app._overlay.set_state.assert_any_call(
        "ready_to_speak",
        text="语音引擎已就绪，可以开始说话",
    )


def test_cold_start_keeps_clear_connecting_feedback_until_ready():
    app = make_app()
    app._asr_service.prewarmed = False

    app._on_record_start()

    assert app._asr_start_done.wait(1)
    app._overlay.show.assert_called_once_with(
        icon="🎙️",
        state="starting",
        text="正在建立语音识别连接，请稍候...",
    )
    app._overlay.set_state.assert_any_call(
        "ready_to_speak",
        text="语音引擎已就绪，可以开始说话",
    )


def test_slow_start_updates_elapsed_feedback():
    app = make_app()
    app._asr_service.prewarmed = False
    app._asr_service.start_gate = threading.Event()

    app._on_record_start()
    assert app._asr_service.started.wait(1)

    deadline = time.monotonic() + 1.5
    while time.monotonic() < deadline:
        if any(
            call.args
            and call.args[0] == "starting"
            and "1 秒" in str(call.kwargs.get("text", ""))
            for call in app._overlay.set_state.call_args_list
        ):
            break
        time.sleep(0.02)
    else:
        raise AssertionError("启动过程没有更新经过时间反馈")

    app._asr_service.start_gate.set()
    assert app._asr_start_done.wait(1)


def test_partial_arriving_during_start_is_not_overwritten_by_ready_prompt():
    app = make_app()

    def start_with_partial(callbacks):
        app._asr_service.is_recording = True
        app._asr_service.started.set()
        callbacks.partial("启动时首段文本")

    app._asr_service.start = start_with_partial
    app._on_record_start()

    assert app._asr_start_done.wait(1)
    app._overlay.set_state.assert_any_call(
        "recognizing",
        text="启动时首段文本",
    )
    assert not any(
        call.args and call.args[0] == "ready_to_speak"
        for call in app._overlay.set_state.call_args_list
    )


def test_second_toggle_runs_stop_pipeline_and_releases_slot():
    app = make_app()
    app._on_record_start()
    assert app._asr_start_done.wait(1)

    app._on_record_stop()

    assert app._pipeline.ran.wait(1)
    assert not app._pipeline.is_processing
    app._overlay.set_state.assert_any_call(
        "finalizing",
        text="正在获取最终识别结果...",
    )


def test_escape_cancels_active_session_hides_overlay_and_rearms_toggle():
    app = make_app()
    app._state_ctrl.set_state("recognizing")
    app._pipeline.is_processing = True
    app._asr_service.is_recording = True

    app._on_interrupt()

    assert app._interrupt_requested
    assert app._asr_service.cancelled.is_set()
    assert not app._pipeline.is_processing
    assert app._state_ctrl.state is AppState.READY
    app._overlay.dismiss.assert_called_once()
    app._toggle_hotkey.reset.assert_called_once()


def test_start_during_previous_asr_cleanup_is_rejected_and_rearmed():
    app = make_app()
    app._asr_start_done.clear()

    app._on_record_start()

    assert not app._asr_service.started.is_set()
    assert not app._pipeline.is_processing
    app._toggle_hotkey.reset.assert_called_once()


def test_packaged_overlay_exposes_start_ready_and_finalizing_labels():
    html = (Path(__file__).parents[1] / "ui" / "overlay.html").read_text(encoding="utf-8")

    assert "ready_to_speak:'已就绪 · 可以说话'" in html
    assert "finalizing:'正在完成识别'" in html
    assert "currentState==='starting'||currentState==='ready_to_speak'" in html
