import unittest
from unittest.mock import MagicMock


class MockPystray:
    class Menu:
        SEPARATOR = "SEPARATOR"
        def __init__(self, *items): self.items = items
    class MenuItem:
        def __init__(self, text, action, checked=None, radio=False, default=False):
            self.text, self.action = text, action
            self.checked, self.radio, self.default = checked, radio, default


class TestTraySettingsEntry(unittest.TestCase):
    def test_menu_opens_settings_and_has_no_provider_switcher(self):
        from spoken.tray.icon import TrayIcon
        callback = MagicMock()
        tray = TrayIcon(on_open_settings=callback, initial_engine="windows")
        tray._pystray = MockPystray()
        menu = tray._build_menu()
        settings = [item for item in menu.items if isinstance(item, MockPystray.MenuItem) and item.text == "打开设置"]
        self.assertEqual(len(settings), 1)
        settings[0].action()
        callback.assert_called_once()
        self.assertFalse(any(isinstance(item, MockPystray.MenuItem) and item.text == "引擎选择" for item in menu.items))

    def test_only_supported_runtime_provider_ids_are_accepted(self):
        from spoken.tray.icon import TrayIcon
        tray = TrayIcon(initial_engine="windows")
        tray._icon = MagicMock()
        tray.set_engine("qwen_realtime")
        self.assertEqual(tray._current_engine, "qwen_realtime")
        tray.set_engine("unsupported_provider")
        self.assertEqual(tray._current_engine, "qwen_realtime")


if __name__ == "__main__":
    unittest.main()
