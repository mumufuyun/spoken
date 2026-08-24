"""Scene prompt, personal-context, and mode-state tests."""

import unittest


class TestModePromptCorrectness(unittest.TestCase):
    def test_scene_prompts_match_destinations(self):
        from spoken.ai.prompts import get_system_prompt

        assertions = {
            "B": ("日常聊天消息", "不要改成公文"),
            "C": ("工作沟通消息", "只有原文明确包含时"),
            "D": ("正式材料", "不得为了材料"),
            "E": ("会议记录", "才列为待办", "不得建议由谁跟进"),
            "F": ("内容分享", "小红书", "不要为了内容完整自行增加总结"),
            "G": ("Agent", "不回答问题、不执行任务", "不保留对 Spoken 的称呼"),
        }
        for mode, fragments in assertions.items():
            prompt = get_system_prompt(mode)
            self.assertGreater(len(prompt), 50)
            for fragment in fragments:
                self.assertIn(fragment, prompt)

    def test_all_ai_modes_share_safety_invariants(self):
        from spoken.ai.prompts import get_system_prompt

        for mode in "BCDEFG":
            prompt = get_system_prompt(mode)
            self.assertIn("不得虚构", prompt)
            self.assertIn("只输出", prompt)
            self.assertIn("ASR", prompt)

    def test_custom_prompt_override(self):
        from spoken.ai.prompts import get_system_prompt

        self.assertEqual(get_system_prompt("D", custom_prompt="自定义提示词"), "自定义提示词")

    def test_invalid_mode_raises_error(self):
        from spoken.ai.prompts import get_system_prompt

        with self.assertRaises(ValueError):
            get_system_prompt("A")

    def test_personal_context_is_bounded_and_salutation_is_filtered(self):
        from spoken.ai.prompts import compose_system_prompt

        prompt = compose_system_prompt(
            "C",
            personal_context="称呼：Vincent\n工作领域：AI for Science\n常用术语：BioMaster",
        )
        self.assertIn("工作领域：AI for Science", prompt)
        self.assertIn("常用术语：BioMaster", prompt)
        self.assertNotIn("称呼：Vincent", prompt)
        self.assertIn("不得据此补充原文没有表达的事实", prompt)

    def test_context_is_not_injected_for_raw_translation(self):
        from spoken.ai.prompts import compose_system_prompt

        prompt = compose_system_prompt(
            "A", personal_context="工作领域：机密领域", output_language="english"
        )
        self.assertNotIn("机密领域", prompt)
        self.assertIn("最终输出语言必须是英文", prompt)

    def test_translation_is_an_output_option_not_a_scene(self):
        from spoken.ai.prompts import compose_system_prompt

        prompt = compose_system_prompt("F", output_language="english")
        self.assertIn("内容分享", prompt)
        self.assertIn("最终输出语言必须是英文", prompt)


class TestModeConfigurationIndependence(unittest.TestCase):
    def test_ai_processor_mode_prompts_independent(self):
        from spoken.ai.processor import AIProcessor

        processor = AIProcessor(
            custom_prompt_d="正式材料自定义提示词",
            custom_prompt_g="Agent 指令自定义提示词",
        )
        self.assertEqual(processor._custom_prompts["D"], "正式材料自定义提示词")
        self.assertEqual(processor._custom_prompts["G"], "Agent 指令自定义提示词")

    def test_mode_prompt_change_does_not_affect_others(self):
        from spoken.ai.processor import AIProcessor

        processor = AIProcessor(custom_prompt_e="会议提示词", custom_prompt_f="分享提示词")
        processor._custom_prompts["E"] = "新的会议提示词"
        self.assertEqual(processor._custom_prompts["F"], "分享提示词")

    def test_mode_timeout_independent(self):
        from spoken.ai.processor import AIProcessor

        processor = AIProcessor()
        processor.set_mode_timeout("F", 15.0)
        processor.set_mode_timeout("G", 20.0)
        self.assertEqual(processor._mode_timeouts["F"], 15.0)
        self.assertEqual(processor._mode_timeouts["G"], 20.0)


class TestStateControllerModes(unittest.TestCase):
    def test_scene_mode_names(self):
        from spoken.state import MODE_NAMES

        self.assertEqual(MODE_NAMES, {
            "A": "原样转写", "B": "日常聊天", "C": "工作沟通",
            "D": "正式材料", "E": "会议记录", "F": "内容分享",
            "G": "Agent 指令",
        })

    def test_mode_cycle_includes_all_modes(self):
        from spoken.state import _MODE_CYCLE, WorkMode

        modes_in_cycle = set()
        current = WorkMode.DIRECT
        for _ in range(7):
            modes_in_cycle.add(current)
            current = _MODE_CYCLE[current]
        self.assertEqual(len(modes_in_cycle), 7)

    def test_workmode_enum_values(self):
        from spoken.state import WorkMode

        self.assertEqual(WorkMode.DIRECT, "A")
        self.assertEqual(WorkMode.CHAT, "B")
        self.assertEqual(WorkMode.WORK_COMMUNICATION, "C")
        self.assertEqual(WorkMode.FORMAL_DOCUMENT, "D")
        self.assertEqual(WorkMode.MEETING_NOTES, "E")
        self.assertEqual(WorkMode.CONTENT_SHARE, "F")
        self.assertEqual(WorkMode.AI_INSTRUCTION, "G")


if __name__ == "__main__":
    unittest.main()
