"""全局强制中止热键（系统级，游戏在前台也能触发）。

需求（用户 2026-12-13）：跑图时游戏是全屏前台、界面在后台，
「停止」按钮点不到。要一个**任何情况下都能按下**的中止键。

实现用 Win32 `RegisterHotKey` + `QAbstractNativeEventFilter`：
- `RegisterHotKey(None, id, mods, vk)` 注册系统全局热键；
- `WM_HOTKEY` 消息走 Qt 的事件循环（`QApplication` 装一个 native event filter）；
- 界面没崩、事件循环没卡住时一定能收到 —— 这正是「程序卡住时人救场」的场景。

热键默认 **F9**（用户可在 `ui_config.json` 的 `hotkey` 里改，格式如 "F9" / "Ctrl+F9"）。
**注意**：程序内部自己发出的合成按键（SendInput）不会触发全局热键，只有真人按键才会。

跑法：由 `tools/ui/app.py` 在启动时安装；单测见 `python -m tools.ui.hotkey` 的 `_selftest`。
"""

from __future__ import annotations

import ctypes
from ctypes import wintypes

from PySide6.QtCore import QAbstractNativeEventFilter, QObject, Qt, Signal

user32 = ctypes.windll.user32

WM_HOTKEY = 0x0312
MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_NOREPEAT = 0x4000

#: 支持的修饰键写法
_MODS = {"CTRL": MOD_CONTROL, "CONTROL": MOD_CONTROL,
         "ALT": MOD_ALT, "SHIFT": MOD_SHIFT}

#: 常用虚拟键码
_VK = {
    "F1": 0x70, "F2": 0x71, "F3": 0x72, "F4": 0x73, "F5": 0x74, "F6": 0x75,
    "F7": 0x76, "F8": 0x77, "F9": 0x78, "F10": 0x79, "F11": 0x7A, "F12": 0x7B,
    "ESC": 0x1B, "ESCAPE": 0x1B, "PAUSE": 0x13, "SCROLLLOCK": 0x91,
    "HOME": 0x24, "END": 0x23, "INSERT": 0x2D, "DELETE": 0x2E,
}


def parse_hotkey(text: str) -> tuple[int, int] | None:
    """`"F9"` / `"Ctrl+F9"` / `"alt+shift+f10"` → (mods, vk)；认不出返回 None。"""
    if not isinstance(text, str) or not text.strip():
        return None
    parts = [p.strip().upper() for p in text.replace("＋", "+").split("+") if p.strip()]
    if not parts:
        return None
    mods = 0
    vk = None
    for p in parts:
        if p in _MODS:
            mods |= _MODS[p]
        elif p in _VK:
            vk = _VK[p]
        elif len(p) == 1 and (p.isalnum()):
            vk = ord(p)                   # 单个字母/数字
    if vk is None:
        return None
    return mods | MOD_NOREPEAT, vk


class _HotkeyFilter(QAbstractNativeEventFilter):
    """把 WM_HOTKEY 转成 Qt 信号（线程安全地投递给主窗口）。"""

    def __init__(self, owner: "GlobalHotkey"):
        super().__init__()
        self._owner = owner

    def nativeEventFilter(self, event_type, message):  # noqa: N802
        try:
            msg = wintypes.MSG.from_address(int(message))
            if msg.message == WM_HOTKEY and int(msg.wParam) == self._owner._id:
                self._owner.pressed.emit()
        except Exception:  # noqa: BLE001
            pass
        return False, 0


class GlobalHotkey(QObject):
    """全局热键注册器。`register()` 成功后才生效，失败（被占用等）返回 False。"""

    pressed = Signal()

    _next_id = 0xC001

    def __init__(self, spec: str = "F9", parent: QObject | None = None):
        super().__init__(parent)
        self.spec = spec
        self._id = GlobalHotkey._next_id
        GlobalHotkey._next_id += 1
        self._filter: _HotkeyFilter | None = None
        self.ok = False

    def register(self, app) -> bool:
        """注册热键并装事件过滤器；`app` 是 QApplication。"""
        self.unregister(app)
        parsed = parse_hotkey(self.spec)
        if parsed is None:
            return False
        mods, vk = parsed
        if not user32.RegisterHotKey(None, self._id, mods, vk):
            return False
        self._filter = _HotkeyFilter(self)
        app.installNativeEventFilter(self._filter)
        self.ok = True
        return True

    def unregister(self, app=None) -> None:
        if self.ok:
            try:
                user32.UnregisterHotKey(None, self._id)
            except Exception:  # noqa: BLE001
                pass
            self.ok = False
        if self._filter is not None and app is not None:
            try:
                app.removeNativeEventFilter(self._filter)
            except Exception:  # noqa: BLE001
                pass
            self._filter = None


def _selftest() -> int:
    """热键解析的离线自测（不注册、不需要窗口）。"""
    fails = 0

    def check(name, cond, extra=""):
        nonlocal fails
        if cond:
            print(f"  [ok] {name}")
        else:
            fails += 1
            print(f"  [FAIL] {name} {extra}")

    check("F9", parse_hotkey("F9") == (MOD_NOREPEAT, 0x78), parse_hotkey("F9"))
    check("Ctrl+F9", parse_hotkey("Ctrl+F9") ==
          (MOD_CONTROL | MOD_NOREPEAT, 0x78), parse_hotkey("Ctrl+F9"))
    check("alt + shift + f10（空格、大小写都认）",
          parse_hotkey("alt + shift + f10") ==
          (MOD_ALT | MOD_SHIFT | MOD_NOREPEAT, 0x79), parse_hotkey("alt + shift + f10"))
    check("单字母 K", parse_hotkey("K") == (MOD_NOREPEAT, ord("K")), parse_hotkey("K"))
    check("空串/乱码返回 None",
          parse_hotkey("") is None and parse_hotkey("??") is None)
    print(f"\n{'全部通过' if fails == 0 else f'{fails} 个失败'}")
    return fails


if __name__ == "__main__":
    raise SystemExit(_selftest())
