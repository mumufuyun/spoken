import unittest

from spoken.asr.qwen_protocol import QwenTranscript, session_update_event


class TestQwenTranscript(unittest.TestCase):
    def test_partial_and_multiple_final_segments(self):
        transcript = QwenTranscript()
        kind, text = transcript.consume({
            "type": "conversation.item.input_audio_transcription.delta",
            "text": "你", "stash": "好",
        })
        self.assertEqual((kind, text), ("partial", "你好"))
        kind, text = transcript.consume({
            "type": "conversation.item.input_audio_transcription.completed",
            "transcript": "你好",
        })
        self.assertEqual((kind, text), ("final_segment", "你好"))
        transcript.consume({
            "type": "conversation.item.input_audio_transcription.completed",
            "transcript": "世界",
        })
        self.assertEqual(transcript.text, "你好世界")

    def test_error_is_sanitized_to_message(self):
        transcript = QwenTranscript()
        kind, text = transcript.consume({"type": "error", "error": {"message": "bad auth"}})
        self.assertEqual(kind, "error")
        self.assertEqual(text, "bad auth")

    def test_session_finished_completes(self):
        transcript = QwenTranscript(segments=["完成"])
        self.assertEqual(transcript.consume({"type": "session.finished"}), ("completed", "完成"))
        self.assertTrue(transcript.finished)


class TestSessionUpdate(unittest.TestCase):
    def test_server_vad_defaults(self):
        event = session_update_event({}, "event_1")
        session = event["session"]
        self.assertEqual(session["sample_rate"], 16000)
        self.assertEqual(session["modalities"], ["text"])
        self.assertEqual(session["turn_detection"]["threshold"], 0.2)

    def test_manual_mode(self):
        event = session_update_event({"server_vad": False}, "event_2")
        self.assertIsNone(event["session"]["turn_detection"])


if __name__ == "__main__":
    unittest.main()
