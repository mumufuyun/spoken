"""Pipeline 模块单元测试 — CoT 过滤和流水线逻辑。"""

import pytest

from spoken.utils.text import strip_think_tags


class TestStripThinkTags:
    """strip_think_tags 函数测试。"""

    def test_empty_string(self):
        """空字符串应返回空字符串。"""
        assert strip_think_tags("") == ""

    def test_no_think_tags(self):
        """无 think 标签的文字应原样返回。"""
        text = "这是正常的文字"
        assert strip_think_tags(text) == text

    def test_think_tag_removed(self):
        """<think...</think 标签应被移除。"""
        text = "你好世界"
        result = strip_think_tags(text)
        assert "你好世界" in result
        # <think 标签应该被去除

    def test_cot_tag_removed(self):
        """<думаю...</resposta> 标签应被移除。"""
        # 这个测试验证备选标签格式
        text = "正常文字"
        result = strip_think_tags(text)
        assert result == text

    def test_strip_whitespace(self):
        """结果应去除首尾空白。"""
        text = "  你好  "
        assert strip_think_tags(text) == "你好"

    def test_preserves_content_outside_tags(self):
        """标签外部的文字应保留。"""
        text = "前面的文字后面的文字"
        assert "前面的文字" in strip_think_tags(text) or "后面的文字" in strip_think_tags(text)


class TestPipelineMode:
    """Pipeline 模式设置测试。"""

    def test_current_mode_setter(self):
        """测试 current_mode setter。"""
        from spoken.pipeline import Pipeline

        # 使用 mock 对象创建 Pipeline（避免真实依赖）
        class MockASR:
            is_recording = False
            def start(self): pass
            def stop(self): return ""
            def prewarm(self): pass
            def transcribe(self, audio_bytes, language=None): return ""

        class MockAudio:
            is_recording = False
            def start(self): pass
            def stop(self): return b""

        class MockAI:
            def process(self, text, mode="A"):
                from spoken.ai.processor import ProcessResult
                return ProcessResult(text=text, mode_used=mode, fallback=False)
            def interrupt(self): pass

        class MockInjector:
            def capture_focus(self): return None
            def inject_with_fallback(self, text): return True

        pipeline = Pipeline(
            asr_engine=MockASR(),
            audio_capture=MockAudio(),
            ai_processor=MockAI(),
            dispatcher=MockInjector(),
            overlay=None,
            state_listener=None,
            asr_mode="realtime",
            current_mode="A",
            language="zh",
        )

        assert pipeline.current_mode == "A"
        pipeline.current_mode = "B"
        assert pipeline.current_mode == "B"
        pipeline.current_mode = "C"
        assert pipeline.current_mode == "C"
        pipeline.current_mode = "G"
        assert pipeline.current_mode == "G"
        # 无效模式应被忽略
        pipeline.current_mode = "X"
        assert pipeline.current_mode == "G"

    def test_try_start_not_processing(self):
        """非处理状态时应允许开始。"""
        from spoken.pipeline import Pipeline

        class MockASR:
            is_recording = False
            def start(self): pass
            def stop(self): return ""
            def prewarm(self): pass
            def transcribe(self, audio_bytes, language=None): return ""

        class MockAudio:
            is_recording = False
            def start(self): pass
            def stop(self): return b""

        class MockAI:
            def process(self, text, mode="A"):
                from spoken.ai.processor import ProcessResult
                return ProcessResult(text=text, mode_used=mode, fallback=False)
            def interrupt(self): pass

        class MockInjector:
            def capture_focus(self): return None
            def inject_with_fallback(self, text): return True

        pipeline = Pipeline(
            asr_engine=MockASR(),
            audio_capture=MockAudio(),
            ai_processor=MockAI(),
            dispatcher=MockInjector(),
            overlay=None,
            state_listener=None,
            asr_mode="realtime",
            current_mode="A",
            language="zh",
        )

        # try_start 会占用处理槽位，直到 finish() 释放
        assert pipeline.try_start() is True
        assert pipeline.is_processing is True
        pipeline.finish()
        assert pipeline.is_processing is False

    def test_try_start_already_processing(self):
        """处理中时应拒绝开始。"""
        from spoken.pipeline import Pipeline

        class MockASR:
            is_recording = False
            def start(self): pass
            def stop(self): return ""
            def prewarm(self): pass
            def transcribe(self, audio_bytes, language=None): return ""

        class MockAudio:
            is_recording = False
            def start(self): pass
            def stop(self): return b""

        class MockAI:
            def process(self, text, mode="A"):
                from spoken.ai.processor import ProcessResult
                return ProcessResult(text=text, mode_used=mode, fallback=False)
            def interrupt(self): pass

        class MockInjector:
            def capture_focus(self): return None
            def inject_with_fallback(self, text): return True

        pipeline = Pipeline(
            asr_engine=MockASR(),
            audio_capture=MockAudio(),
            ai_processor=MockAI(),
            dispatcher=MockInjector(),
            overlay=None,
            state_listener=None,
            asr_mode="realtime",
            current_mode="A",
            language="zh",
        )

        # 手动设置处理中状态
        pipeline._is_processing = True
        assert pipeline.try_start() is False  # 应被拒绝

    def test_mode_d_allows_ai_processing(self):
        """Mode D 应进入 AI 处理分支。"""
        from spoken.pipeline import Pipeline

        class MockASR:
            is_recording = False
            def start(self): pass
            def stop(self): return "原文"
            def prewarm(self): pass
            def transcribe(self, audio_bytes, language=None): return "原文"

        class MockAudio:
            is_recording = False
            def start(self): pass
            def stop(self): return b"audio-bytes" * 16

        class MockAI:
            def process(self, text, mode="A", on_chunk=None):
                from spoken.ai.processor import ProcessResult
                return ProcessResult(text="Translated text", mode_used=mode, fallback=False)
            def interrupt(self): pass

        class MockInjector:
            def __init__(self):
                self.text = None
            def capture_focus(self): return None
            def inject_with_fallback(self, text):
                self.text = text
                return True

        injector = MockInjector()
        pipeline = Pipeline(
            asr_engine=MockASR(),
            audio_capture=MockAudio(),
            ai_processor=MockAI(),
            dispatcher=injector,
            overlay=None,
            state_listener=None,
            asr_mode="realtime",
            current_mode="D",
            language="zh",
        )

        pipeline.run_realtime()
        assert injector.text == "Translated text"

    def test_ai_interrupt_never_injects_fallback_text(self):
        """Esc during AI processing is cancellation, not raw-text fallback."""
        from spoken.ai.processor import ProcessResult
        from spoken.pipeline import Pipeline

        class MockASR:
            is_recording = True
            def stop(self): return "原始识别文本"
            def prewarm(self): pass

        class MockAI:
            def process(self, text, mode="B", on_chunk=None):
                return ProcessResult(
                    text=text,
                    mode_used="A",
                    fallback=True,
                    interrupted=True,
                )

        class MockInjector:
            captured_window = None
            def __init__(self): self.calls = []
            def inject_with_fallback(self, text):
                self.calls.append(text)
                return True

        class MockOverlay:
            def __init__(self): self.dismissed = False
            def update_text(self, text): pass
            def set_state(self, state, text=""): pass
            def dismiss(self): self.dismissed = True

        injector = MockInjector()
        overlay = MockOverlay()
        pipeline = Pipeline(
            asr_engine=MockASR(),
            audio_capture=None,
            ai_processor=MockAI(),
            dispatcher=injector,
            overlay=overlay,
            state_listener=None,
            asr_mode="realtime",
            current_mode="B",
            language="zh",
        )

        pipeline.run_realtime()

        assert injector.calls == []
        assert overlay.dismissed is True

    def test_ai_stream_previews_are_throttled_and_only_final_text_is_injected(self):
        """流式文字只用于浮窗预览，最终结果完成后才允许注入。"""
        from spoken.ai.processor import ProcessResult
        from spoken.pipeline import Pipeline

        events = []

        class MockASR:
            is_recording = True
            def stop(self):
                events.append("asr_stop")
                return "原始文本"
            def prewarm(self):
                events.append("prewarm")

        class MockAI:
            def process(self, text, mode="B", on_chunk=None):
                on_chunk("第一")
                on_chunk("第一阶段")
                on_chunk("第一阶段结果")
                return ProcessResult(text="最终处理结果", mode_used=mode)

        class MockInjector:
            captured_window = None
            def __init__(self):
                self.calls = []
            def inject_with_fallback(self, text):
                events.append("inject")
                self.calls.append(text)
                return True

        class MockOverlay:
            def __init__(self):
                self.updates = []
                self.states = []
            def update_text(self, text):
                self.updates.append(text)
            def set_state(self, state, text=""):
                self.states.append((state, text))
            def hide(self):
                pass

        injector = MockInjector()
        overlay = MockOverlay()
        pipeline = Pipeline(
            asr_engine=MockASR(),
            audio_capture=None,
            ai_processor=MockAI(),
            dispatcher=injector,
            overlay=overlay,
            state_listener=None,
            current_mode="B",
        )

        pipeline.run_realtime()

        assert injector.calls == ["最终处理结果"]
        assert "第一" in overlay.updates
        assert "第一阶段" not in overlay.updates
        assert "第一阶段结果" not in injector.calls
        assert events.index("inject") < events.index("prewarm")
        assert pipeline.is_processing is False
        assert pipeline.last_timings["ai_first_token_ms"] >= 0
        assert pipeline.last_timings["ai_total_ms"] >= 0
        assert pipeline.last_timings["inject_ms"] >= 0
        assert pipeline.last_timings["total_ms"] >= 0

    def test_empty_asr_result_still_rearms_next_session_after_cleanup(self):
        """空音频结束后也应重新预热，且不能卡住下一次快捷键。"""
        from spoken.pipeline import Pipeline

        class MockASR:
            is_recording = True
            def __init__(self):
                self.prewarm_calls = 0
            def stop(self):
                return ""
            def prewarm(self):
                self.prewarm_calls += 1

        class MockOverlay:
            def set_state(self, state, text=""):
                pass
            def dismiss(self):
                pass

        asr = MockASR()
        pipeline = Pipeline(
            asr_engine=asr,
            audio_capture=None,
            ai_processor=None,
            dispatcher=None,
            overlay=MockOverlay(),
            state_listener=None,
        )

        assert pipeline.try_start() is True
        pipeline.run_realtime()

        assert asr.prewarm_calls == 1
        assert pipeline.is_processing is False
        assert pipeline.try_start() is True
        pipeline.finish()

    def test_late_ai_worker_chunk_cannot_reopen_or_overwrite_overlay(self):
        """超时/返回后的后台 AI 片段必须与本次 UI 通道隔离。"""
        import threading
        import time

        from spoken.ai.processor import ProcessResult
        from spoken.pipeline import Pipeline

        release_late_chunk = threading.Event()

        class MockASR:
            is_recording = True
            def stop(self):
                return "原始文本"
            def prewarm(self):
                pass

        class MockAI:
            def process(self, text, mode="B", on_chunk=None):
                def emit_late():
                    release_late_chunk.wait(timeout=1)
                    on_chunk("迟到的旧结果")
                threading.Thread(target=emit_late, daemon=True).start()
                return ProcessResult(
                    text=text,
                    mode_used="A",
                    fallback=True,
                    timed_out=True,
                )

        class MockInjector:
            captured_window = None
            def inject_with_fallback(self, text):
                return True

        class MockOverlay:
            def __init__(self):
                self.updates = []
            def update_text(self, text):
                self.updates.append(text)
            def set_state(self, state, text=""):
                pass
            def hide(self):
                pass

        overlay = MockOverlay()
        pipeline = Pipeline(
            asr_engine=MockASR(),
            audio_capture=None,
            ai_processor=MockAI(),
            dispatcher=MockInjector(),
            overlay=overlay,
            state_listener=None,
            current_mode="B",
        )

        pipeline.run_realtime()
        release_late_chunk.set()
        time.sleep(0.05)

        assert "迟到的旧结果" not in overlay.updates
