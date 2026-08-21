import unittest

from spoken.overlay.window import calculate_overlay_position


class TestOverlayPosition(unittest.TestCase):
    def test_lower_center_leaves_room_for_bottom_inputs(self):
        x, y = calculate_overlay_position((0, 0, 1920, 1040), 120, "lower_center")
        self.assertEqual(x, 640)
        self.assertGreater(y, 1040 // 2)
        self.assertGreater(1040 - (y + 120), 250)

    def test_uses_monitor_offset_and_work_area(self):
        x, y = calculate_overlay_position((1920, 40, 2560, 1360), 160, "lower_center")
        self.assertGreaterEqual(x, 1920)
        self.assertGreaterEqual(y, 40)
        self.assertLessEqual(y + 160, 1400)

    def test_legacy_bottom_value_is_treated_as_lower_center(self):
        self.assertEqual(
            calculate_overlay_position((0, 0, 1920, 1080), 120, "bottom_center"),
            calculate_overlay_position((0, 0, 1920, 1080), 120, "lower_center"),
        )


if __name__ == "__main__":
    unittest.main()
