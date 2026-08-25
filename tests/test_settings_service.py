import copy
import unittest
from unittest.mock import MagicMock

from spoken.config.credentials import CredentialStore
from spoken.core.settings_service import SettingsService


class MemoryBackend:
    def __init__(self): self.values = {}
    def read(self, target): return self.values.get(target, "")
    def write(self, target, secret): self.values[target] = secret
    def delete(self, target): self.values.pop(target, None)


def valid_config():
    return {
        "app": {"config_version": 5},
        "hotkey": {"record_mode": "toggle", "toggle_record": "alt+r", "switch_mode": "alt+m", "interrupt": "esc"},
        "asr": {"mode": "realtime", "provider": "windows", "fallback_provider": "windows", "language": "zh", "windows": {}, "qwen_realtime": {"base_url": "wss://example.test/realtime", "model": "qwen3-asr-flash-realtime", "credential_id": "Spoken/asr/qwen", "sample_rate": 16000, "vad_threshold": 0.2, "connect_timeout_sec": 10, "final_timeout_sec": 8}},
        "ai": {"enabled": False, "base_url": "https://example.test/v1", "model": "", "credential_id": "Spoken/ai/openai-compatible", "timeout_sec": 20, "stream": True, "output_language": "original"},
        "personal_context": {"enabled": True, "text": ""},
        "mode": {"default": "A"},
        "modes": {mode: {"name": mode, "enabled": True, "order": i, "prompt": ""} for i, mode in enumerate("ABCDEFG")},
        "injection": {"method": "auto", "target_window": "smart"},
    }


class TestSettingsService(unittest.TestCase):
    def setUp(self):
        self.settings = MagicMock()
        self.settings.snapshot.return_value = valid_config()
        self.settings.user_config_path = "config.toml"
        self.backend = MemoryBackend()
        self.apply = MagicMock()
        self.service = SettingsService(self.settings, CredentialStore(self.backend), apply_callback=self.apply)

    def test_snapshot_never_contains_secret(self):
        self.backend.values["Spoken/asr/qwen"] = "top-secret"
        result = self.service.get_settings_snapshot()
        self.assertTrue(result["credential_status"]["qwen"])
        self.assertNotIn("top-secret", repr(result))

    def test_invalid_editable_mode_config_is_rejected(self):
        draft = valid_config()
        draft["modes"]["A"]["enabled"] = False
        result = self.service.validate_settings(draft)
        self.assertFalse(result["ok"])
        self.assertGreaterEqual(len(result["errors"]), 1)

    def test_urls_are_trimmed_and_fullwidth_punctuation_is_normalized(self):
        draft = valid_config()
        draft["asr"]["provider"] = "qwen_realtime"
        draft["asr"]["qwen_realtime"]["base_url"] = "  WSS：／／example.test/realtime  "
        result = self.service.validate_settings(draft)
        self.assertTrue(result["ok"], result["errors"])
        self.assertEqual(result["normalized"]["asr"]["qwen_realtime"]["base_url"], "wss://dashscope.aliyuncs.com/api-ws/v1/realtime")

    def test_fixed_cloud_preset_cannot_be_overridden(self):
        draft = valid_config()
        draft["asr"]["provider"] = "windows"
        draft["ai"].update({"enabled": False, "model": "other-model"})
        result = self.service.validate_settings(draft)["normalized"]
        self.assertEqual(result["asr"]["provider"], "qwen_realtime")
        self.assertEqual(result["asr"]["qwen_realtime"]["silence_duration_ms"], 500)
        self.assertTrue(result["ai"]["enabled"])
        self.assertEqual(result["ai"]["model"], "deepseek-v4-flash-0731")

    def test_record_hotkey_is_custom_but_workflow_semantics_are_fixed(self):
        draft = valid_config()
        draft["hotkey"] = {
            "record_mode": "push_to_talk",
            "toggle_record": "ctrl+shift+x",
            "switch_mode": "alt+m",
            "interrupt": "ctrl+q",
        }
        hotkey = self.service.validate_settings(draft)["normalized"]["hotkey"]
        self.assertEqual(hotkey, {
            "record_mode": "toggle",
            "toggle_record": "ctrl+shift+x",
            "switch_mode": "",
            "interrupt": "esc",
        })

    def test_reserved_or_cancel_hotkeys_are_rejected(self):
        for combo in ("esc", "alt+tab", "win+space", "a"):
            draft = valid_config()
            draft["hotkey"]["toggle_record"] = combo
            result = self.service.validate_settings(draft)
            self.assertFalse(result["ok"], combo)

    def test_snapshot_exposes_effective_default_prompts(self):
        result = self.service.get_settings_snapshot()
        self.assertIn("日常聊天消息", result["mode_defaults"]["B"])
        self.assertIn("正式材料", result["mode_defaults"]["D"])
        self.assertIn("会议记录", result["mode_defaults"]["E"])
        self.assertIn("内容分享", result["mode_defaults"]["F"])
        self.assertIn("Agent", result["mode_defaults"]["G"])
        self.assertNotIn("mode_defaults", self.settings.snapshot.return_value)

    def test_known_legacy_mode_names_upgrade_without_overwriting_custom_name(self):
        draft = valid_config()
        legacy_names = {
            "A": "直出", "B": "润色", "C": "转 Prompt",
            "D": "文档写作", "E": "会议纪要", "F": "结构化整理", "G": "AI 指令",
        }
        for mode_id, name in legacy_names.items():
            draft["modes"][mode_id]["name"] = name
        draft["modes"]["F"]["name"] = "我的整理模式"
        modes = self.service.validate_settings(draft)["normalized"]["modes"]
        self.assertEqual(modes["A"]["name"], "原样转写")
        self.assertEqual(modes["B"]["name"], "日常聊天")
        self.assertEqual(modes["C"]["name"], "工作沟通")
        self.assertEqual(modes["D"]["name"], "正式材料")
        self.assertEqual(modes["E"]["name"], "会议记录")
        self.assertEqual(modes["F"]["name"], "我的整理模式")
        self.assertEqual(modes["G"]["name"], "Agent 指令")

    def test_legacy_mode_f_name_upgrades_to_content_share(self):
        draft = valid_config()
        draft["modes"]["F"]["name"] = "结构化整理"
        modes = self.service.validate_settings(draft)["normalized"]["modes"]
        self.assertEqual(modes["F"]["name"], "内容分享")

    def test_personal_context_roundtrips_but_default_mask_hides_it(self):
        from spoken.config.settings import mask_sensitive

        self.settings.snapshot.return_value["personal_context"]["text"] = "工作领域：AI for Science"
        result = self.service.get_settings_snapshot()
        self.assertEqual(result["personal_context"]["text"], "工作领域：AI for Science")
        self.assertEqual(mask_sensitive(self.settings.snapshot.return_value)["personal_context"]["text"], "***")

    def test_personal_context_length_and_output_language_are_validated(self):
        draft = valid_config()
        draft["personal_context"]["text"] = "x" * 8001
        draft["ai"]["output_language"] = "esperanto"
        result = self.service.validate_settings(draft)
        self.assertFalse(result["ok"])
        self.assertTrue(any("8000" in error for error in result["errors"]))
        self.assertTrue(any("output_language" in error for error in result["errors"]))

    def test_missing_personal_context_is_backward_compatible(self):
        draft = valid_config()
        draft.pop("personal_context")
        result = self.service.validate_settings(draft)
        self.assertTrue(result["ok"], result["errors"])
        self.assertEqual(result["normalized"]["personal_context"], {"enabled": True, "text": ""})

    def test_shared_dashscope_secret_is_saved_for_asr_and_ai(self):
        result = self.service.save_and_apply(valid_config(), {"dashscope": "shared-secret"})
        self.assertTrue(result["ok"])
        self.assertEqual(self.backend.values["Spoken/asr/qwen"], "shared-secret")
        self.assertEqual(self.backend.values["Spoken/ai/openai-compatible"], "shared-secret")

    def test_save_applies_secret_and_config(self):
        draft = valid_config()
        result = self.service.save_and_apply(draft, {"qwen": "new-secret"})
        self.assertTrue(result["ok"])
        self.assertEqual(self.backend.values["Spoken/asr/qwen"], "new-secret")
        self.apply.assert_called_once()
        self.settings.replace_and_save.assert_called_once()

    def test_apply_failure_rolls_back_secret(self):
        self.backend.values["Spoken/asr/qwen"] = "old-secret"
        self.apply.side_effect = [RuntimeError("boom"), None]
        result = self.service.save_and_apply(valid_config(), {"qwen": "new-secret"})
        self.assertFalse(result["ok"])
        self.assertEqual(self.backend.values["Spoken/asr/qwen"], "old-secret")


if __name__ == "__main__":
    unittest.main()
