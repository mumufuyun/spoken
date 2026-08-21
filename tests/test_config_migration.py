import unittest


class TestConfigV4Migration(unittest.TestCase):
    def test_legacy_provider_and_secrets_are_removed(self):
        from spoken.config.migration import migrate_to_v4
        old = {
            "asr": {
                "realtime_provider": "xunfei",
                "fallback_order": "xunfei, windows",
                "xunfei": {"api_key": "secret", "api_secret": "secret"},
            },
            "ai": {"api_key": "secret"},
        }
        new = migrate_to_v4(old)
        self.assertEqual(new["app"]["config_version"], 4)
        self.assertEqual(new["asr"]["provider"], "windows")
        self.assertNotIn("xunfei", new["asr"])
        self.assertNotIn("fallback_order", new["asr"])
        self.assertNotIn("api_key", new["ai"])

    def test_old_prompts_migrate_to_editable_modes(self):
        from spoken.config.migration import migrate_to_v4
        new = migrate_to_v4({"mode": {"prompts": {"B": "custom"}}})
        self.assertEqual(new["modes"]["B"]["prompt"], "custom")
        self.assertTrue(new["modes"]["A"]["enabled"])

    def test_unknown_sections_survive(self):
        from spoken.config.migration import migrate_to_v4
        new = migrate_to_v4({"custom": {"value": 1}})
        self.assertEqual(new["custom"]["value"], 1)

    def test_version_detection(self):
        from spoken.config.migration import detect_config_version
        self.assertEqual(detect_config_version({"app": {"config_version": 4}}), "v4")
        self.assertEqual(detect_config_version({"asr": {"fallback_order": "windows"}}), "v3")
        self.assertEqual(detect_config_version({}), "v2")


if __name__ == "__main__":
    unittest.main()
