import unittest
import json
import threading
from unittest.mock import MagicMock

from spoken.asr.qwen_realtime import QwenRealtimeEngine


class TestQwenLifecycle(unittest.TestCase):
    def test_safe_error_redacts_api_key(self):
        engine = QwenRealtimeEngine({}, "sk-private-value")
        message = engine._safe_error(RuntimeError("Bearer sk-private-value rejected"))
        self.assertNotIn("sk-private-value", message)
        self.assertIn("***", message)

    def test_stop_waits_for_capture_before_closing_portaudio(self):
        engine = QwenRealtimeEngine({}, "demo-key")
        engine._loaded = True
        engine._recording.set()
        order = []
        engine._join_named = MagicMock(side_effect=lambda name, timeout: order.append(("join", name)))
        engine._close_microphone = MagicMock(side_effect=lambda: order.append(("close", "microphone")))
        engine._close_websocket = MagicMock()
        engine._schedule_prewarm = MagicMock()
        engine._ws = None
        engine._session_finished.set()

        engine.stop()

        self.assertLess(
            order.index(("join", "qwen-audio-capture")),
            order.index(("close", "microphone")),
        )
        engine._schedule_prewarm.assert_not_called()

    def test_explicit_prewarm_schedules_next_session(self):
        engine = QwenRealtimeEngine({}, "demo-key")
        engine._loaded = True
        engine._schedule_prewarm = MagicMock()

        engine.prewarm()

        engine._schedule_prewarm.assert_called_once()

    def test_session_updated_marks_prewarmed_connection_ready(self):
        engine = QwenRealtimeEngine({}, "demo-key")
        self.assertFalse(engine._session_ready.is_set())
        engine._handle_event({"type": "session.updated"})
        self.assertTrue(engine._session_ready.is_set())

    def test_load_schedules_background_prewarm(self):
        engine = QwenRealtimeEngine({}, "demo-key")
        engine._schedule_prewarm = MagicMock()
        engine._start_warm_maintenance = MagicMock()
        with unittest.mock.patch.dict("sys.modules", {
            "pyaudio": MagicMock(),
            "websockets.sync.client": MagicMock(),
        }):
            engine.load()
        engine._schedule_prewarm.assert_called_once()
        engine._start_warm_maintenance.assert_called_once()

    def test_stop_can_return_after_final_transcript_before_session_finished(self):
        engine = QwenRealtimeEngine(
            {"fast_finalize_on_transcript": True, "fast_finalize_grace_ms": 0},
            "demo-key",
        )
        engine._loaded = True
        engine._recording.set()
        engine._join_named = MagicMock()
        engine._close_microphone = MagicMock()
        engine._begin_async_transport_cleanup = MagicMock()

        class FakeWebSocket:
            def send(self, payload):
                event = json.loads(payload)
                if event.get("type") == "session.finish":
                    threading.Timer(
                        0.01,
                        lambda: engine._handle_event({
                            "type": "conversation.item.input_audio_transcription.completed",
                            "transcript": "最终文本",
                        }),
                    ).start()

        engine._ws = FakeWebSocket()

        result = engine.stop()

        self.assertEqual(result, "最终文本")
        self.assertFalse(engine._session_finished.is_set())
        engine._begin_async_transport_cleanup.assert_called_once()
        self.assertEqual(engine._last_stop_timings["completion"], "final_transcript")
        self.assertEqual(engine._last_stop_timings["cleanup"], "background")

    def test_warm_watchdog_reconnects_dead_session_inside_active_window(self):
        engine = QwenRealtimeEngine({}, "demo-key")
        engine._loaded = True
        engine._warm_until = 10**12
        engine._reconnect_not_before = 0
        engine._next_prewarm_attempt = 0
        engine._transport_alive = MagicMock(return_value=False)
        engine._schedule_prewarm = MagicMock()

        engine._maintain_warm_connection()

        engine._schedule_prewarm.assert_called_once_with(force=False)

    def test_warm_watchdog_disconnects_only_after_idle_deadline(self):
        engine = QwenRealtimeEngine({}, "demo-key")
        engine._loaded = True
        engine._warm_until = 0
        engine._transport_alive = MagicMock(return_value=True)
        engine._close_websocket = MagicMock()
        engine._join_named = MagicMock()
        engine._schedule_prewarm = MagicMock()

        engine._maintain_warm_connection()

        self.assertTrue(engine._stop_requested.is_set())
        engine._close_websocket.assert_called_once()
        engine._join_named.assert_called_once_with("qwen-transport", 2.0)
        engine._schedule_prewarm.assert_not_called()

    def test_watchdog_respects_post_stop_ai_contention_delay(self):
        engine = QwenRealtimeEngine({}, "demo-key")
        engine._loaded = True
        engine._warm_until = 10**12
        engine._reconnect_not_before = 10**12
        engine._transport_alive = MagicMock(return_value=False)
        original_schedule = engine._schedule_prewarm
        engine._schedule_prewarm = MagicMock(wraps=original_schedule)

        engine._maintain_warm_connection()

        engine._schedule_prewarm.assert_called_once_with(force=False)
        self.assertIsNone(engine._prewarm_thread)

    def test_start_readiness_repairs_cleanly_dropped_idle_socket(self):
        engine = QwenRealtimeEngine({}, "demo-key")
        engine._loaded = True
        engine._transport_alive = MagicMock(return_value=False)

        def begin_transport():
            engine._ws = object()
            engine._session_ready.set()

        engine._begin_transport_locked = MagicMock(side_effect=begin_transport)

        self.assertTrue(engine._wait_until_session_ready(0.2))
        engine._begin_transport_locked.assert_called_once()


if __name__ == "__main__":
    unittest.main()
