"""Qwen-ASR-Realtime WebSocket engine.

Audio is captured locally as 16-bit mono PCM.  The transport and protocol
parser are intentionally separated so protocol tests don't require hardware.
"""

from __future__ import annotations

import base64
import json
import logging
import queue
import threading
import time
import uuid
from typing import Any, Optional
from urllib.parse import urlencode, urlsplit, urlunsplit, parse_qsl

from .engine import ASREngine, RealtimeASRCallbacks
from .qwen_protocol import QwenTranscript, session_update_event

logger = logging.getLogger(__name__)


class QwenRealtimeEngine(ASREngine):
    provider_id = "qwen_realtime"

    def __init__(self, config: dict[str, Any], api_key: str) -> None:
        super().__init__()
        self._config = dict(config)
        self._api_key = api_key
        self._callbacks = RealtimeASRCallbacks()
        self._audio_queue: queue.Queue[bytes | None] = queue.Queue(
            maxsize=max(8, int(config.get("audio_queue_size", 64)))
        )
        self._stop_requested = threading.Event()
        self._connected = threading.Event()
        self._session_ready = threading.Event()
        self._session_finished = threading.Event()
        self._finish_sent = threading.Event()
        self._final_after_finish = threading.Event()
        self._recording = threading.Event()
        self._threads: list[threading.Thread] = []
        self._ws = None
        self._mic = None
        self._pyaudio = None
        self._transcript = QwenTranscript()
        self._last_error = ""
        self._started_at = 0.0
        self._lifecycle_lock = threading.RLock()
        self._prewarm_thread: Optional[threading.Thread] = None
        self._cleanup_thread: Optional[threading.Thread] = None
        self._prewarm_requested = threading.Event()
        self._warm_maintenance_stop = threading.Event()
        self._warm_maintenance_thread: Optional[threading.Thread] = None
        self._warm_until = 0.0
        self._reconnect_not_before = 0.0
        self._next_prewarm_attempt = 0.0
        self._prewarm_failures = 0
        self._idle_disconnected = False
        self._last_stop_timings: dict[str, int | str] = {}

    @classmethod
    def from_config(cls, asr_config: dict[str, Any], api_key: str) -> "QwenRealtimeEngine":
        config = dict(asr_config.get("qwen_realtime", {}))
        config.setdefault("language", asr_config.get("language", "zh"))
        return cls(config, api_key)

    @property
    def is_recording(self) -> bool:
        return self._recording.is_set()

    def load(self) -> None:
        if not self._api_key:
            raise RuntimeError("Qwen API Key 未配置，请在设置中心录入并测试连接")
        try:
            import pyaudio  # noqa: F401
            from websockets.sync.client import connect  # noqa: F401
        except ImportError as exc:
            raise RuntimeError("Qwen 实时识别需要 PyAudio 和 websockets>=12") from exc
        self._loaded = True
        self._loaded_at = time.monotonic()
        self._touch_warm_window()
        self._start_warm_maintenance()
        self._schedule_prewarm(force=True)

    def unload(self) -> None:
        self._loaded = False
        self._warm_maintenance_stop.set()
        self.cancel()
        thread = self._warm_maintenance_thread
        if thread and thread is not threading.current_thread() and thread.is_alive():
            thread.join(timeout=2.0)

    def start(self, callbacks: Optional[RealtimeASRCallbacks] = None) -> None:
        self.ensure_loaded()
        self._touch_warm_window()
        if self.is_recording:
            raise RuntimeError("Qwen 识别会话已经在运行")
        cleanup = self._cleanup_thread
        if cleanup and cleanup.is_alive():
            # A very fast next recording must never reuse a session for which
            # session.finish has already been sent.
            cleanup.join(timeout=1.5)
        if cleanup and cleanup.is_alive():
            # The final transcript is already stable at this point. Only force
            # close if the server fails to send session.finished promptly.
            self._finish_transport_cleanup()
            cleanup.join(timeout=2.0)
            if cleanup.is_alive():
                raise RuntimeError("上一条 Qwen 会话仍在清理，请稍后重试")
        with self._lifecycle_lock:
            self._callbacks = callbacks or RealtimeASRCallbacks()
            self._transcript = QwenTranscript()
            # Reuse a ready prewarmed session, or a prewarm connection that is
            # still in progress. Only create a cold connection when neither exists.
            if not self._transport_alive():
                self._begin_transport_locked()
        timeout = float(self._config.get("connect_timeout_sec", 10))
        if not self._wait_until_session_ready(timeout):
            self._cancel_session(schedule_prewarm=False)
            raise RuntimeError(self._last_error or "连接 Qwen Realtime 超时")
        if self._last_error:
            self._cancel_session(schedule_prewarm=False)
            raise RuntimeError(self._last_error)
        if self._stop_requested.is_set():
            raise RuntimeError("Qwen 会话已取消")
        self._open_microphone()
        capture = threading.Thread(target=self._capture_loop, name="qwen-audio-capture", daemon=True)
        sender = threading.Thread(target=self._send_loop, name="qwen-audio-send", daemon=True)
        self._threads.extend([capture, sender])
        self._recording.set()
        self._started_at = time.monotonic()
        sender.start()
        capture.start()

    def stop(self) -> str:
        if not self._loaded:
            return ""
        stop_started = time.monotonic()
        timings: dict[str, int | str] = {}
        self._touch_warm_window()
        # If the caller never explicitly requests a post-processing prewarm,
        # the watchdog waits before reconnecting so it cannot contend with AI.
        self._reconnect_not_before = time.monotonic() + max(
            1.0, float(self._config.get("post_stop_reconnect_delay_sec", 15))
        )
        self._recording.clear()
        # Let the 100 ms capture read return before closing PortAudio handles.
        # Closing/terminating PyAudio while another thread is inside read() can
        # crash the whole process in ntdll/PortAudio instead of raising Python.
        phase_started = time.monotonic()
        self._join_named("qwen-audio-capture", 1.5)
        self._close_microphone()
        timings["capture_stop_ms"] = self._elapsed_ms(phase_started)
        timings["queued_frames_at_stop"] = self._audio_queue.qsize()
        try:
            self._audio_queue.put_nowait(None)
        except queue.Full:
            pass
        phase_started = time.monotonic()
        self._join_named("qwen-audio-send", 2.0)
        timings["audio_flush_ms"] = self._elapsed_ms(phase_started)
        ws = self._ws
        self._final_after_finish.clear()
        self._finish_sent.clear()
        phase_started = time.monotonic()
        if ws is not None:
            try:
                if not bool(self._config.get("server_vad", True)):
                    ws.send(json.dumps({"event_id": self._event_id(), "type": "input_audio_buffer.commit"}))
                ws.send(json.dumps({"event_id": self._event_id(), "type": "session.finish"}))
                # Set only after send() returns. An older completed event that
                # happened to be in flight before session.finish must not be
                # mistaken for the final response to this stop request.
                self._finish_sent.set()
            except Exception as exc:
                self._last_error = f"结束 Qwen 会话失败: {type(exc).__name__}"
        timeout = float(self._config.get("final_timeout_sec", 8))
        completion = self._wait_for_finalization(timeout)
        timings["server_final_ms"] = self._elapsed_ms(phase_started)
        timings["completion"] = completion

        result = self._transcript.text or self._transcript.partial_text
        self._callbacks.completed(result)
        if completion == "final_transcript":
            # The last transcript is already stable. Finish the session close in
            # the background; start() cannot race it because Pipeline owns the
            # processing slot until AI/injection has completed.
            self._begin_async_transport_cleanup(timeout=max(0.5, timeout))
            timings["cleanup"] = "background"
        else:
            cleanup_started = time.monotonic()
            self._finish_transport_cleanup()
            timings["transport_cleanup_ms"] = self._elapsed_ms(cleanup_started)
            timings["cleanup"] = "synchronous"
        timings["total_ms"] = self._elapsed_ms(stop_started)
        self._last_stop_timings = dict(timings)
        logger.info(
            "Qwen stop latency capture_stop_ms=%s audio_flush_ms=%s "
            "queued_frames=%s server_final_ms=%s transport_cleanup_ms=%s "
            "total_ms=%s completion=%s",
            timings.get("capture_stop_ms", "-"),
            timings.get("audio_flush_ms", "-"),
            timings.get("queued_frames_at_stop", "-"),
            timings.get("server_final_ms", "-"),
            timings.get("transport_cleanup_ms", "background"),
            timings["total_ms"],
            completion,
        )
        return result.strip()

    def cancel(self) -> None:
        self._cancel_session(schedule_prewarm=self._loaded)

    def prewarm(self) -> None:
        """Asynchronously prepare the next Qwen session.

        Normal stop deliberately does not call this itself: the pipeline waits
        until AI processing and text injection have finished so the WebSocket
        handshake cannot contend with the latency-sensitive AI request.
        """
        self._touch_warm_window()
        self._prewarm_requested.set()
        self._schedule_prewarm(force=True)

    def _cancel_session(self, *, schedule_prewarm: bool) -> None:
        self._recording.clear()
        self._stop_requested.set()
        self._join_named("qwen-audio-capture", 1.5)
        self._close_microphone()
        try:
            self._audio_queue.put_nowait(None)
        except queue.Full:
            pass
        self._close_websocket()
        for thread in list(self._threads):
            if thread is not threading.current_thread() and thread.is_alive():
                thread.join(timeout=1.0)
        self._threads.clear()
        if schedule_prewarm:
            self._touch_warm_window()
            self._schedule_prewarm(force=True)

    def transcribe(self, audio_bytes: bytes, language: Optional[str] = None) -> str:
        raise NotImplementedError("QwenRealtimeEngine 仅支持实时 start/stop")

    def health_check(self) -> dict:
        return {
            "provider": self.provider_id,
            "loaded": self._loaded,
            "recording": self.is_recording,
            "connected": self._connected.is_set() and self._ws is not None,
            "prewarmed": self._session_ready.is_set() and self._ws is not None,
            "latency_ms": round((time.monotonic() - self._started_at) * 1000) if self._started_at else 0,
            "last_error": self._last_error,
            "warm_remaining_sec": max(0, round(self._warm_until - time.monotonic())),
            "last_stop_timings": dict(self._last_stop_timings),
        }

    def test_connection(self) -> dict:
        """Open a short-lived session and wait for session.updated without microphone use."""
        self.ensure_loaded()
        started = time.monotonic()
        from websockets.sync.client import connect
        headers = {"Authorization": f"Bearer {self._api_key}", "OpenAI-Beta": "realtime=v1"}
        timeout = float(self._config.get("connect_timeout_sec", 10))
        try:
            try:
                ws = connect(self._url(), additional_headers=headers, open_timeout=timeout)
            except TypeError:
                ws = connect(self._url(), extra_headers=headers, open_timeout=timeout)
            with ws:
                ws.send(json.dumps(session_update_event(self._config, self._event_id())))
                deadline = time.monotonic() + timeout
                while time.monotonic() < deadline:
                    event = json.loads(ws.recv(timeout=max(0.1, deadline - time.monotonic())))
                    if event.get("type") == "session.updated":
                        return {"ok": True, "latency_ms": round((time.monotonic() - started) * 1000)}
                    if event.get("type") == "error":
                        message = event.get("error", {}).get("message", "连接测试失败")
                        return {"ok": False, "error": str(message)}
        except Exception as exc:
            return {"ok": False, "error": self._safe_error(exc)}
        return {"ok": False, "error": "等待 session.updated 超时"}

    def _url(self) -> str:
        base = str(self._config.get("base_url", "wss://dashscope.aliyuncs.com/api-ws/v1/realtime"))
        parts = urlsplit(base)
        query = dict(parse_qsl(parts.query))
        query["model"] = str(self._config.get("model", "qwen3-asr-flash-realtime"))
        return urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(query), parts.fragment))

    def _transport_alive(self) -> bool:
        return any(thread.name == "qwen-transport" and thread.is_alive() for thread in self._threads)

    def _begin_transport_locked(self) -> None:
        self._last_error = ""
        self._stop_requested.clear()
        self._connected.clear()
        self._session_ready.clear()
        self._session_finished.clear()
        self._finish_sent.clear()
        self._final_after_finish.clear()
        self._audio_queue = queue.Queue(maxsize=max(8, int(self._config.get("audio_queue_size", 64))))
        self._threads = [thread for thread in self._threads if thread.is_alive()]
        transport = threading.Thread(target=self._transport_loop, name="qwen-transport", daemon=True)
        self._threads.append(transport)
        transport.start()

    def _schedule_prewarm(self, *, force: bool = False) -> None:
        """Prepare the next cloud session without blocking app startup or injection."""
        if not self._loaded or self.is_recording:
            return
        now = time.monotonic()
        if not force and (now >= self._warm_until or now < self._reconnect_not_before):
            return
        if not force and now < self._next_prewarm_attempt:
            return
        with self._lifecycle_lock:
            if self._transport_alive():
                return
            if self._cleanup_thread and self._cleanup_thread.is_alive():
                if force:
                    self._prewarm_requested.set()
                return
            if self._prewarm_thread and self._prewarm_thread.is_alive():
                return

            self._prewarm_requested.clear()

            def _prewarm() -> None:
                with self._lifecycle_lock:
                    if not self._loaded or self.is_recording or self._transport_alive():
                        return
                    self._callbacks = RealtimeASRCallbacks()
                    self._transcript = QwenTranscript()
                    self._begin_transport_locked()
                timeout = float(self._config.get("connect_timeout_sec", 10))
                if self._session_ready.wait(timeout=timeout) and not self._last_error and self._ws is not None:
                    self._prewarm_failures = 0
                    self._next_prewarm_attempt = 0.0
                    logger.info("Qwen Realtime 预连接就绪")
                elif self._loaded:
                    self._prewarm_failures += 1
                    retry_cap = max(5.0, float(self._config.get("prewarm_retry_max_sec", 60)))
                    retry_delay = min(retry_cap, float(2 ** min(self._prewarm_failures, 6)))
                    self._next_prewarm_attempt = time.monotonic() + retry_delay
                    logger.warning("Qwen Realtime 预连接未就绪: %s", self._last_error or "超时")

            self._prewarm_thread = threading.Thread(
                target=_prewarm,
                daemon=True,
                name="qwen-prewarm",
            )
            self._prewarm_thread.start()

    @staticmethod
    def _elapsed_ms(started_at: float) -> int:
        return max(0, round((time.monotonic() - started_at) * 1000))

    def _wait_for_finalization(self, timeout: float) -> str:
        """Wait for a safe final transcript, avoiding session-close latency.

        Qwen emits the final transcription before ``session.finished``. Once
        that transcription arrives after ``session.finish``, a short grace
        period allows an immediately-following session event to complete the
        normal synchronous path. Otherwise connection teardown continues in a
        background cleanup thread.
        """
        deadline = time.monotonic() + max(0.0, timeout)
        fast_finalize = bool(self._config.get("fast_finalize_on_transcript", True))
        while True:
            if self._session_finished.is_set():
                return "session_finished"
            if fast_finalize and self._final_after_finish.is_set():
                grace_sec = max(
                    0.0,
                    min(0.5, float(self._config.get("fast_finalize_grace_ms", 120)) / 1000.0),
                )
                if self._session_finished.wait(timeout=grace_sec):
                    return "session_finished"
                return "final_transcript"
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return "timeout"
            self._session_finished.wait(timeout=min(0.02, remaining))

    def _wait_until_session_ready(self, timeout: float) -> bool:
        """Wait for a warm session and repair a cleanly dropped idle socket."""
        deadline = time.monotonic() + max(0.0, timeout)
        while time.monotonic() < deadline:
            if self._last_error:
                return False
            if self._session_ready.is_set() and self._ws is not None:
                return True
            if not self._transport_alive():
                with self._lifecycle_lock:
                    if not self._transport_alive() and not self._last_error:
                        self._begin_transport_locked()
            self._session_ready.wait(timeout=min(0.05, max(0.0, deadline - time.monotonic())))
        return bool(self._session_ready.is_set() and self._ws is not None and not self._last_error)

    def _finish_transport_cleanup(self) -> None:
        self._stop_requested.set()
        self._close_websocket()
        self._join_named("qwen-transport", 2.0)

    def _begin_async_transport_cleanup(self, *, timeout: float) -> None:
        with self._lifecycle_lock:
            if self._cleanup_thread and self._cleanup_thread.is_alive():
                return

            def _cleanup() -> None:
                # Official protocol asks clients to wait for session.finished
                # before disconnecting. This runs off the latency-sensitive path.
                self._session_finished.wait(timeout=max(0.5, timeout))
                self._finish_transport_cleanup()
                with self._lifecycle_lock:
                    self._cleanup_thread = None
                if self._prewarm_requested.is_set() and self._loaded:
                    self._schedule_prewarm(force=True)

            self._cleanup_thread = threading.Thread(
                target=_cleanup,
                daemon=True,
                name="qwen-transport-cleanup",
            )
            self._cleanup_thread.start()

    def _touch_warm_window(self) -> None:
        idle_sec = max(60.0, float(self._config.get("warm_connection_idle_sec", 900)))
        self._warm_until = time.monotonic() + idle_sec
        self._idle_disconnected = False

    def _start_warm_maintenance(self) -> None:
        thread = self._warm_maintenance_thread
        if thread and thread.is_alive():
            return
        self._warm_maintenance_stop.clear()

        def _maintain() -> None:
            interval = max(
                0.25,
                min(5.0, float(self._config.get("warm_watchdog_interval_sec", 1.0))),
            )
            while not self._warm_maintenance_stop.wait(timeout=interval):
                try:
                    self._maintain_warm_connection()
                except Exception:
                    logger.debug("Qwen 连接保活检查失败", exc_info=True)

        self._warm_maintenance_thread = threading.Thread(
            target=_maintain,
            daemon=True,
            name="qwen-warm-maintenance",
        )
        self._warm_maintenance_thread.start()

    def _maintain_warm_connection(self) -> None:
        """Keep a ready session available during the configured active window."""
        if not self._loaded or self.is_recording:
            return
        now = time.monotonic()
        if now >= self._warm_until:
            if not self._idle_disconnected:
                self._idle_disconnected = True
                self._prewarm_requested.clear()
                if self._transport_alive():
                    self._stop_requested.set()
                    self._close_websocket()
                    self._join_named("qwen-transport", 2.0)
                logger.info("Qwen Realtime 长时间未使用，已结束预连接")
            return
        if self._cleanup_thread and self._cleanup_thread.is_alive():
            return
        if not self._transport_alive() and not (
            self._prewarm_thread and self._prewarm_thread.is_alive()
        ):
            self._schedule_prewarm(force=False)

    def _transport_loop(self) -> None:
        try:
            from websockets.sync.client import connect
            headers = {
                "Authorization": f"Bearer {self._api_key}",
                "OpenAI-Beta": "realtime=v1",
            }
            try:
                ws = connect(self._url(), additional_headers=headers, open_timeout=float(self._config.get("connect_timeout_sec", 10)))
            except TypeError:
                ws = connect(self._url(), extra_headers=headers, open_timeout=float(self._config.get("connect_timeout_sec", 10)))
            self._ws = ws
            ws.send(json.dumps(session_update_event(self._config, self._event_id())))
            self._connected.set()
            while not self._stop_requested.is_set():
                try:
                    raw = ws.recv(timeout=0.5)
                except TimeoutError:
                    continue
                if raw is None:
                    break
                self._handle_event(json.loads(raw))
                if self._session_finished.is_set():
                    break
        except Exception as exc:
            if not self._stop_requested.is_set():
                self._last_error = self._safe_error(exc)
                self._callbacks.error(self._last_error)
                self._connected.set()
                self._session_ready.set()
        finally:
            self._connected.clear()
            if not self._last_error:
                self._session_ready.clear()
            self._session_finished.set()
            self._close_websocket()

    def _handle_event(self, event: dict[str, Any]) -> None:
        if event.get("type") == "session.updated":
            self._session_ready.set()
            return
        kind, text = self._transcript.consume(event)
        if kind == "partial":
            self._callbacks.partial(text)
        elif kind == "final_segment":
            self._callbacks.final_segment(text)
            if self._finish_sent.is_set():
                self._final_after_finish.set()
        elif kind == "error":
            self._last_error = text
            self._callbacks.error(text)
        elif kind == "completed":
            self._session_finished.set()

    def _open_microphone(self) -> None:
        import pyaudio
        self._pyaudio = pyaudio.PyAudio()
        device = int(self._config.get("device_index", -1))
        kwargs = {
            "format": pyaudio.paInt16,
            "channels": 1,
            "rate": int(self._config.get("sample_rate", 16000)),
            "input": True,
            "frames_per_buffer": 1600,
        }
        if device >= 0:
            kwargs["input_device_index"] = device
        self._mic = self._pyaudio.open(**kwargs)

    def _capture_loop(self) -> None:
        while self._recording.is_set() and not self._stop_requested.is_set():
            try:
                data = self._mic.read(1600, exception_on_overflow=False)
                self._audio_queue.put(data, timeout=0.2)
            except queue.Full:
                logger.warning("Qwen 音频队列已满，丢弃一帧")
            except Exception as exc:
                if self._recording.is_set():
                    self._last_error = self._safe_error(exc)
                    self._callbacks.error(self._last_error)
                break

    def _send_loop(self) -> None:
        while not self._stop_requested.is_set():
            try:
                data = self._audio_queue.get(timeout=0.25)
            except queue.Empty:
                if not self._recording.is_set():
                    break
                continue
            if data is None:
                break
            ws = self._ws
            if ws is None:
                break
            event = {
                "event_id": self._event_id(),
                "type": "input_audio_buffer.append",
                "audio": base64.b64encode(data).decode("ascii"),
            }
            try:
                ws.send(json.dumps(event))
            except Exception as exc:
                self._last_error = self._safe_error(exc)
                self._callbacks.error(self._last_error)
                break

    def _close_microphone(self) -> None:
        mic, self._mic = self._mic, None
        if mic is not None:
            try:
                mic.stop_stream()
                mic.close()
            except Exception:
                pass
        pya, self._pyaudio = self._pyaudio, None
        if pya is not None:
            try:
                pya.terminate()
            except Exception:
                pass

    def _close_websocket(self) -> None:
        ws, self._ws = self._ws, None
        if ws is not None:
            try:
                ws.close()
            except Exception:
                pass

    def _join_named(self, name: str, timeout: float) -> None:
        for thread in self._threads:
            if thread.name == name and thread is not threading.current_thread() and thread.is_alive():
                thread.join(timeout=timeout)

    @staticmethod
    def _event_id() -> str:
        return "event_" + uuid.uuid4().hex

    def _safe_error(self, exc: Exception) -> str:
        # Never include request headers or API keys in user-facing diagnostics.
        message = str(exc)
        if self._api_key:
            message = message.replace(self._api_key, "***")
        return f"Qwen Realtime {type(exc).__name__}: {message[:240]}"
