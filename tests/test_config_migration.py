import unittest


class TestConfigV5Migration(unittest.TestCase):
    def test_legacy_provider_and_secrets_are_removed(self):
        from spoken.config.migration import migrate_to_v5

        old = {
            "asr": {
                "realtime_provider": "xunfei",
                "fallback_order": "xunfei, windows",
                "xunfei": {"api_key": "secret", "api_secret": "secret"},
            },
            "ai": {"api_key": "secret"},
        }
        new = migrate_to_v5(old)
        self.assertEqual(new["app"]["config_version"], 5)
        self.assertEqual(new["asr"]["provider"], "windows")
        self.assertNotIn("xunfei", new["asr"])
        self.assertNotIn("fallback_order", new["asr"])
        self.assertNotIn("api_key", new["ai"])

    def test_old_prompts_follow_their_meaning_into_scene_modes(self):
        from spoken.config.migration import migrate_to_v5

        old = {
            "app": {"config_version": 4},
            "mode": {"default": "D"},
            "modes": {
                "A": {"name": "原声直出", "prompt": ""},
                "B": {"name": "日常聊天", "prompt": "chat"},
                "C": {"name": "工作沟通", "prompt": "work"},
                "D": {"name": "AI 指令", "prompt": "agent"},
                "E": {"name": "文档写作", "prompt": "formal"},
                "F": {"name": "英文翻译", "prompt": "translation"},
            },
        }
        new = migrate_to_v5(old)
        self.assertEqual(new["mode"]["default"], "G")
        self.assertEqual(new["modes"]["D"]["prompt"], "formal")
        self.assertEqual(new["modes"]["G"]["prompt"], "agent")
        self.assertEqual(new["modes"]["E"]["prompt"], "")
        self.assertEqual(new["modes"]["F"]["prompt"], "")
        self.assertEqual(new["personal_context"], {"enabled": True, "text": ""})

    def test_old_translation_default_becomes_raw_plus_english_output(self):
        from spoken.config.migration import migrate_to_v5

        new = migrate_to_v5({
            "app": {"config_version": 4},
            "mode": {"default": "F"},
            "modes": {mode: {"name": mode, "prompt": ""} for mode in "ABCDEF"},
        })
        self.assertEqual(new["mode"]["default"], "A")
        self.assertEqual(new["ai"]["output_language"], "english")

    def test_unknown_sections_survive(self):
        from spoken.config.migration import migrate_to_v5

        new = migrate_to_v5({"custom": {"value": 1}})
        self.assertEqual(new["custom"]["value"], 1)

    def test_v4_compatibility_alias_now_produces_current_schema(self):
        from spoken.config.migration import migrate_to_v4

        self.assertEqual(migrate_to_v4({})["app"]["config_version"], 5)

    def test_version_detection(self):
        from spoken.config.migration import detect_config_version

        self.assertEqual(detect_config_version({"app": {"config_version": 5}}), "v5")
        self.assertEqual(detect_config_version({"app": {"config_version": 4}}), "v4")
        self.assertEqual(detect_config_version({"asr": {"fallback_order": "windows"}}), "v3")
        self.assertEqual(detect_config_version({}), "v2")


if __name__ == "__main__":
    unittest.main()
