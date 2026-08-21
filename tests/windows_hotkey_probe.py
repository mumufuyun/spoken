"""Manual Windows E2E probe: validate a real global hotkey without audio."""

from __future__ import annotations

import sys
import threading

from spoken.hotkey.manager import HotkeyManager


def main() -> int:
    combo = sys.argv[1] if len(sys.argv) > 1 else "alt+r"
    triggered = threading.Event()
    manager = HotkeyManager()
    manager.register(combo, triggered.set)
    try:
        manager.start()
        print(f"READY {combo}", flush=True)
        if not triggered.wait(timeout=30):
            print("TIMEOUT", flush=True)
            return 2
        print("TRIGGERED", flush=True)
        return 0
    finally:
        manager.stop()


if __name__ == "__main__":
    raise SystemExit(main())
