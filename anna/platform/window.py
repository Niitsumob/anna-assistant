"""游戏窗口：查找、量尺寸、判断画面能不能用、还原、挪回屏幕内。

旧项目和 2026-12-21 的实测留下的结论，这里的规则都从它们来：

- 量窗口必须先声明本进程按显示器感知 DPI。没有声明时，系统缩放 125% 下 1280×720 的
  窗口会被读成 1024×576（2026-12-13）。
- 窗口最小化时客户区是 0×0，不能拿「客户区太小」当成「没有游戏」。
- 识别是按 1280×720 做的，画面必须是 16:9。游戏切过分辨率后界面不重排，比例不对时
  面板位置全错，识别分数从 0.95 掉到 0.2 到 0.4（2026-12-11）。
- 全屏游戏一失去焦点就自己最小化，最小化期间没有画面（2026-12-21）。
- 截图按窗口在桌面上的位置裁剪，窗口有一部分在屏幕外时截图直接失败（2026-12-11）。
- Windows 开着 HDR 时，普通程序的画面按「SDR 内容亮度」放大，截图把超出的部分全截成白的，补不回来。2026-12-27 用户反馈：
  亮了约 3 倍（240 尼特），灰字从 128 变成 210，「领取奖励」灰着也当成亮着，切角色时头像对不上。
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Callable, Protocol

GAME_CLASS = "Direct3DWindowClass"
GAME_TITLE = "CLOSERS"

#: 识别用的基准画面
BASE_SIZE = (1280, 720)
#: 宽高比允许的偏差
RATIO_TOLERANCE = 0.01
#: 开着 HDR 时画面放大到这么多倍就提醒。灰字到 1.9 倍会被当成白字，留一点余量
MAX_BRIGHTNESS = 1.5
#: 列出游戏窗口时忽略比这更窄的窗口（最小化的除外）
MIN_LISTED_WIDTH = 320
#: 还原最小化的窗口后，等它重新出画面的最长时间和检查间隔（秒）
RESTORE_SECONDS = 5.0
RESTORE_POLL = 0.25


@dataclass(frozen=True)
class GameWindow:
    hwnd: int
    title: str
    client: tuple[int, int]         # 屏幕上的实际像素
    minimized: bool
    fullscreen: bool
    brightness: float = 1.0         # 截图比原来亮几倍，开着 HDR 时大于 1


@dataclass(frozen=True)
class Verdict:
    """画面能不能用。`kind` 给程序判断，`message` 给人看。"""

    kind: str                       # ok / minimized / no_picture / small / ratio / window_size / hdr
    message: str = ""

    @property
    def ok(self) -> bool:
        return self.kind == "ok"

    @property
    def can_override(self) -> bool:
        """用户看过提示后可以坚持继续的情况。最小化和没有画面不行，那种情况下没有东西可识别。"""
        return self.kind in ("small", "ratio", "window_size", "hdr")


def judge(client: tuple[int, int], minimized: bool, fullscreen: bool, brightness: float = 1.0) -> Verdict:
    width, height = client
    if minimized:
        return Verdict("minimized", "游戏窗口最小化了，没有画面。")
    if width <= 0 or height <= 0:
        return Verdict("no_picture", "量不到游戏窗口的画面尺寸。")
    if width < BASE_SIZE[0] or height < BASE_SIZE[1]:
        return Verdict("small", f"游戏画面 {width}×{height} 太小。请把游戏设成 1280×720 窗口，或者 16:9 的全屏。")
    if abs(width / height - 16 / 9) > RATIO_TOLERANCE:
        return Verdict("ratio", f"游戏画面 {width}×{height} 不是 16:9，界面位置会全部对不上。"
                                "请把游戏设成 1280×720 窗口，或者 16:9 的全屏。")
    if not fullscreen and (width, height) != BASE_SIZE:
        return Verdict("window_size", f"窗口模式只支持 1280×720，现在是 {width}×{height}。"
                                      "这个尺寸没有实测过，识别可能不准。")
    if brightness > MAX_BRIGHTNESS:
        return Verdict("hdr", "显示器开着 HDR，截到的画面会发白，角色和奖励都会认错。"
                              "请在 Windows「设置 → 系统 → 屏幕」里关掉「使用 HDR」，也可以按 Win+Alt+B。")
    return Verdict("ok")


class WindowBackend(Protocol):
    def list_windows(self) -> list[tuple[int, str, str]]: ...          # (hwnd, 窗口类, 标题)
    def client_size(self, hwnd: int) -> tuple[int, int]: ...
    def window_rect(self, hwnd: int) -> tuple[int, int, int, int]: ...  # left, top, right, bottom
    def monitor_size(self, hwnd: int) -> tuple[int, int]: ...
    def screen_size(self) -> tuple[int, int]: ...
    def brightness(self, hwnd: int) -> float: ...
    def is_minimized(self, hwnd: int) -> bool: ...
    def move(self, hwnd: int, x: int, y: int) -> None: ...


def describe(hwnd: int, title: str, backend: WindowBackend) -> GameWindow:
    minimized = backend.is_minimized(hwnd)
    client = backend.client_size(hwnd)
    fullscreen = not minimized and client[0] > 0 and client == backend.monitor_size(hwnd)
    return GameWindow(hwnd, title, client, minimized, fullscreen, backend.brightness(hwnd))


def find_games(backend: WindowBackend) -> list[GameWindow]:
    """所有游戏窗口。最小化的也算。"""
    found = []
    for hwnd, cls, title in backend.list_windows():
        if GAME_CLASS.lower() not in (cls or "").lower():
            continue
        window = describe(hwnd, title or GAME_TITLE, backend)
        if window.client[0] < MIN_LISTED_WIDTH and not window.minimized:
            continue
        found.append(window)
    return found


def find_game(backend: WindowBackend) -> GameWindow | None:
    """第一个标题里带 CLOSERS 的游戏窗口。"""
    for window in find_games(backend):
        if GAME_TITLE.lower() in window.title.lower():
            return window
    return None


def restore(hwnd: int, focus: Callable[[], bool], backend: WindowBackend, *,
            seconds: float = RESTORE_SECONDS,
            clock: Callable[[], float] = time.monotonic,
            sleep: Callable[[float], None] = time.sleep) -> bool:
    """游戏窗口最小化时把它还原到前台，返回窗口现在有没有画面。

    没有最小化时什么都不做。`focus` 是把游戏切到前台的动作（`Keyboard.ensure_focus(force=True)`）。
    全屏游戏还原时要重建画面，所以还原后继续等，直到客户区有尺寸或者超时。
    """
    if not backend.is_minimized(hwnd):
        return True
    deadline = clock() + seconds
    while True:
        focus()
        if not backend.is_minimized(hwnd) and min(backend.client_size(hwnd)) > 0:
            return True
        if clock() >= deadline:
            return False
        sleep(RESTORE_POLL)


def keep_on_screen(hwnd: int, backend: WindowBackend) -> bool:
    """窗口有一部分在屏幕外时把它挪回来，返回有没有挪。最小化的窗口不动。"""
    if backend.is_minimized(hwnd):
        return False
    left, top, right, bottom = backend.window_rect(hwnd)
    screen_w, screen_h = backend.screen_size()
    if left >= 0 and top >= 0 and right <= screen_w and bottom <= screen_h:
        return False
    x = max(0, min(left, screen_w - (right - left)))
    y = max(0, min(top, screen_h - (bottom - top)))
    backend.move(hwnd, x, y)
    return True


# ---------------------------------------------------------------- 真实后端

def enable_dpi_awareness() -> None:
    """声明本进程按显示器感知 DPI。必须在量任何窗口之前调用，界面进程和任务进程都要调。"""
    import ctypes

    for attempt in (
        lambda: ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4)),
        lambda: ctypes.windll.shcore.SetProcessDpiAwareness(2),
        lambda: ctypes.windll.user32.SetProcessDPIAware(),
    ):
        try:
            attempt()
            return
        except Exception:  # noqa: BLE001  旧系统没有前两个接口，依次退回
            continue


class Win32Windows:
    """真实的窗口查询。只读，除了 `move`。"""

    def __init__(self) -> None:
        import ctypes
        from ctypes import wintypes

        self._ctypes, self._wintypes = ctypes, wintypes
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        user32.MonitorFromWindow.restype = ctypes.c_void_p
        user32.MonitorFromWindow.argtypes = (wintypes.HWND, wintypes.DWORD)
        user32.GetMonitorInfoW.argtypes = (ctypes.c_void_p, ctypes.c_void_p)
        user32.IsIconic.argtypes = (wintypes.HWND,)
        user32.IsWindowVisible.argtypes = (wintypes.HWND,)
        user32.SetWindowPos.argtypes = (wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int,
                                        ctypes.c_int, ctypes.c_int, wintypes.UINT)
        self._user32 = user32

    def _rect(self, call, hwnd: int) -> tuple[int, int, int, int]:
        rect = self._wintypes.RECT()
        call(self._wintypes.HWND(hwnd), self._ctypes.byref(rect))
        return rect.left, rect.top, rect.right, rect.bottom

    def list_windows(self) -> list[tuple[int, str, str]]:
        ctypes, wintypes, user32 = self._ctypes, self._wintypes, self._user32
        found: list[tuple[int, str, str]] = []

        @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        def visit(hwnd, _):
            if user32.IsWindowVisible(hwnd):
                cls = ctypes.create_unicode_buffer(256)
                title = ctypes.create_unicode_buffer(512)
                user32.GetClassNameW(hwnd, cls, 256)
                user32.GetWindowTextW(hwnd, title, 512)
                found.append((int(hwnd), cls.value, title.value))
            return True

        user32.EnumWindows(visit, 0)
        return found

    def client_size(self, hwnd: int) -> tuple[int, int]:
        try:
            left, top, right, bottom = self._rect(self._user32.GetClientRect, hwnd)
            return right - left, bottom - top
        except Exception:  # noqa: BLE001
            return 0, 0

    def window_rect(self, hwnd: int) -> tuple[int, int, int, int]:
        return self._rect(self._user32.GetWindowRect, hwnd)

    def monitor_size(self, hwnd: int) -> tuple[int, int]:
        ctypes, wintypes = self._ctypes, self._wintypes

        class MONITORINFO(ctypes.Structure):
            _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT),
                        ("rcWork", wintypes.RECT), ("dwFlags", wintypes.DWORD)]

        info = MONITORINFO()
        info.cbSize = ctypes.sizeof(MONITORINFO)
        monitor = self._user32.MonitorFromWindow(wintypes.HWND(hwnd), 2)      # 最近的显示器
        if not monitor or not self._user32.GetMonitorInfoW(monitor, ctypes.byref(info)):
            return 0, 0
        return info.rcMonitor.right - info.rcMonitor.left, info.rcMonitor.bottom - info.rcMonitor.top

    def screen_size(self) -> tuple[int, int]:
        return self._user32.GetSystemMetrics(0), self._user32.GetSystemMetrics(1)

    def brightness(self, hwnd: int) -> float:
        """窗口所在的显示器开着 HDR 时，普通程序的画面被放大几倍。没开、查不出来都是 1。"""
        try:
            return self._hdr_gain(hwnd)
        except Exception:  # noqa: BLE001  旧系统没有这些接口，查不出来不能拦着不让用
            return 1.0

    def _hdr_gain(self, hwnd: int) -> float:
        ctypes, wintypes, user32 = self._ctypes, self._wintypes, self._user32
        LUID = wintypes.DWORD * 2

        class MONITORINFOEX(ctypes.Structure):
            _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT), ("rcWork", wintypes.RECT),
                        ("dwFlags", wintypes.DWORD), ("szDevice", wintypes.WCHAR * 32)]

        class SOURCE(ctypes.Structure):
            _fields_ = [("adapter", LUID), ("id", wintypes.UINT), ("mode", wintypes.UINT), ("status", wintypes.UINT)]

        class TARGET(ctypes.Structure):
            _fields_ = [("adapter", LUID), ("id", wintypes.UINT), ("rest", wintypes.UINT * 9)]

        class PATH(ctypes.Structure):
            _fields_ = [("source", SOURCE), ("target", TARGET), ("flags", wintypes.UINT)]

        def ask(kind: int, adapter, number: int, extra: list):
            """DisplayConfigGetDeviceInfo：头是种类、长度、显卡、编号，后面跟着要问的东西。"""
            class PACKET(ctypes.Structure):
                _fields_ = [("kind", wintypes.UINT), ("size", wintypes.UINT), ("adapter", LUID), ("id", wintypes.UINT), *extra]
            packet = PACKET(kind, ctypes.sizeof(PACKET), adapter, number)
            return packet if user32.DisplayConfigGetDeviceInfo(ctypes.byref(packet)) == 0 else None

        monitor = user32.MonitorFromWindow(wintypes.HWND(hwnd), 2)
        info = MONITORINFOEX()
        info.cbSize = ctypes.sizeof(info)
        if not monitor or not user32.GetMonitorInfoW(monitor, ctypes.byref(info)):
            return 1.0
        paths, modes = wintypes.UINT(), wintypes.UINT()
        if user32.GetDisplayConfigBufferSizes(2, ctypes.byref(paths), ctypes.byref(modes)):      # 2：只要正在用的
            return 1.0
        found = (PATH * paths.value)()
        unused = (ctypes.c_uint64 * (8 * modes.value))()                                        # 每个 64 字节，用不上
        if user32.QueryDisplayConfig(2, ctypes.byref(paths), found, ctypes.byref(modes), unused, None):
            return 1.0
        gains = [1.0]
        for path in found[:paths.value]:
            name = ask(1, path.source.adapter, path.source.id, [("name", wintypes.WCHAR * 32)])
            if name is None or name.name != info.szDevice:
                continue
            color = ask(9, path.target.adapter, path.target.id, [("bits", wintypes.UINT), ("encoding", wintypes.UINT), ("depth", wintypes.UINT)])
            if color is None or color.bits & 0b110 != 0b010:            # 第 1 位：开着；第 2 位：只是广色域，不是 HDR
                continue
            white = ask(11, path.target.adapter, path.target.id, [("level", wintypes.ULONG)])
            if white is not None:
                gains.append(white.level / 1000)                        # 1000 是 80 尼特，也就是不放大
        return max(gains)

    def is_minimized(self, hwnd: int) -> bool:
        try:
            return bool(self._user32.IsIconic(self._wintypes.HWND(hwnd)))
        except Exception:  # noqa: BLE001
            return False

    def move(self, hwnd: int, x: int, y: int) -> None:
        self._user32.SetWindowPos(self._wintypes.HWND(hwnd), None, x, y, 0, 0, 0x0001 | 0x0004)  # 不改大小和层级
