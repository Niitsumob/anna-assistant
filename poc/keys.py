"""直接用 Win32 SendInput 发键盘事件（绕开 MaaFramework）。

为什么要自己写（2026-12-08）：
  实测技能键（字母 A/S/D/F…）能正常触发，但**方向键完全没反应**，
  角色一步都不动。怀疑是框架发方向键时没带「扩展键」标志
  （KEYEVENTF_EXTENDEDKEY）。

  Windows 上方向键是「扩展键」，必须带这个标志，否则会被当成小键盘数字。
  这个模块自己拼 INPUT 结构，可以精确控制标志位。

用法：
    from keys import press, down, up, tap
    down("LEFT"); sleep(2); up("LEFT")
"""

from __future__ import annotations

import ctypes
import os
import time
from ctypes import wintypes

# ---------------------------------------------------------------- Win32 定义

INPUT_KEYBOARD = 1
KEYEVENTF_EXTENDEDKEY = 0x0001
KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_SCANCODE = 0x0008
MAPVK_VK_TO_VSC = 0

ULONG_PTR = ctypes.POINTER(ctypes.c_ulong)


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", wintypes.WORD),
        ("wScan", wintypes.WORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class _INPUTUNION(ctypes.Union):
    _fields_ = [
        ("ki", KEYBDINPUT),
        ("padding", ctypes.c_byte * 32),
    ]


class INPUT(ctypes.Structure):
    _anonymous_ = ("u",)
    _fields_ = [
        ("type", wintypes.DWORD),
        ("u", _INPUTUNION),
    ]


_user32 = ctypes.WinDLL("user32", use_last_error=True)
_SendInput = _user32.SendInput
_SendInput.argtypes = (wintypes.UINT, ctypes.POINTER(INPUT), ctypes.c_int)
_SendInput.restype = wintypes.UINT

_MapVirtualKey = _user32.MapVirtualKeyW
_MapVirtualKey.argtypes = (wintypes.UINT, wintypes.UINT)
_MapVirtualKey.restype = wintypes.UINT


def _scancode(vk: int) -> int:
    """取虚拟键对应的硬件扫描码。

    **为什么必须带扫描码（2026-12-08 实测）**：
      封印者用 DirectInput 读键盘，只认扫描码，不认虚拟键码。
      只填 wVk、wScan=0 时，字母键有时能过（框架可能补了），
      但方向键完全没反应 —— 角色一步都不动。
    """
    try:
        return int(_MapVirtualKey(vk, MAPVK_VK_TO_VSC)) & 0xFF
    except Exception:  # noqa: BLE001
        return 0


# ---------------------------------------------------------------- 窗口焦点
#
# **第二个必踩的坑**：游戏窗口不是前台窗口时，键盘事件会被别的前台窗口吃掉。
# 鼠标点击在 Seize 模式下会顺带把游戏顶到前台，所以「点按钮」一直好用；
# 但刷图循环里连着几轮不点鼠标，焦点一旦丢了，方向键就全部失效 ——
# 表现就是「技能朝向乱、角色不跑」。
#
# 所以每次发键之前都确保一次前台。

_TARGET_HWND: int | None = None
_LAST_FOCUS: float = 0.0
_FOCUS_INTERVAL = 0.45          # 最多每 0.45 秒抢一次焦点，别太频繁

_user32.SetForegroundWindow.argtypes = (wintypes.HWND,)
_user32.SetForegroundWindow.restype = wintypes.BOOL
_user32.GetForegroundWindow.restype = wintypes.HWND
_user32.BringWindowToTop.argtypes = (wintypes.HWND,)
_user32.IsIconic.argtypes = (wintypes.HWND,)
_user32.ShowWindow.argtypes = (wintypes.HWND, ctypes.c_int)


def set_target(hwnd: int) -> None:
    """告诉本模块游戏窗口是谁。"""
    global _TARGET_HWND
    _TARGET_HWND = int(hwnd)
    ensure_focus(force=True)


def target() -> int | None:
    return _TARGET_HWND


def window_exists(hwnd: int) -> bool:
    return bool(_user32.IsWindow(wintypes.HWND(hwnd)))


def is_foreground(hwnd: int) -> bool:
    return bool(hwnd and _user32.GetForegroundWindow() == hwnd
                and not _user32.IsIconic(wintypes.HWND(hwnd)))


def ensure_focus(force: bool = False) -> bool:
    """确保游戏窗口在前台。返回当前是否在前台。"""
    global _LAST_FOCUS
    if _TARGET_HWND is None:
        return False
    now = time.monotonic()
    if not force and now - _LAST_FOCUS < _FOCUS_INTERVAL:
        return True
    _LAST_FOCUS = now
    try:
        hwnd = wintypes.HWND(_TARGET_HWND)
        if _user32.IsIconic(hwnd):
            _user32.ShowWindow(hwnd, 9)      # SW_RESTORE
        _user32.ShowWindow(hwnd, 5)          # SW_SHOW
        _user32.BringWindowToTop(hwnd)
        _user32.SetForegroundWindow(hwnd)
        return int(_user32.GetForegroundWindow()) == _TARGET_HWND
    except Exception:  # noqa: BLE001
        return False


# ---------------------------------------------------------------- 键表

VK = {
    # 方向（这些是扩展键）
    "UP": 0x26, "DOWN": 0x28, "LEFT": 0x25, "RIGHT": 0x27,
    # 小键盘方向（非扩展键）
    "NUMPAD_UP": 0x68, "NUMPAD_DOWN": 0x62,
    "NUMPAD_LEFT": 0x64, "NUMPAD_RIGHT": 0x66,
    # 字母
    "A": 0x41, "B": 0x42, "C": 0x43, "D": 0x44, "E": 0x45, "F": 0x46,
    "G": 0x47, "H": 0x48, "I": 0x49, "J": 0x4A, "K": 0x4B, "L": 0x4C,
    "M": 0x4D, "N": 0x4E, "O": 0x4F, "P": 0x50, "Q": 0x51, "R": 0x52,
    "S": 0x53, "T": 0x54, "U": 0x55, "V": 0x56, "W": 0x57, "X": 0x58,
    "Y": 0x59, "Z": 0x5A,
    # 主键盘数字（0~9）
    "0": 0x30, "1": 0x31, "2": 0x32, "3": 0x33, "4": 0x34,
    "5": 0x35, "6": 0x36, "7": 0x37, "8": 0x38, "9": 0x39,
    # 功能键 F1~F12
    "F1": 0x70, "F2": 0x71, "F3": 0x72, "F4": 0x73, "F5": 0x74,
    "F6": 0x75, "F7": 0x76, "F8": 0x77, "F9": 0x78, "F10": 0x79,
    "F11": 0x7A, "F12": 0x7B,
    # 编辑 / 导航
    "INSERT": 0x2D, "DELETE": 0x2E, "HOME": 0x24, "END": 0x23,
    "PAGEUP": 0x21, "PAGEDOWN": 0x22,
    "NUM_LOCK": 0x90, "SCROLL_LOCK": 0x91,
    "BACKSPACE": 0x08,
    # 标点（主键盘区）
    "`": 0xC0, "-": 0xBD, "=": 0xBB, "[": 0xDB, "]": 0xDD,
    "\\": 0xDC, ";": 0xBA, "'": 0xDE, ",": 0xBC, ".": 0xBE, "/": 0xBF,
    # 其他
    "SPACE": 0x20, "TAB": 0x09, "ENTER": 0x0D, "ESC": 0x1B,
    "SHIFT": 0x10, "CTRL": 0x11, "ALT": 0x12,
    "NUMPAD_0": 0x60, "NUMPAD_1": 0x61, "NUMPAD_2": 0x62, "NUMPAD_3": 0x63,
    "NUMPAD_4": 0x64, "NUMPAD_5": 0x65, "NUMPAD_6": 0x66, "NUMPAD_7": 0x67,
    "NUMPAD_8": 0x68, "NUMPAD_9": 0x69, "NUMPAD_MUL": 0x6A,
    "NUMPAD_PLUS": 0x6B, "NUMPAD_MINUS": 0x6D, "NUMPAD_DOT": 0x6E,
    "NUMLOCK": 0x90, "NUMPAD_DIV": 0x6F, "NUMPAD_ENTER": 0x0D,
}

#: 用户可能输入的同义写法 → 规范键名
_ALIASES = {
    "ESCAPE": "ESC", "RETURN": "ENTER", "SPACEBAR": "SPACE",
    "UP_ARROW": "UP", "DOWN_ARROW": "DOWN", "LEFT_ARROW": "LEFT",
    "RIGHT_ARROW": "RIGHT", "CONTROL": "CTRL", "WIN": "LWIN",
    "LWIN": "LWIN",
    # 技能栏沿用游戏的短标签，兼容已保存的标定。
    **{f"{prefix}{i}": f"NUMPAD_{i}"
       for prefix in ("NUM", "NUM_", "NUMPAD") for i in range(10)},
    "NUM+": "NUMPAD_PLUS", "NUM-": "NUMPAD_MINUS",
    "NUM*": "NUMPAD_MUL", "NUM.": "NUMPAD_DOT",
    "BACKSLASH": "\\", "SLASH": "/", "SEMICOLON": ";", "COMMA": ",",
    "PERIOD": ".", "DOT": ".", "APOSTROPHE": "'", "GRAVE": "`",
    # 技能栏最后一格的键位标签叫「NUM /」= **小键盘除号**，不是主键盘 /
    # （2026-12-14：按主键盘 / 不释放技能，NUMPAD_DIV 才是）
    "NUM/": "NUMPAD_DIV", "NUM_/": "NUMPAD_DIV", "NUMSLASH": "NUMPAD_DIV",
    "LEFTBRACKET": "[", "RIGHTBRACKET": "]",
    "MINUS": "-", "EQUALS": "=",
}


def normalize_key(name) -> str | None:
    """把用户输入的键名收敛成 `VK` 里的规范写法；认不出返回 None。

    支持：`a` / `A`（字母自动大写）、`F9`、`up`、`Space`、`NumLock`、
    `PAGE_UP`、单字符标点（`,`、`/` 等）。
    """
    if name is None:
        return None
    s = str(name).strip()
    if not s:
        return None
    if len(s) == 1:
        s = s.upper()
        return s if s in VK else None
    # 先识别 NUM-，避免把减号当作分隔符。
    u = s.upper()
    if u in _ALIASES:
        return _ALIASES[u]
    u = u.replace(" ", "_").replace("-", "_")
    u = _ALIASES.get(u, u)
    if u in VK:
        return u
    # NumLock / PageUp 这类不带下划线的写法
    squeezed = u.replace("_", "")
    for k in VK:
        if k.replace("_", "") == squeezed:
            return k
    return None


def key_help() -> list[str]:
    """界面上「这个键叫什么」的提示用。"""
    return sorted(VK)

# 这些键在 Windows 上属于扩展键，必须带标志
_EXTENDED = {
    0x26, 0x28, 0x25, 0x27,          # 方向键
    0x2D, 0x2E,                       # Insert / Delete
    0x24, 0x23, 0x21, 0x22,           # Home / End / PageUp / PageDown
    0x90, 0x91,                       # NumLock / ScrollLock
    0x5B, 0x5C, 0x5D,                 # 左 Win / 右 Win / Apps
    0xA3, 0xA5,                       # 右 Ctrl / 右 Alt
    # 小键盘运算符中只有除号的扫描码带 E0 前缀。
    # 2026-12-14 踩过：NUMPAD_DIV 和主键盘 / 扫描码都是 0x35，不加标志时游戏
    # 只认成主键盘 /，技能栏里绑了小键盘 / 的技能怎么按都不出来。
    0x6F,                             # 小键盘 /
    0x0D,                             # 小键盘 Enter（与主键盘 Enter 区分）
}


def _vk(name_or_code) -> int | None:
    if isinstance(name_or_code, int):
        return name_or_code
    s = normalize_key(name_or_code)
    return VK.get(s) if s else None


def _send(vk: int, keyup: bool, with_scancode: bool = True) -> bool:
    ensure_focus()
    flags = 0
    if keyup:
        flags |= KEYEVENTF_KEYUP
    # 训练场 ZeroTwo 实测：带 E0 的 NumLock 只切换系统状态，
    # 游戏技能栏接受无 E0 的 0x45 扫描码。按下和松开使用同一编码。
    if vk == VK["NUMLOCK"] and with_scancode:
        flags |= KEYEVENTF_SCANCODE
        vk, scan = 0, 0x45
    else:
        if vk in _EXTENDED:
            flags |= KEYEVENTF_EXTENDEDKEY
        scan = _scancode(vk) if with_scancode else 0
    inp = INPUT()
    inp.type = INPUT_KEYBOARD
    inp.ki = KEYBDINPUT(wVk=vk, wScan=scan, dwFlags=flags,
                        time=0, dwExtraInfo=None)
    n = _SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))
    return n == 1


def down(key, with_scancode: bool = True) -> bool:
    vk = _vk(key)
    # 子进程被强制终止时 finally 不执行，父进程负责补松未释放的键。
    if vk and os.environ.get("ANNA_TRACK_KEYS") == "1":
        print(f"@anna-down {vk}", flush=True)
    return bool(vk) and _send(vk, False, with_scancode)


def up(key, with_scancode: bool = True) -> bool:
    vk = _vk(key)
    ok = bool(vk) and _send(vk, True, with_scancode)
    if ok and os.environ.get("ANNA_TRACK_KEYS") == "1":
        print(f"@anna-up {vk}", flush=True)
    return ok


def tap(key, hold_ms: int = 30, with_scancode: bool = True) -> bool:
    vk = _vk(key)
    if not vk:
        return False
    ok = down(vk, with_scancode)
    time.sleep(hold_ms / 1000)
    ok = up(vk, with_scancode) and ok
    return ok


def double_tap_hold(key, gap: float = 0.07, settle: float = 0.05,
                    with_scancode: bool = True) -> bool:
    """双击进入跑步，然后一直按住。"""
    vk = _vk(key)
    if not vk:
        return False
    _send(vk, False, with_scancode)
    _send(vk, True, with_scancode)
    time.sleep(gap)
    _send(vk, False, with_scancode)
    _send(vk, True, with_scancode)
    time.sleep(settle)
    _send(vk, False, with_scancode)
    return True


def numlock_on() -> bool:
    """NumLock 当前是不是开的。"""
    try:
        return bool(_user32.GetKeyState(0x90) & 1)
    except Exception:  # noqa: BLE001
        return False


if __name__ == "__main__":
    print("NumLock:", "开" if numlock_on() else "关")
    print("已知键数:", len(VK))
    print("扩展键:", sorted(hex(v) for v in _EXTENDED))
