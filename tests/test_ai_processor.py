"""AI Processor 模块单元测试。"""

import os
import pytest
from unittest.mock import patch, MagicMock

from spoken.ai.processor import AIProcessor, ProcessResult
from spoken.ai.prompts import get_system_prompt


class TestAIProcessorResolveApiKey:
    """API Key 解析逻辑测试。"""

    def test_environment_does_not_override_credential_value(self):
        """运行时只使用凭据服务注入的 key，避免隐式环境覆盖。"""
        with patch.dict(os.environ, {"SPOKEN_AI_API_KEY": "env-key-123"}):
            proc = AIProcessor(api_key="config-key-456")
            assert proc._api_key == "config-key-456"
            assert proc.key_source == "config"

    def test_config_key_used_when_no_env(self):
        """无环境变量时应使用配置文件中的 key（并发出警告）。"""
        with patch.dict(os.environ, {}, clear=True):
            # 移除可能存在的环境变量
            os.environ.pop("SPOKEN_AI_API_KEY", None)
            proc = AIProcessor(api_key="config-key-456")
            assert proc._api_key == "config-key-456"
            assert proc.key_source == "config"

    def test_no_key_available(self):
        """无任何 key 时应返回空字符串。"""
        with patch.dict(os.environ, {}, clear=True):
            os.environ.pop("SPOKEN_AI_API_KEY", None)
            proc = AIProcessor(api_key="")
            assert proc._api_key == ""
            assert proc.key_source == "missing"

    def test_is_enabled_with_key(self):
        """有 key 时 is_enabled 应返回 True。"""
        with patch.dict(os.environ, {"SPOKEN_AI_API_KEY": "test-key"}):
            proc = AIProcessor(api_key="credential-key")
            assert proc.is_enabled() is True

    def test_is_enabled_without_key(self):
        """无 key 时 is_enabled 应返回 False。"""
        with patch.dict(os.environ, {}, clear=True):
            os.environ.pop("SPOKEN_AI_API_KEY", None)
            proc = AIProcessor(api_key="")
            assert proc.is_enabled() is False


class TestAIProcessorProcess:
    """处理逻辑测试。"""

    def test_mode_a_returns_original(self):
        """Mode A 应直接返回原文。"""
        with patch.dict(os.environ, {}, clear=True):
            os.environ.pop("SPOKEN_AI_API_KEY", None)
            proc = AIProcessor()
            result = proc.process("测试文字", mode="A")
            assert result.text == "测试文字"
            assert result.mode_used == "A"
        assert result.fallback is False

    def test_dashscope_thinking_option_is_forwarded(self):
        client = MagicMock()
        response = MagicMock()
        response.choices = [MagicMock()]
        response.choices[0].message.content = "OK"
        response.choices[0].finish_reason = "stop"
        response.usage = None
        client.chat.completions.create.return_value = response
        from spoken.ai.client import AIClient
        wrapper = AIClient(api_key="demo", enable_thinking=False, stream=False)
        wrapper._client = client
        wrapper.request("system", "user")
        assert client.chat.completions.create.call_args.kwargs["extra_body"] == {"enable_thinking": False}

    def test_empty_text_returns_empty(self):
        """空文字应直接返回空。"""
        proc = AIProcessor()
        result = proc.process("  ", mode="A")
        assert result.text == ""

    def test_unknown_mode_fallback(self):
        """未知模式应降级为 Mode A。"""
        proc = AIProcessor()
        result = proc.process("测试", mode="X")
        assert result.fallback is True
        assert result.mode_used == "A"

    def test_mode_d_calls_ai(self):
        """Mode D 应调用 AI 并返回可执行指令。"""
        from spoken.ai.strategies import OpenAIStrategy
        proc = AIProcessor(api_key="demo-key")
        with patch.object(
            OpenAIStrategy, "process",
            return_value=ProcessResult(text="请检查并修复登录流程。", mode_used="D", fallback=False),
        ) as mock_call:
            result = proc.process("帮我看下登录这里的问题然后修一下", mode="D")
        mock_call.assert_called_once()
        assert result.text == "请检查并修复登录流程。"
        assert result.mode_used == "D"

    def test_mode_f_calls_ai(self):
        """Mode F 应调用 AI 并返回英文翻译。"""
        from spoken.ai.strategies import OpenAIStrategy
        proc = AIProcessor(api_key="demo-key")
        translated = "Let's review the project tomorrow afternoon and complete the tests."
        with patch.object(
            OpenAIStrategy, "process",
            return_value=ProcessResult(text=translated, mode_used="F", fallback=False),
        ) as mock_call:
            result = proc.process("我们明天下午做项目复盘，顺便把测试补一下", mode="F")
        mock_call.assert_called_once()
        assert result.text == translated
        assert result.mode_used == "F"

    def test_mode_d_normalizes_template_like_output(self):
        """Mode D 应清理说明性前缀，只保留最终 AI 指令。"""
        from spoken.ai.client import AIClient
        proc = AIProcessor(api_key="demo-key")
        with patch.object(
            AIClient,
            "request",
            return_value={
                "text": "以下是优化后的 prompt：\n请写一个 Python 函数，接收列表输入并保持顺序去重。",
                "finish_reason": "stop",
            },
        ):
            result = proc.process("写个去重函数", mode="D")
        assert result.text == "请写一个 Python 函数，接收列表输入并保持顺序去重。"
        assert result.mode_used == "D"
        assert result.finish_reason == "stop"

    def test_truncated_response_falls_back_to_original_text(self):
        """模型因长度截断时应回退到原始文字，避免注入残缺内容。"""
        from spoken.ai.client import AIClient
        proc = AIProcessor(api_key="demo-key")
        original = "这是一个很长的原始文本，包含了很多内容"
        with patch.object(
            AIClient,
            "request",
            return_value={"text": "短", "finish_reason": "length"},
        ):
            result = proc.process(original, mode="B")
        assert result.text == original
        assert result.mode_used == "A"
        assert result.fallback is True
        assert result.truncated is True
        assert result.finish_reason == "length"

    def test_mode_d_strips_code_fence_output(self):
        """Mode D 应去掉模型偶发返回的代码围栏。"""
        from spoken.ai.strategies import OpenAIStrategy
        normalized = OpenAIStrategy._normalize_prompt_output("```text\nPrompt：\n请总结这段会议记录并提炼待办。\n```")
        assert normalized == "请总结这段会议记录并提炼待办。"


class TestProcessResult:
    """ProcessResult 测试。"""

    def test_success_property(self):
        """正常结果 success 应为 True。"""
        result = ProcessResult(text="你好", mode_used="B", fallback=False)
        assert result.success is True

    def test_fallback_success_property(self):
        """降级结果 success 应为 False。"""
        result = ProcessResult(text="你好", mode_used="A", fallback=True)
        assert result.success is False

    def test_repr(self):
        """repr 应包含状态信息。"""
        result = ProcessResult(text="你好", mode_used="B", fallback=False)
        assert "OK" in repr(result)

        result_timeout = ProcessResult(text="你好", mode_used="A", fallback=True, timed_out=True)
        assert "TIMEOUT" in repr(result_timeout)

        result_truncated = ProcessResult(text="你好", mode_used="A", fallback=True, truncated=True)
        assert "TRUNCATED" in repr(result_truncated)


class TestPrompts:
    """Prompt 模板测试。"""

    def test_get_system_prompt_b(self):
        """Mode B prompt 应面向日常聊天。"""
        prompt = get_system_prompt("B")
        assert "日常即时聊天" in prompt

    def test_get_system_prompt_c(self):
        """Mode C prompt 应面向工作沟通。"""
        prompt = get_system_prompt("C")
        assert "即时工作交流" in prompt
        assert "负责人" in prompt

    def test_get_system_prompt_d(self):
        """Mode D prompt 应明确要求可执行 AI 指令。"""
        prompt = get_system_prompt("D")
        assert "完整指令" in prompt
        assert "不得虚构文件" in prompt

    def test_get_system_prompt_e(self):
        """Mode E prompt 应面向正式文档写作。"""
        prompt = get_system_prompt("E")
        assert "正式邮件" in prompt
        assert "工作汇报" in prompt

    def test_get_system_prompt_f(self):
        """Mode F prompt 应面向英文翻译。"""
        prompt = get_system_prompt("F")
        assert "自然英文" in prompt

    def test_custom_prompt_overrides_default(self):
        """自定义 prompt 应覆盖默认值。"""
        custom = "这是自定义prompt"
        result = get_system_prompt("B", custom_prompt=custom)
        assert result == custom

    def test_empty_custom_uses_default(self):
        """空自定义 prompt 应使用默认值。"""
        result = get_system_prompt("B", custom_prompt="")
        assert "日常即时聊天" in result

    def test_invalid_mode_raises(self):
        """无效模式应抛出 ValueError。"""
        with pytest.raises(ValueError):
            get_system_prompt("A")

        with pytest.raises(ValueError):
            get_system_prompt("X")
