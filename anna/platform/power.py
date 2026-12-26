"""定时开始要用到的几件系统的事：不让电脑睡着、把屏幕叫亮、看是不是锁着屏。"""

from __future__ import annotations

import ctypes

CONTINUOUS, SYSTEM_REQUIRED, DISPLAY_REQUIRED = 0x80000000, 0x1, 0x2
SWITCH_DESKTOP = 0x0100


def _state(flags: int) -> bool:
    call = ctypes.windll.kernel32.SetThreadExecutionState
    call.argtypes, call.restype = [ctypes.c_uint32], ctypes.c_uint32
    return bool(call(flags))


def stay_awake(on: bool) -> bool:
    """电脑一直不自动睡眠，屏幕照常会关。只在调用它的线程活着时有效，所以要在界面线程里调。"""
    return _state(CONTINUOUS | SYSTEM_REQUIRED if on else CONTINUOUS)


def wake_screen() -> bool:
    """屏幕关了就叫亮，并重新开始算多久没人用。屏幕关着时截到的可能是黑的。"""
    return _state(SYSTEM_REQUIRED | DISPLAY_REQUIRED)


def locked() -> bool:
    """锁着屏，或者停在登录、系统确认框那种桌面上。这时按键和点击进不了游戏。"""
    user32 = ctypes.windll.user32
    user32.OpenInputDesktop.restype = ctypes.c_void_p
    desktop = user32.OpenInputDesktop(0, False, SWITCH_DESKTOP)
    if not desktop:
        return True
    try:
        return not user32.SwitchDesktop(ctypes.c_void_p(desktop))
    finally:
        user32.CloseDesktop(ctypes.c_void_p(desktop))
