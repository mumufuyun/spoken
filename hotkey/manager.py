"""
spoken/hotkey/manager.py
全局热键管理器。

使用 keyboard 库注册全局热键，无需管理员权限。
支持两种录音热键模式：
  - PushToTalk（默认）：按住录音，松开停止
  - Toggle（兼容）：按一次开始，再按停止
"""

from __future__ import annotations

import logging
import sys
import threading
import time
from typing import Callable, Dict, Optional, Set

logger = logging.getLogger(__name__)

# 回调类型别名
HotkeyCallback = Callable[[], None]

_MODIFIER_ORDER = ("ctrl", "alt", "shift", "win")
_MODIFIER_ALIASES = {
    "control": "ctrl", "ctl": "ctrl", "option": "alt",
    "windows": "win", "super": "win", "cmd": "win",
}
_RESERVED_COMBOS = {
    "alt+tab", "alt+f4", "alt+esc", "ctrl+alt+delete",
    "ctrl+shift+esc", "win+l", "win+d", "win+tab", "win+space",
}


def normalize_record_hotkey(combo: str) -> str:
    """Validate and canonicalize a user-editable toggle hotkey."""
    text = str(combo or "").strip().lower().replace(" ", "")
    text = text.translate(str.maketrans({"＋": "+"}))
    if not text:
        raise ValueError("录音热键不能为空")
    raw_parts = text.split("+")
    if any(not part for part in raw_parts):
        raise ValueError("录音热键格式无效，请使用 Alt+A 这样的格式")
    parts = [_MODIFIER_ALIASES.get(part, part) for part in raw_parts]
    if len(parts) != len(set(parts)):
        raise ValueError("录音热键包含重复按键")
    modifiers = [part for part in _MODIFIER_ORDER if part in parts]
    main_keys = [part for part in parts if part not in _MODIFIER_ORDER]
    if len(main_keys) != 1:
        raise ValueError("录音热键必须包含且只包含一个主按键")
    main_key = main_keys[0]
    if main_key == "escape":
        main_key = "esc"
    normalized = "+".join([*modifiers, main_key])
    if main_key == "esc":
        raise ValueError("Esc 已固定用于取消，不能同时作为录音热键")
    if normalized in _RESERVED_COMBOS:
        raise ValueError(f"{normalized} 是 Windows 系统快捷键，请换一个组合")
    if not modifiers and not (
        main_key.startswith("f") and main_key[1:].isdigit()
        and 1 <= int(main_key[1:]) <= 24
    ):
        raise ValueError("单键快捷键仅支持 F1–F24；普通按键请至少搭配 Ctrl、Alt、Shift 或 Win")
    try:
        import keyboard
        keyboard.parse_hotkey(normalized)
    except Exception as exc:
        raise ValueError(f"无法识别快捷键 {normalized}") from exc
    if sys.platform == "win32":
        _native_hotkey_parts(normalized)
    return normalized


def _native_hotkey_parts(combo: str) -> tuple[int, int]:
    """Convert a validated combo to Win32 RegisterHotKey modifiers/VK."""
    parts = str(combo).lower().replace(" ", "").split("+")
    modifier_bits = {"alt": 0x0001, "ctrl": 0x0002, "shift": 0x0004, "win": 0x0008}
    modifiers = 0x4000  # MOD_NOREPEAT
    main = ""
    for part in parts:
        part = _MODIFIER_ALIASES.get(part, part)
        if part in modifier_bits:
            modifiers |= modifier_bits[part]
        else:
            if main:
                raise ValueError("快捷键只能包含一个主按键")
            main = "esc" if part == "escape" else part
    special = {
        "esc": 0x1B, "tab": 0x09, "space": 0x20, "enter": 0x0D,
        "backspace": 0x08, "delete": 0x2E, "insert": 0x2D,
        "home": 0x24, "end": 0x23, "page up": 0x21, "page down": 0x22,
        "up": 0x26, "down": 0x28, "left": 0x25, "right": 0x27,
    }
    if len(main) == 1 and main.isalnum():
        vk = ord(main.upper())
    elif main.startswith("f") and main[1:].isdigit() and 1 <= int(main[1:]) <= 24:
        vk = 0x70 + int(main[1:]) - 1
    else:
        vk = special.get(main, 0)
    if not vk:
        raise ValueError(f"Windows 原生热键暂不支持按键 {main!r}")
    return modifiers, vk


class _NativeHotkeyMatcher:
    """Pure state machine used by the Win32 low-level keyboard hook."""

    _MODIFIER_VKS = {
        0x10: 0x0004, 0xA0: 0x0004, 0xA1: 0x0004,  # Shift
        0x11: 0x0002, 0xA2: 0x0002, 0xA3: 0x0002,  # Ctrl
        0x12: 0x0001, 0xA4: 0x0001, 0xA5: 0x0001,  # Alt
        0x5B: 0x0008, 0x5C: 0x0008,                # Win
    }

    def __init__(self, specs: list[tuple[int, int]]) -> None:
        self._specs = specs
        self._pressed_vks: set[int] = set()
        self._down_hotkeys: set[int] = set()

    def feed(self, vk: int, is_down: bool, *, alt_down: bool = False) -> list[int]:
        """Consume one key transition and return newly matched spec indexes."""
        if is_down:
            self._pressed_vks.add(vk)
            active_modifiers = 0
            for pressed_vk in self._pressed_vks:
                active_modifiers |= self._MODIFIER_VKS.get(pressed_vk, 0)
            if alt_down:
                active_modifiers |= 0x0001

            matched: list[int] = []
            for index, (required_modifiers, main_vk) in enumerate(self._specs):
                if main_vk != vk or required_modifiers != active_modifiers:
                    continue
                if index not in self._down_hotkeys:
                    self._down_hotkeys.add(index)
                    matched.append(index)
            return matched

        self._pressed_vks.discard(vk)
        for index, (_, main_vk) in enumerate(self._specs):
            if main_vk == vk:
                self._down_hotkeys.discard(index)
        return []


class HotkeyManager:
    """全局热键注册与管理。

    使用示例::

        manager = HotkeyManager()
        manager.register("ctrl+alt+m", on_switch_mode)
        manager.start()   # 开始监听
        # ...
        manager.stop()    # 停止监听并解除所有热键

    内部机制：
        keyboard 库在 Windows 上使用低级键盘钩子（WH_KEYBOARD_LL），
        要求安装钩子的线程必须有活跃的消息泵，否则 Windows 会静默移除钩子。
        keyboard 库的消息泵循环存在 bug（while not GetMessage(...)），
        可能在收到第一条消息后就退出，导致钩子长时间空闲后被 Windows 移除。
        本管理器通过定期健康检查自动检测并恢复失效的钩子。
    """

    # 健康检查间隔（秒）
    _HEALTH_CHECK_INTERVAL = 30.0

    def __init__(self) -> None:
        self._hotkeys: Dict[str, HotkeyCallback] = {}  # 热键组合 → 回调
        self._hooks = []      # keyboard.add_hotkey 返回的 hook 句柄
        self._raw_hooks = []  # keyboard.on_press/on_release 返回的 hook 句柄
        self._running = False
        self._lock = threading.Lock()
        self._health_thread: Optional[threading.Thread] = None
        self._stop_event = threading.Event()
        self._native_thread: Optional[threading.Thread] = None
        self._native_thread_id = 0
        self._native_ready = threading.Event()
        self._native_error = ""

    def register(self, combo: str, callback: HotkeyCallback) -> None:
        """注册一个全局热键（press 触发，适合 toggle 类热键）。

        如果热键已注册，会替换原有回调。

        Args:
            combo: 热键组合字符串，如 "ctrl+alt+m"
            callback: 触发时调用的函数（无参数）
        """
        with self._lock:
            self._hotkeys[combo] = callback
            if self._running:
                self._bind(combo, callback)
        logger.debug("已注册热键: %s", combo)

    def unregister(self, combo: str) -> None:
        """解除指定热键的注册。"""
        with self._lock:
            if combo in self._hotkeys:
                del self._hotkeys[combo]
                logger.debug("已解除热键: %s", combo)

    def register_raw_hook(self, hook_fn: Callable) -> None:
        """注册原始键盘 hook（供 PushToTalkHotkey 使用）。

        hook_fn 接受一个 keyboard.KeyboardEvent 参数。
        需在 start() 之前调用。

        Args:
            hook_fn: keyboard.hook() 风格的回调函数
        """
        with self._lock:
            self._raw_hooks.append(hook_fn)

    def start(self) -> None:
        """开始监听所有已注册的热键。"""
        if sys.platform == "win32" and not self._raw_hooks:
            self._start_native_windows()
            logger.info("Windows 原生低层热键监听已启动，共监听 %d 个热键", len(self._hotkeys))
            return
        try:
            import keyboard as _kb
            self._kb = _kb
        except ModuleNotFoundError as e:
            if getattr(e, "name", None) == "keyboard":
                raise ImportError(
                    "keyboard 未安装，请运行: pip install keyboard"
                ) from e
            raise ImportError(f"keyboard 导入失败: {e}") from e
        except ImportError as e:
            raise ImportError(f"keyboard 导入失败: {e}") from e

        with self._lock:
            if self._running:
                logger.warning("HotkeyManager 已在运行，忽略重复 start()")
                return
            self._running = True
            self._stop_event.clear()
            try:
                for combo, callback in self._hotkeys.items():
                    self._bind(combo, callback)
                for hook_fn in self._raw_hooks:
                    self._kb.hook(hook_fn, suppress=False)
            except Exception:
                try:
                    self._kb.unhook_all()
                except Exception:
                    pass
                self._hooks.clear()
                self._running = False
                raise

        # 启动钩子健康检查线程
        self._health_thread = threading.Thread(
            target=self._health_check_loop,
            daemon=True,
            name="hotkey-health-check",
        )
        self._health_thread.start()

        logger.info(
            "热键监听已启动，共注册 %d 个热键 + %d 个原始 hook",
            len(self._hotkeys),
            len(self._raw_hooks),
        )

    def stop(self) -> None:
        """停止监听并解除所有热键注册。"""
        self._stop_event.set()
        if self._native_thread is not None:
            try:
                import ctypes
                if self._native_thread_id:
                    ctypes.windll.user32.PostThreadMessageW(self._native_thread_id, 0x0012, 0, 0)
            except Exception as exc:
                logger.debug("停止 Windows 原生热键消息泵失败: %s", exc)
            if self._native_thread is not threading.current_thread():
                self._native_thread.join(timeout=3.0)
            self._native_thread = None
            self._native_thread_id = 0
            self._running = False
            logger.info("Windows 原生热键监听已停止")
            return
        with self._lock:
            if not self._running:
                return
            try:
                self._kb.unhook_all()
            except Exception as e:
                logger.error("解除热键失败: %s", e)
            self._hooks.clear()
            self._running = False
        logger.info("热键监听已停止")

    def _start_native_windows(self) -> None:
        """Install a non-suppressing WH_KEYBOARD_LL hook on a message-pump thread."""
        if self._running:
            return
        self._native_ready.clear()
        self._native_error = ""
        callbacks = list(self._hotkeys.items())

        def _message_loop() -> None:
            import ctypes
            from ctypes import wintypes

            user32 = ctypes.windll.user32
            kernel32 = ctypes.windll.kernel32
            self._native_thread_id = int(kernel32.GetCurrentThreadId())
            # Ensure PostThreadMessage(WM_QUIT) can reliably stop this thread.
            bootstrap_msg = wintypes.MSG()
            user32.PeekMessageW(ctypes.byref(bootstrap_msg), None, 0, 0, 0x0000)
            keyboard_hook = None
            hook_proc = None
            registered: list[int] = []
            try:
                specs: list[tuple[int, int]] = []
                for index, (combo, callback) in enumerate(callbacks):
                    if combo.lower() in {"esc", "escape"}:
                        specs.append((0, 0x1B))
                        continue
                    modifiers, vk = _native_hotkey_parts(combo)
                    # Keep RegisterHotKey only to reserve the combination and
                    # detect conflicts. WM_HOTKEY delivery is unreliable on
                    # this machine; the low-level hook performs dispatch.
                    hotkey_id = 0xB000 + index
                    if not user32.RegisterHotKey(None, hotkey_id, modifiers, vk):
                        raise RuntimeError(f"快捷键 {combo} 已被 Windows 或其他程序占用")
                    registered.append(hotkey_id)
                    specs.append((modifiers & 0x000F, vk))

                class KBDLLHOOKSTRUCT(ctypes.Structure):
                    _fields_ = [
                        ("vkCode", wintypes.DWORD), ("scanCode", wintypes.DWORD),
                        ("flags", wintypes.DWORD), ("time", wintypes.DWORD),
                        ("dwExtraInfo", ctypes.c_void_p),
                    ]

                matcher = _NativeHotkeyMatcher(specs)
                HOOKPROC = ctypes.WINFUNCTYPE(
                    ctypes.c_ssize_t, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM
                )
                user32.SetWindowsHookExW.argtypes = [
                    ctypes.c_int, HOOKPROC, ctypes.c_void_p, wintypes.DWORD,
                ]
                user32.SetWindowsHookExW.restype = ctypes.c_void_p
                user32.CallNextHookEx.argtypes = [
                    ctypes.c_void_p, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM,
                ]
                user32.CallNextHookEx.restype = ctypes.c_ssize_t
                user32.UnhookWindowsHookEx.argtypes = [ctypes.c_void_p]

                @HOOKPROC
                def _keyboard_proc(code, wparam, lparam):
                    if code >= 0:
                        info = ctypes.cast(lparam, ctypes.POINTER(KBDLLHOOKSTRUCT)).contents
                        message = int(wparam)
                        if message in (0x0100, 0x0104, 0x0101, 0x0105):
                            matched = matcher.feed(
                                int(info.vkCode),
                                message in (0x0100, 0x0104),
                                alt_down=bool(int(info.flags) & 0x20),
                            )
                            for index in matched:
                                threading.Thread(
                                    target=callbacks[index][1],
                                    daemon=True,
                                    name=f"hotkey-{index}",
                                ).start()
                    return user32.CallNextHookEx(None, code, wparam, lparam)

                hook_proc = _keyboard_proc
                keyboard_hook = user32.SetWindowsHookExW(13, hook_proc, None, 0)
                if not keyboard_hook:
                    raise RuntimeError("Windows 低层键盘监听注册失败")
                self._running = True
                self._native_ready.set()
                msg = wintypes.MSG()
                while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                    user32.TranslateMessage(ctypes.byref(msg))
                    user32.DispatchMessageW(ctypes.byref(msg))
            except Exception as exc:
                self._native_error = str(exc)
                self._native_ready.set()
            finally:
                if keyboard_hook:
                    user32.UnhookWindowsHookEx(keyboard_hook)
                for hotkey_id in registered:
                    user32.UnregisterHotKey(None, hotkey_id)
                self._running = False

        self._native_thread = threading.Thread(
            target=_message_loop,
            daemon=True,
            name="win32-hotkey-pump",
        )
        self._native_thread.start()
        if not self._native_ready.wait(timeout=3.0):
            self.stop()
            raise RuntimeError("Windows 热键消息泵启动超时")
        if self._native_error:
            self.stop()
            raise RuntimeError(self._native_error)

    def _health_check_loop(self) -> None:
        """定期检查 keyboard 库的钩子线程是否仍在工作，失效时自动重注册。

        keyboard 库的 _winkeyboard.listen() 使用消息泵循环：
            while not GetMessage(msg, 0, 0, 0):
                TranslateMessage(msg)
                DispatchMessage(msg)
        该循环在收到第一条正常消息后就会退出（GetMessage 返回正数时
        not 正数 = False），导致钩子线程失去消息泵。Windows 会在
        一段时间后静默移除没有消息泵的低级键盘钩子（MSDN 文档说明）。

        健康检查通过检测 keyboard 库内部 listening_thread 的存活状态
        来判断钩子是否失效，失效时重新注册所有热键。
        """
        while not self._stop_event.is_set():
            self._stop_event.wait(timeout=self._HEALTH_CHECK_INTERVAL)
            if self._stop_event.is_set():
                return
            if not self._running:
                return
            try:
                self._check_and_restore_hooks()
            except Exception as e:
                logger.debug("钩子健康检查异常: %s", e)

    def _check_and_restore_hooks(self) -> None:
        """检查钩子是否存活，失效时重新注册所有热键。"""
        try:
            # keyboard 库内部维护了一个 _listener 单例，
            # 其 listening_thread 是运行消息泵的线程。
            # 如果该线程已退出，说明消息泵已停止，钩子很可能已被 Windows 移除。
            listener = getattr(self._kb, '_listener', None)
            if listener is None:
                return

            listening_thread = getattr(listener, 'listening_thread', None)
            if listening_thread is None:
                return

            if listening_thread.is_alive():
                return  # 钩子线程仍在运行，无需恢复

            # 钩子线程已退出，需要重新注册
            # 关键：必须将 listening 标志重置为 False，
            # 否则 start_if_necessary() 会认为已在监听而跳过线程创建。
            listener.listening = False

            logger.warning(
                "keyboard 库钩子线程已退出（消息泵 bug），正在重新注册所有热键..."
            )
            self._rebind_all()

        except Exception as e:
            logger.debug("钩子健康检查失败: %s", e)

    def _rebind_all(self) -> None:
        """重新绑定所有热键（先清除旧的，再重新注册）。"""
        with self._lock:
            if not self._running:
                return
            try:
                self._kb.unhook_all()
            except Exception as e:
                logger.debug("清除旧热钩子失败: %s", e)
            self._hooks.clear()

            # 重新注册所有热键
            for combo, callback in self._hotkeys.items():
                self._bind(combo, callback)
            for hook_fn in self._raw_hooks:
                self._kb.hook(hook_fn, suppress=False)

        logger.info("所有热键已重新注册（钩子恢复完成）")

    def _bind(self, combo: str, callback: HotkeyCallback) -> None:
        """内部方法：绑定单个 add_hotkey 热键。"""
        try:
            hook = self._kb.add_hotkey(combo, callback, suppress=True)
            self._hooks.append(hook)
        except Exception as e:
            logger.error("绑定热键 %s 失败: %s", combo, e)
            raise RuntimeError(f"快捷键 {combo} 注册失败，可能与其他程序冲突") from e

    @property
    def is_running(self) -> bool:
        """是否正在监听热键。"""
        return self._running

    def __repr__(self) -> str:
        status = "运行中" if self._running else "已停止"
        return f"HotkeyManager({status}, {len(self._hotkeys)} 个热键)"


# ──────────────────────────────────────────────────────────────────────
# Push-to-Talk 热键控制器（主力，v1.2+）
# ──────────────────────────────────────────────────────────────────────

class PushToTalkHotkey:
    """Push-to-Talk 录音热键控制器。

    按住热键 → 触发 on_start（只触发一次，防抖）
    松开热键 → 触发 on_stop

    支持修饰键组合，如 "alt+semicolon"。
    内部使用 keyboard.hook 监听原始键事件，而非 add_hotkey，
    以便区分 press / release。

    使用示例::

        ptt = PushToTalkHotkey(
            combo="alt+semicolon",
            on_start=lambda: print("开始录音"),
            on_stop=lambda: print("停止录音"),
        )
        manager.register_raw_hook(ptt.handle_event)
        manager.start()
    """

    # keyboard 库中修饰键的标准名称
    _MODIFIER_NAMES: Dict[str, Set[str]] = {
        "alt":   {"alt", "left alt", "right alt", "alt gr"},
        "ctrl":  {"ctrl", "left ctrl", "right ctrl"},
        "shift": {"shift", "left shift", "right shift"},
        "win":   {"windows", "left windows", "right windows"},
    }

    def __init__(
        self,
        combo: str,
        on_start: HotkeyCallback,
        on_stop: HotkeyCallback,
    ) -> None:
        """初始化 PTT 热键。

        Args:
            combo: 热键组合，如 "alt+semicolon" 或 "ctrl+alt+r"
                   最后一段为主键，前面均为修饰键。
            on_start: 按下时的回调（只触发一次）
            on_stop:  松开时的回调
        """
        self.combo = combo
        self._on_start = on_start
        self._on_stop = on_stop

        # 解析 combo
        parts = [p.strip().lower() for p in combo.split("+")]
        self._main_key: str = parts[-1]          # 主键名，如 "semicolon" / "r"
        self._modifiers: list[str] = parts[:-1]  # 修饰键列表，如 ["alt"]

        # 状态
        self._recording = False   # 当前是否在录音
        self._lock = threading.Lock()
        self._watcher_thread: Optional[threading.Thread] = None

        logger.debug(
            "PTT 热键初始化: 主键=%s, 修饰键=%s",
            self._main_key,
            self._modifiers,
        )

    # ── 公开属性 ──────────────────────────────────────────────────

    @property
    def is_recording(self) -> bool:
        return self._recording

    def reset(self) -> None:
        """强制重置录音状态（外部中断后调用）。"""
        with self._lock:
            self._recording = False

    # ── 核心事件处理 ──────────────────────────────────────────────

    def handle_event(self, event) -> None:
        """keyboard.hook 回调，处理所有键盘事件。

        Args:
            event: keyboard.KeyboardEvent
        """
        if event.event_type == "down":
            # 仅在主键按下且修饰键满足时开始录音。
            if self._is_main_key(event) and self._modifiers_held():
                self._on_key_down()
            return

        if event.event_type == "up":
            # 录音期间，只要主键或任一必需修饰键松开，就立刻停止。
            if self.is_recording and (
                self._is_main_key(event) or self._is_required_modifier_key(event)
            ):
                self._on_key_up()

    def _on_key_down(self) -> None:
        """主键按下：防抖，只在未录音时触发 on_start。"""
        with self._lock:
            if self._recording:
                # 按住不放会持续触发 down 事件，忽略
                return
            self._recording = True
            logger.debug("PTT: 按下 → 开始录音")

        self._start_release_watcher()
        threading.Thread(target=self._on_start, daemon=True).start()

    def _on_key_up(self) -> None:
        """主键松开：触发 on_stop。"""
        with self._lock:
            if not self._recording:
                # 已被外部 reset（如 Esc 中断），忽略
                return
            self._recording = False
            logger.debug("PTT: 松开 → 停止录音")

        threading.Thread(target=self._on_stop, daemon=True).start()

    def _start_release_watcher(self) -> None:
        """启动按键释放兜底检测，避免漏掉 keyup 导致一直录音。"""
        with self._lock:
            if self._watcher_thread and self._watcher_thread.is_alive():
                return

        def _watch() -> None:
            try:
                import keyboard as _kb
            except Exception:
                return

            while True:
                with self._lock:
                    if not self._recording:
                        return

                try:
                    main_pressed = _kb.is_pressed(self._main_key)
                except Exception:
                    main_pressed = False

                if not main_pressed or not self._modifiers_held():
                    logger.debug("PTT: 轮询检测到按键已松开 → 停止录音")
                    self._on_key_up()
                    return

                time.sleep(0.02)

        self._watcher_thread = threading.Thread(
            target=_watch,
            daemon=True,
            name="ptt-release-watch",
        )
        self._watcher_thread.start()

    # ── 辅助方法 ──────────────────────────────────────────────────

    def _is_main_key(self, event) -> bool:
        """判断事件是否对应主键。"""
        name = (event.name or "").lower()
        return name == self._main_key

    def _is_required_modifier_key(self, event) -> bool:
        """判断事件是否对应任一必需修饰键。"""
        name = (event.name or "").lower()
        for mod in self._modifiers:
            aliases = self._MODIFIER_NAMES.get(mod, {mod})
            if name in aliases:
                return True
        return False

    def _modifiers_held(self) -> bool:
        """检查所有要求的修饰键是否被按住。"""
        try:
            import keyboard as _kb
            for mod in self._modifiers:
                aliases = self._MODIFIER_NAMES.get(mod, {mod})
                if not any(_kb.is_pressed(alias) for alias in aliases):
                    return False
            return True
        except Exception:
            return False


# ──────────────────────────────────────────────────────────────────────
# Toggle 热键控制器（兼容保留，v1.1 及之前行为）
# ──────────────────────────────────────────────────────────────────────

class ToggleRecordHotkey:
    """Toggle 录音热键控制器（兼容保留）。

    封装 toggle 模式逻辑：
    - 按一次热键 → 触发 on_start 回调
    - 再按一次 → 触发 on_stop 回调

    使用示例::

        toggle = ToggleRecordHotkey(
            combo="ctrl+alt+r",
            on_start=lambda: print("开始录音"),
            on_stop=lambda: print("停止录音"),
        )
        manager.register(toggle.combo, toggle.handle)
    """

    def __init__(
        self,
        combo: str,
        on_start: HotkeyCallback,
        on_stop: HotkeyCallback,
    ) -> None:
        self.combo = combo
        self._on_start = on_start
        self._on_stop = on_stop
        self._recording = False
        self._lock = threading.Lock()

    def handle(self) -> None:
        """处理热键触发事件（注册到 HotkeyManager 的实际回调）。"""
        with self._lock:
            if self._recording:
                self._recording = False
                logger.debug("Toggle: 停止录音")
                threading.Thread(target=self._on_stop, daemon=True).start()
            else:
                self._recording = True
                logger.debug("Toggle: 开始录音")
                threading.Thread(target=self._on_start, daemon=True).start()

    def reset(self) -> None:
        """重置 toggle 状态（如录音被强制中断后调用）。"""
        with self._lock:
            self._recording = False

    @property
    def is_recording(self) -> bool:
        return self._recording
