"""Single logical host for overlay and settings windows."""

from __future__ import annotations

from spoken.overlay.window import OverlayWindow
from .settings_window import SettingsAPI, SettingsWindow


class UIHost:
    def __init__(self, settings_service: object) -> None:
        self.overlay = OverlayWindow()
        self.settings = SettingsWindow(SettingsAPI(settings_service))

    def open_settings(self) -> None:
        self.settings.show()

    def destroy(self) -> None:
        self.settings.destroy()
        self.overlay.destroy()
