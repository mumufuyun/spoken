"""
模式策略属性测试。

Property 4: Mode configuration independence
For any two different modes, when each mode has its own configuration and history,
then changes to one mode's configuration should not affect the other mode's configuration or history.

Property 5: Mode prompt correctness for scene-oriented defaults.

Validates: Requirements 3.1, 3.2, 3.3, 3.5
"""

import unittest


class TestModePromptCorrectness(unittest.TestCase):
    """Property 5: 测试模式提示词正确性。"""

    def test_mode_b_is_daily_chat(self):
        from spoken.ai.prompts import get_system_prompt
        prompt = get_system_prompt("B")
        self.assertIn("日常即时聊天", prompt)
        self.assertIn("不要改成书面文章", prompt)

    def test_mode_c_is_work_communication(self):
        from spoken.ai.prompts import get_system_prompt
        prompt = get_system_prompt("C")
        self.assertIn("即时工作交流", prompt)
        self.assertIn("不得自行增加负责人", prompt)

    def test_mode_d_is_ai_instruction(self):
        from spoken.ai.prompts import get_system_prompt
        prompt = get_system_prompt("D")
        self.assertIn("AI 指令", prompt)
        self.assertIn("完整指令", prompt)
        self.assertIn("不得虚构文件", prompt)

    def test_mode_e_is_document_writing(self):
        from spoken.ai.prompts import get_system_prompt
        prompt = get_system_prompt("E")
        self.assertIn("文档写作", prompt)
        self.assertIn("正式邮件", prompt)
        self.assertIn("工作汇报", prompt)

    def test_mode_f_is_english_translation(self):
        from spoken.ai.prompts import get_system_prompt
        prompt = get_system_prompt("F")
        self.assertIn("自然英文", prompt)
        self.assertIn("避免逐字直译", prompt)

    def test_all_modes_have_prompts(self):
        """所有支持的模式都应有默认提示词。"""
        from spoken.ai.prompts import get_system_prompt

        for mode in ["B", "C", "D", "E", "F"]:
            prompt = get_system_prompt(mode)
            self.assertTrue(len(prompt) > 50, f"模式 {mode} 的提示词过短")

    def test_all_ai_modes_share_safety_invariants(self):
        from spoken.ai.prompts import get_system_prompt
        for mode in ["B", "C", "D", "E", "F"]:
            prompt = get_system_prompt(mode)
            self.assertIn("不得虚构", prompt)
            self.assertIn("只输出", prompt)
            self.assertIn("ASR", prompt)

    def test_custom_prompt_override(self):
        """自定义提示词应覆盖默认提示词。"""
        from spoken.ai.prompts import get_system_prompt

        custom = "这是一个自定义提示词"
        prompt = get_system_prompt("E", custom_prompt=custom)
        self.assertEqual(prompt, custom)

    def test_invalid_mode_raises_error(self):
        """无效模式应抛出错误。"""
        from spoken.ai.prompts import get_system_prompt

        with self.assertRaises(ValueError):
            get_system_prompt("X")


class TestModeConfigurationIndependence(unittest.TestCase):
    """Property 4: 测试模式配置独立性。"""

    def test_ai_processor_mode_prompts_independent(self):
        """AIProcessor 中各模式的自定义提示词应相互独立。"""
        from spoken.ai.processor import AIProcessor

        processor = AIProcessor(
            custom_prompt_e="文档写作自定义提示词",
            custom_prompt_f="英文翻译自定义提示词",
        )

        self.assertEqual(processor._custom_prompts["E"], "文档写作自定义提示词")
        self.assertEqual(processor._custom_prompts["F"], "英文翻译自定义提示词")

    def test_mode_prompt_change_does_not_affect_others(self):
        """修改一个模式的提示词不应影响其他模式。"""
        from spoken.ai.processor import AIProcessor

        processor = AIProcessor(
            custom_prompt_e="文档提示词",
            custom_prompt_f="翻译提示词",
        )

        # 修改 E 的提示词
        processor._custom_prompts["E"] = "新的文档提示词"

        # F 的提示词不应受影响
        self.assertEqual(processor._custom_prompts["F"], "翻译提示词")

    def test_mode_timeout_independent(self):
        """各模式的超时配置应相互独立。"""
        from spoken.ai.processor import AIProcessor

        processor = AIProcessor()
        processor._mode_timeouts["E"] = 15.0
        processor._mode_timeouts["F"] = 20.0

        self.assertEqual(processor._mode_timeouts["E"], 15.0)
        self.assertEqual(processor._mode_timeouts["F"], 20.0)


class TestStateControllerModes(unittest.TestCase):
    """测试 StateController 支持新模式。"""

    def test_scene_mode_names(self):
        from spoken.state import MODE_NAMES
        self.assertEqual(MODE_NAMES, {
            "A": "原声直出", "B": "日常聊天", "C": "工作沟通",
            "D": "AI 指令", "E": "文档写作", "F": "英文翻译",
        })

    def test_mode_cycle_includes_all_modes(self):
        """模式循环应包含所有 6 个模式。"""
        from spoken.state import _MODE_CYCLE, WorkMode

        modes_in_cycle = set()
        current = WorkMode.DIRECT
        for _ in range(6):
            modes_in_cycle.add(current)
            current = _MODE_CYCLE[current]

        self.assertEqual(len(modes_in_cycle), 6)

    def test_workmode_enum_values(self):
        """WorkMode 枚举值应正确。"""
        from spoken.state import WorkMode

        self.assertEqual(WorkMode.DIRECT, "A")
        self.assertEqual(WorkMode.CHAT, "B")
        self.assertEqual(WorkMode.WORK_COMMUNICATION, "C")
        self.assertEqual(WorkMode.AI_INSTRUCTION, "D")
        self.assertEqual(WorkMode.DOCUMENT_WRITING, "E")
        self.assertEqual(WorkMode.TRANSLATE_ENGLISH, "F")


if __name__ == "__main__":
    unittest.main()
