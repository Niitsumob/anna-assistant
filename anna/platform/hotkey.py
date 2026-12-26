"""全局热键：游戏在前台、全屏时也能按下。

跑图时游戏占着前台，界面上的「停止」点不到，所以强制中止和暂停要有系统级的热键
（旧项目 2026-12-13 的需求）。

热键在一条自己的线程里注册和等待，不经过界面的事件循环：界面卡住时强制中止照样有效。
回调也在这条线程里执行，要动界面的话由调用方自己转到界面线程。
"""

from __future__ import annotations

import threading
from typing import Callable, Protocol

WM_HOTKEY = 0x0312
WM_QUIT = 0x0012
MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_NOREPEAT = 0x4000

MODIFIERS = {"CTRL": MOD_CONTROL, "CONTROL": MOD_CONTROL, "ALT": MOD_ALT, "SHIFT": MOD_SHIFT}
KEYS = {
    **{f"F{i}": 0x6F + i for i in range(1, 13)},
    "ESC": 0x1B, "ESCAPE": 0x1B, "PAUSE": 0x13, "SCROLLLOCK": 0x91,
    "HOME": 0x24, "END": 0x23, "INSERT": 0x2D, "DELETE": 0x2E,
    **{chr(code): code for code in (*range(0x30, 0x3A), *range(0x41, 0x5B))},     # 0~9、A~Z
}
#: 热键编号从这里起
FIRST_ID = 0xC001
#: 停止监听时等线程退出的最长时间（秒）
STOP_SECONDS = 2.0


def parse_hotkey(text) -> tuple[int, int] | None:
    """`"F9"`、`"Ctrl+F9"`、`"alt + shift + f10"` → (修饰键, 虚拟键码)。

    必须正好有一个主键，修饰键随意。有认不出的部分就返回 None，不去猜。
    """
    if not isinstance(text, str):
        return None
    parts = [part.strip().upper() for part in text.replace("＋", "+").split("+")]
    modifiers, key = 0, None
    for part in parts:
        if part in MODIFIERS:
            modifiers |= MODIFIERS[part]
        elif part in KEYS and key is None:
            key = KEYS[part]
        else:
            return None
    if key is None:
        return None
    return modifiers | MOD_NOREPEAT, key


class HotkeyBackend(Protocol):
    def attach(self) -> None: ...                       # 在监听线程里最先调用
    def register(self, ident: int, modifiers: int, vk: int) -> bool: ...
    def unregister(self, ident: int) -> None: ...
    def wait(self) -> int | None: ...                   # 等到一个热键返回它的编号，该退出时返回 None
    def wake(self) -> None: ...                         # 从别的线程调用，让 wait 返回 None


class Win32Hotkeys:
    def __init__(self) -> None:
        import ctypes
        from ctypes import wintypes

        self._ctypes, self._wintypes = ctypes, wintypes
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        user32.RegisterHotKey.argtypes = (wintypes.HWND, ctypes.c_int, wintypes.UINT, wintypes.UINT)
        user32.UnregisterHotKey.argtypes = (wintypes.HWND, ctypes.c_int)
        user32.GetMessageW.argtypes = (ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT)
        user32.PeekMessageW.argtypes = (ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT,
                                        wintypes.UINT, wintypes.UINT)
        user32.PostThreadMessageW.argtypes = (wintypes.DWORD, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
        self._user32 = user32
        self._kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        self._thread_id = 0

    def attach(self) -> None:
        self._thread_id = self._kernel32.GetCurrentThreadId()
        message = self._wintypes.MSG()
        self._user32.PeekMessageW(self._ctypes.byref(message), None, 0, 0, 0)   # 让这条线程有消息队列

    def register(self, ident: int, modifiers: int, vk: int) -> bool:
        return bool(self._user32.RegisterHotKey(None, ident, modifiers, vk))

    def unregister(self, ident: int) -> None:
        self._user32.UnregisterHotKey(None, ident)

    def wait(self) -> int | None:
        message = self._wintypes.MSG()
        while self._user32.GetMessageW(self._ctypes.byref(message), None, 0, 0) > 0:
            if message.message == WM_HOTKEY:
                return int(message.wParam)
        return None

    def wake(self) -> None:
        if self._thread_id:
            self._user32.PostThreadMessageW(self._thread_id, WM_QUIT, 0, 0)


class HotkeyListener:
    """同时监听几个全局热键。"""

    def __init__(self, backend: HotkeyBackend | None = None,
                 log: Callable[[str], None] = print) -> None:
        self._backend = backend if backend is not None else Win32Hotkeys()
        self._log = log
        self._thread: threading.Thread | None = None

    def start(self, bindings: dict[str, Callable[[], None]]) -> dict[str, bool]:
        """开始监听。`bindings` 是「热键写法 → 回调」。

        返回每个热键有没有注册成功：写法认不出、或者被别的程序占用时是 False。
        之前在监听的热键先全部取消。
        """
        self.stop()
        results: dict[str, bool] = {}
        ready = threading.Event()
        self._thread = threading.Thread(target=self._listen, args=(dict(bindings), results, ready),
                                        name="anna-hotkeys", daemon=True)
        self._thread.start()
        ready.wait()
        return results

    def stop(self) -> None:
        thread, self._thread = self._thread, None
        if thread is not None:
            self._backend.wake()
            thread.join(STOP_SECONDS)

    def _listen(self, bindings, results, ready) -> None:
        callbacks: dict[int, Callable[[], None]] = {}
        try:
            self._backend.attach()
            for ident, (spec, callback) in enumerate(bindings.items(), FIRST_ID):
                parsed = parse_hotkey(spec)
                results[spec] = parsed is not None and self._backend.register(ident, *parsed)
                if results[spec]:
                    callbacks[ident] = callback
        finally:
            ready.set()
        try:
            while (ident := self._backend.wait()) is not None:
                if ident in callbacks:
                    try:
                        callbacks[ident]()
                    except Exception as exc:  # noqa: BLE001  回调出错不能让热键失效
                        self._log(f"[热键] 处理失败 {type(exc).__name__}: {exc}")
        finally:
            for ident in callbacks:
                self._backend.unregister(ident)
