"""键盘输入。

封印者用 DirectInput 读键盘，只认硬件扫描码。下面这些做法都是旧项目进游戏试出来的
（括号里是当时的日期），这里原样带入，改动要有实测记录支持：

- 每个按键事件都带扫描码；方向键等扩展键必须带扩展标志，否则被当成小键盘数字，
  角色一步不动（2026-12-08）。
- 小键盘除号和主键盘斜杠的扫描码相同，靠扩展标志区分。技能栏最后一格绑的是
  小键盘除号（2026-12-14）。
- NumLock 只发扫描码 0x45、不带扩展标志。带扩展标志时只切换系统状态，游戏技能栏
  不认（训练场实测）。
- 游戏窗口不在前台时，按键会落进别的窗口。发键前先确认前台，最多每 0.45 秒抢一次。
- 双击方向键进入跑步：按、松、等 0.07 秒、按、松、等 0.05 秒、按住。
"""

from __future__ import annotations

import os
import sys
import time
from typing import Callable, Protocol

KEYEVENTF_EXTENDEDKEY = 0x0001
KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_SCANCODE = 0x0008

#: 抢前台的最小间隔（秒）
FOCUS_INTERVAL = 0.45
#: 平常的办法切不过去时，隔多久才再用一次按 Alt、点一下的办法（秒）
INSIST_EVERY = 3.0
#: 点按一次的按住时长（毫秒）
TAP_HOLD_MS = 30
#: 双击进入跑步：两次点按之间、第二次点按与按住之间的间隔（秒）
RUN_GAP = 0.07
RUN_SETTLE = 0.05
#: NumLock 的扫描码
NUMLOCK_SCAN = 0x45

VK: dict[str, int] = {
    # 方向键（扩展键）
    "UP": 0x26, "DOWN": 0x28, "LEFT": 0x25, "RIGHT": 0x27,
    # 小键盘方向（非扩展键）
    "NUMPAD_UP": 0x68, "NUMPAD_DOWN": 0x62, "NUMPAD_LEFT": 0x64, "NUMPAD_RIGHT": 0x66,
    **{chr(code): code for code in range(0x41, 0x5B)},          # A~Z
    **{str(i): 0x30 + i for i in range(10)},                    # 主键盘 0~9
    **{f"F{i}": 0x6F + i for i in range(1, 13)},                # F1~F12
    "INSERT": 0x2D, "DELETE": 0x2E, "HOME": 0x24, "END": 0x23,
    "PAGEUP": 0x21, "PAGEDOWN": 0x22,
    "NUM_LOCK": 0x90, "SCROLL_LOCK": 0x91, "BACKSPACE": 0x08,
    "`": 0xC0, "-": 0xBD, "=": 0xBB, "[": 0xDB, "]": 0xDD,
    "\\": 0xDC, ";": 0xBA, "'": 0xDE, ",": 0xBC, ".": 0xBE, "/": 0xBF,
    "SPACE": 0x20, "TAB": 0x09, "ENTER": 0x0D, "ESC": 0x1B,
    "SHIFT": 0x10, "CTRL": 0x11, "ALT": 0x12,
    **{f"NUMPAD_{i}": 0x60 + i for i in range(10)},
    "NUMPAD_MUL": 0x6A, "NUMPAD_PLUS": 0x6B, "NUMPAD_MINUS": 0x6D, "NUMPAD_DOT": 0x6E,
    "NUMLOCK": 0x90, "NUMPAD_DIV": 0x6F, "NUMPAD_ENTER": 0x0D,
}

#: 用户可能写的别名 → 规范键名。技能栏沿用游戏里的短标签（NUM1、NUM/ 等）。
ALIASES: dict[str, str] = {
    "ESCAPE": "ESC", "RETURN": "ENTER", "SPACEBAR": "SPACE",
    "UP_ARROW": "UP", "DOWN_ARROW": "DOWN", "LEFT_ARROW": "LEFT", "RIGHT_ARROW": "RIGHT",
    "CONTROL": "CTRL",
    **{f"{prefix}{i}": f"NUMPAD_{i}" for prefix in ("NUM", "NUM_", "NUMPAD") for i in range(10)},
    "NUM+": "NUMPAD_PLUS", "NUM-": "NUMPAD_MINUS", "NUM*": "NUMPAD_MUL", "NUM.": "NUMPAD_DOT",
    "NUM/": "NUMPAD_DIV", "NUM_/": "NUMPAD_DIV", "NUMSLASH": "NUMPAD_DIV",
    "BACKSLASH": "\\", "SLASH": "/", "SEMICOLON": ";", "COMMA": ",",
    "PERIOD": ".", "DOT": ".", "APOSTROPHE": "'", "GRAVE": "`",
    "LEFTBRACKET": "[", "RIGHTBRACKET": "]", "MINUS": "-", "EQUALS": "=",
}

#: 必须带扩展标志的虚拟键码。0x0D 在这里，所以主键盘回车和小键盘回车发出去是一样的，
#: 旧项目就是这样。
EXTENDED: frozenset[int] = frozenset({
    0x26, 0x28, 0x25, 0x27,     # 方向键
    0x2D, 0x2E,                 # Insert、Delete
    0x24, 0x23, 0x21, 0x22,     # Home、End、PageUp、PageDown
    0x90, 0x91,                 # NumLock、ScrollLock
    0x5B, 0x5C, 0x5D,           # 左右 Win、Apps
    0xA3, 0xA5,                 # 右 Ctrl、右 Alt
    0x6F,                       # 小键盘除号
    0x0D,                       # 回车
})


def normalize_key(name) -> str | None:
    """把用户写的键名收敛成 `VK` 里的规范写法，认不出返回 None。

    接受 `a`、`F9`、`up`、`Space`、`NumLock`、`PAGE_UP`、`NUM/`、单个标点。
    """
    if name is None:
        return None
    text = str(name).strip()
    if not text:
        return None
    if len(text) == 1:
        text = text.upper()
        return text if text in VK else None
    upper = text.upper()
    if upper in ALIASES:                    # 先认 NUM- 这类，免得减号被当成分隔符
        return ALIASES[upper]
    upper = upper.replace(" ", "_").replace("-", "_")
    upper = ALIASES.get(upper, upper)
    if upper in VK:
        return upper
    squeezed = upper.replace("_", "")
    for known in VK:
        if known.replace("_", "") == squeezed:
            return known
    return None


def vk_of(key) -> int | None:
    """键名或虚拟键码 → 虚拟键码。"""
    if isinstance(key, int):
        return key
    name = normalize_key(key)
    return VK[name] if name else None


def encode(vk: int, keyup: bool, scancode: Callable[[int], int]) -> tuple[int, int, int]:
    """一个按键事件要发出去的 (虚拟键码, 扫描码, 标志)。"""
    flags = KEYEVENTF_KEYUP if keyup else 0
    if vk == VK["NUMLOCK"]:
        return 0, NUMLOCK_SCAN, flags | KEYEVENTF_SCANCODE
    if vk in EXTENDED:
        flags |= KEYEVENTF_EXTENDEDKEY
    return vk, scancode(vk), flags


# ---------------------------------------------------------------- 离线保险

class OfflineInputError(RuntimeError):
    """离线运行时有代码试图发真实按键或抢前台。"""


def offline() -> bool:
    """这次运行是否禁止真实输入。

    测试常和实机运行在同一台电脑上并行，漏打桩的测试发出的真实按键会落进正在跑的游戏。
    `ANNA_OFFLINE=1` 禁止，`ANNA_OFFLINE=0` 放行；没有设置时，unittest 和 pytest 进程默认禁止。
    """
    flag = os.environ.get("ANNA_OFFLINE")
    if flag in ("0", "1"):
        return flag == "1"
    started_as = sys.argv[0] if sys.argv else ""
    return started_as.endswith(" -m unittest") or "pytest" in sys.modules


class KeyBackend(Protocol):
    def send(self, vk: int, scan: int, flags: int) -> bool: ...
    def scancode(self, vk: int) -> int: ...
    def focus(self, hwnd: int) -> bool: ...
    def is_foreground(self, hwnd: int) -> bool: ...


class Win32Keys:
    """真实的发键出口。除了这个类，别处不直接调用 SendInput。"""

    def __init__(self) -> None:
        import ctypes
        from ctypes import wintypes

        self._ctypes, self._wintypes = ctypes, wintypes
        ulong_ptr = ctypes.POINTER(ctypes.c_ulong)

        class KEYBDINPUT(ctypes.Structure):
            _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD), ("dwFlags", wintypes.DWORD),
                        ("time", wintypes.DWORD), ("dwExtraInfo", ulong_ptr)]

        class _UNION(ctypes.Union):
            _fields_ = [("ki", KEYBDINPUT), ("padding", ctypes.c_byte * 32)]

        class INPUT(ctypes.Structure):
            _anonymous_ = ("u",)
            _fields_ = [("type", wintypes.DWORD), ("u", _UNION)]

        self._KEYBDINPUT, self._INPUT = KEYBDINPUT, INPUT
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        user32.SendInput.argtypes = (wintypes.UINT, ctypes.POINTER(INPUT), ctypes.c_int)
        user32.SendInput.restype = wintypes.UINT
        user32.MapVirtualKeyW.argtypes = (wintypes.UINT, wintypes.UINT)
        user32.MapVirtualKeyW.restype = wintypes.UINT
        user32.SetForegroundWindow.argtypes = (wintypes.HWND,)
        user32.GetForegroundWindow.restype = wintypes.HWND
        user32.BringWindowToTop.argtypes = (wintypes.HWND,)
        user32.IsIconic.argtypes = (wintypes.HWND,)
        user32.ShowWindow.argtypes = (wintypes.HWND, ctypes.c_int)
        user32.WindowFromPoint.argtypes, user32.WindowFromPoint.restype = (wintypes.POINT,), wintypes.HWND
        user32.GetAncestor.argtypes, user32.GetAncestor.restype = (wintypes.HWND, wintypes.UINT), wintypes.HWND
        user32.ClientToScreen.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.POINT))
        user32.GetClientRect.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.RECT))
        self._insisted = float("-inf")                  # 上一次按 Alt、点一下的时刻
        self._user32 = user32

    def send(self, vk: int, scan: int, flags: int) -> bool:
        if offline():
            raise OfflineInputError("离线运行不发真实按键。测试里请给 Keyboard 换一个假的后端。")
        event = self._INPUT()
        event.type = 1                                  # INPUT_KEYBOARD
        event.ki = self._KEYBDINPUT(wVk=vk, wScan=scan, dwFlags=flags, time=0, dwExtraInfo=None)
        return self._user32.SendInput(1, self._ctypes.byref(event), self._ctypes.sizeof(self._INPUT)) == 1

    def scancode(self, vk: int) -> int:
        try:
            return int(self._user32.MapVirtualKeyW(vk, 0)) & 0xFF
        except Exception:  # noqa: BLE001
            return 0

    def focus(self, hwnd: int) -> bool:
        if offline():
            raise OfflineInputError("离线运行不抢游戏窗口的前台。测试里请给 Keyboard 换一个假的后端。")
        try:
            handle = self._wintypes.HWND(hwnd)
            if self._user32.IsIconic(handle):
                self._user32.ShowWindow(handle, 9)      # SW_RESTORE
            self._user32.ShowWindow(handle, 5)          # SW_SHOW
            self._user32.BringWindowToTop(handle)
            self._user32.SetForegroundWindow(handle)
            return self._in_front(hwnd) or self._borrow_focus(handle, hwnd) or self._insist(handle, hwnd)
        except Exception:  # noqa: BLE001
            return False

    def _in_front(self, hwnd: int) -> bool:
        return int(self._user32.GetForegroundWindow() or 0) == hwnd

    def _insist(self, handle, hwnd: int) -> bool:
        now = time.monotonic()
        if now - self._insisted < INSIST_EVERY:
            return False
        self._insisted = now
        return self._ask_with_alt(handle, hwnd) or self._click_awake(handle, hwnd)

    def front_program(self) -> str:
        """现在在最前面的是哪个程序（只要文件名），看不出来是空的。"""
        try:
            front, process = self._user32.GetForegroundWindow(), self._wintypes.DWORD()
            if not front:
                return "（没有窗口，可能锁屏或者黑屏了）"
            self._user32.GetWindowThreadProcessId(self._wintypes.HWND(front), self._ctypes.byref(process))
            kernel32 = self._ctypes.WinDLL("kernel32")
            kernel32.OpenProcess.restype = self._wintypes.HANDLE
            handle = kernel32.OpenProcess(0x1000, False, process.value)         # PROCESS_QUERY_LIMITED_INFORMATION
            if not handle:
                return ""
            try:
                name, size = self._ctypes.create_unicode_buffer(520), self._wintypes.DWORD(520)
                done = kernel32.QueryFullProcessImageNameW(self._wintypes.HANDLE(handle), 0, name, self._ctypes.byref(size))
                return os.path.basename(name.value) if done else ""
            finally:
                kernel32.CloseHandle(self._wintypes.HANDLE(handle))
        except Exception:  # noqa: BLE001  只是写日志用
            return ""

    def _ask_with_alt(self, handle, hwnd: int) -> bool:
        """接线程也不行的时候：前面没有窗口（刚关掉一个、屏幕刚亮），或者前面是接不上的窗口。按一下 Alt，系统会当成用户在切窗口，放行一次。"""
        alt = encode(VK["ALT"], False, self.scancode), encode(VK["ALT"], True, self.scancode)
        for keys in alt:
            self.send(*keys)
        self._user32.SetForegroundWindow(handle)
        done = self._in_front(hwnd)
        if not done:                    # 单按一下 Alt 会打开前面那个窗口的菜单，再按一下关掉
            for keys in alt:
                self.send(*keys)
        return done

    def _click_awake(self, handle, hwnd: int) -> bool:
        """最后的办法：游戏看得见、只是不在最前面，点它一下就过来了。点画面最下面那一行（经验条），点了没有任何反应；
        那一点上盖着别的窗口就不点。2026-12-31 用户的反馈包：四点的提示框认出来了，一直切不过去，挂了一晚上。"""
        ctypes, user32 = self._ctypes, self._user32
        area, before = self._wintypes.RECT(), self._wintypes.POINT()
        if not user32.GetClientRect(handle, ctypes.byref(area)) or area.right < 100 or area.bottom < 100:
            return False
        for part in (0.5, 0.25, 0.75):
            spot = self._wintypes.POINT(int(area.right * part), area.bottom - 2)
            user32.ClientToScreen(handle, ctypes.byref(spot))
            if int(user32.GetAncestor(user32.WindowFromPoint(spot), 2) or 0) != hwnd:           # GA_ROOT
                continue
            user32.GetCursorPos(ctypes.byref(before))
            user32.SetCursorPos(spot.x, spot.y)
            time.sleep(0.05)
            user32.mouse_event(0x0002, 0, 0, 0, 0)      # MOUSEEVENTF_LEFTDOWN
            time.sleep(0.05)
            user32.mouse_event(0x0004, 0, 0, 0, 0)      # MOUSEEVENTF_LEFTUP
            time.sleep(0.1)
            user32.SetCursorPos(before.x, before.y)
            return self._in_front(hwnd)
        return False

    def _borrow_focus(self, handle, hwnd: int) -> bool:
        """系统不让后台的程序随便抢前台：手动开始时助手自己在前面，没事；定时开始时前面是别的窗口，就会被拦下，
        后面看到弹窗也不敢点。先和前面那个窗口的线程接到一起再切，切完马上断开。"""
        kernel32 = self._ctypes.windll.kernel32
        front = self._user32.GetForegroundWindow()
        thread = self._user32.GetWindowThreadProcessId(self._wintypes.HWND(front), None) if front else 0
        mine = kernel32.GetCurrentThreadId()
        if not thread or thread == mine or self._user32.IsHungAppWindow(self._wintypes.HWND(front)) \
                or not self._user32.AttachThreadInput(mine, thread, True):
            return False
        try:
            self._user32.BringWindowToTop(handle)
            self._user32.SetForegroundWindow(handle)
        finally:
            self._user32.AttachThreadInput(mine, thread, False)
        return int(self._user32.GetForegroundWindow() or 0) == hwnd

    def is_foreground(self, hwnd: int) -> bool:
        handle = self._wintypes.HWND(hwnd)
        return bool(hwnd and self._user32.GetForegroundWindow() == hwnd and not self._user32.IsIconic(handle))

    def release_mouse(self) -> None:
        """松开鼠标左键。任务进程被结束时可能正按着，由界面进程补这一下。"""
        if offline():
            raise OfflineInputError("离线运行不发真实鼠标事件。")
        self._user32.mouse_event(0x0004, 0, 0, 0, 0)       # MOUSEEVENTF_LEFTUP

    def numlock_on(self) -> bool:
        try:
            return bool(self._user32.GetKeyState(0x90) & 1)
        except Exception:  # noqa: BLE001
            return False


class Keyboard:
    """向游戏发键，并记住哪些键还按着。

    `on_change(event, vk)` 在每次按下（"down"）和成功松开（"up"）时调用。任务进程用它把
    按键状态报给界面进程：任务进程被强制结束时来不及松键，由界面进程替它松。
    """

    def __init__(self, backend: KeyBackend | None = None, *,
                 clock: Callable[[], float] = time.monotonic,
                 sleep: Callable[[float], None] = time.sleep,
                 on_change: Callable[[str, int], None] | None = None) -> None:
        self._backend = backend if backend is not None else Win32Keys()
        self._clock, self._sleep = clock, sleep
        self._on_change = on_change
        self._target: int | None = None
        self._last_focus: float | None = None
        self.held: set[int] = set()

    # ------------------------------------------------------------ 前台

    @property
    def target(self) -> int | None:
        return self._target

    def set_target(self, hwnd: int) -> None:
        """指定游戏窗口，并立即把它切到前台。"""
        self._target = int(hwnd)
        self.ensure_focus(force=True)

    def ensure_focus(self, force: bool = False) -> bool:
        """确保游戏窗口在前台。两次抢前台之间不到 `FOCUS_INTERVAL` 时直接算作在前台。"""
        if self._target is None:
            return False
        now = self._clock()
        if not force and self._last_focus is not None and now - self._last_focus < FOCUS_INTERVAL:
            return True
        self._last_focus = now
        return self._backend.focus(self._target)

    def is_foreground(self) -> bool:
        return self._target is not None and self._backend.is_foreground(self._target)

    # ------------------------------------------------------------ 按键

    def _send(self, vk: int, keyup: bool) -> bool:
        self.ensure_focus()
        return self._backend.send(*encode(vk, keyup, self._backend.scancode))

    def _note(self, event: str, vk: int) -> None:
        (self.held.add if event == "down" else self.held.discard)(vk)
        if self._on_change is not None:
            self._on_change(event, vk)

    def down(self, key) -> bool:
        vk = vk_of(key)
        if not vk:
            return False
        self._note("down", vk)          # 先记再发：发到一半被结束时，宁可多松一次
        return self._send(vk, False)

    def up(self, key) -> bool:
        vk = vk_of(key)
        if not vk:
            return False
        ok = self._send(vk, True)
        if ok:
            self._note("up", vk)
        return ok

    def tap(self, key, hold_ms: int = TAP_HOLD_MS) -> bool:
        vk = vk_of(key)
        if not vk:
            return False
        ok = self.down(vk)
        self._sleep(hold_ms / 1000)
        return self.up(vk) and ok

    def run_hold(self, key, gap: float = RUN_GAP, settle: float = RUN_SETTLE) -> bool:
        """双击方向键进入跑步，然后一直按住。松开用 `up`。"""
        vk = vk_of(key)
        if not vk:
            return False
        self._send(vk, False)
        self._send(vk, True)
        self._sleep(gap)
        self._send(vk, False)
        self._send(vk, True)
        self._sleep(settle)
        self._note("down", vk)
        self._send(vk, False)
        return True

    def release_all(self) -> None:
        """松开所有还记着按住的键。停止、暂停、出错时调用。"""
        for vk in sorted(self.held):
            self.up(vk)
