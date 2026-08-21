"""Settings-center WebView window."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Optional

logger = logging.getLogger(__name__)


class SettingsWindow:
    def __init__(self, api: object) -> None:
        self._api = api
        self._window = None

    def show(self) -> None:
        try:
            import webview
            if self._window is None:
                url = (Path(__file__).with_name("settings.html")).resolve().as_uri()
                self._window = webview.create_window(
                    "Spoken 设置",
                    url=url,
                    js_api=self._api,
                    width=980,
                    height=720,
                    min_size=(760, 560),
                    background_color="#f5f5f7",
                )
            else:
                self._window.show()
                try:
                    self._window.restore()
                except Exception:
                    pass
        except Exception:
            logger.exception("打开设置中心失败")

    def destroy(self) -> None:
        if self._window is not None:
            try:
                self._window.destroy()
            except Exception:
                pass
            self._window = None


class SettingsAPI:
    """Explicit allow-list exposed to JavaScript."""

    def __init__(self, service: object) -> None:
        self._service = service

    def get_settings_snapshot(self):
        return self._service.get_settings_snapshot()

    def validate_settings(self, draft):
        return self._service.validate_settings(draft)

    def test_asr(self, draft, transient_secret=""):
        return self._service.test_asr(draft, transient_secret)

    def test_ai(self, draft, transient_secret=""):
        return self._service.test_ai(draft, transient_secret)

    def save_and_apply(self, draft, changed_secrets):
        return self._service.save_and_apply(draft, changed_secrets)

    def get_diagnostics(self):
        return self._service.get_diagnostics()

    def export_sanitized_logs(self):
        return self._service.export_sanitized_logs()
