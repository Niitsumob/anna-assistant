"""前台守卫 + 画面健康检查。

前台守卫：`Seize` 每次输入前都会尝试把游戏切到前台，但切前台偶尔会被系统拒绝，
这时按键可能进到别的窗口。所以战斗循环发键前要确认前台窗口就是游戏。

画面健康检查：M0 实测中遇到过「游戏进程活着、消息循环正常、但渲染彻底冻结」的情况
（详见 docs/事件-游戏画面冻结.md）。这时继续往一个死掉的目标发键既没意义也危险。
每次任务前后抓两帧比较，连续相同就判定冻结并停止。

两者都只依赖 Win32 标准 API，不涉及任何对抗性手段。
"""

from __future__ import annotations

import ctypes
import time
from dataclasses import dataclass
from typing import Optional

import numpy as np

user32 = ctypes.WinDLL("user32", use_last_error=True)


# ---------------------------------------------------------------- 前台守卫


def find_window(class_regex: str, window_regex: str) -> Optional[int]:
    """按类名/标题子串找窗口，返回 hwnd。"""
    found: list[int] = []

    @ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
    def _cb(hwnd, _lparam):
        if not user32.IsWindowVisible(hwnd):
            return True
        cls = _class_name(hwnd)
        title = _window_text(hwnd)
        if class_regex and class_regex.lower() not in cls.lower():
            return True
        if window_regex and window_regex.lower() not in title.lower():
            return True
        found.append(int(hwnd))
        return True

    user32.EnumWindows(_cb, 0)
    return found[0] if found else None


def _class_name(hwnd: int) -> str:
    buf = ctypes.create_unicode_buffer(256)
    user32.GetClassNameW(ctypes.c_void_p(hwnd), buf, 256)
    return buf.value


def _window_text(hwnd: int) -> str:
    buf = ctypes.create_unicode_buffer(512)
    user32.GetWindowTextW(ctypes.c_void_p(hwnd), buf, 512)
    return buf.value


def foreground_window() -> int:
    return int(user32.GetForegroundWindow())


def is_game_foreground(game_hwnd: int) -> bool:
    return foreground_window() == game_hwnd


def focus_window(hwnd: int) -> bool:
    if user32.IsIconic(ctypes.c_void_p(hwnd)):
        user32.ShowWindow(ctypes.c_void_p(hwnd), 9)      # SW_RESTORE
    user32.ShowWindow(ctypes.c_void_p(hwnd), 5)          # SW_SHOW
    user32.BringWindowToTop(ctypes.c_void_p(hwnd))
    user32.SetForegroundWindow(ctypes.c_void_p(hwnd))
    time.sleep(0.3)
    return is_game_foreground(hwnd)


class ForegroundGuard:
    """发键前确认前台就是游戏；不是就尝试切回去，切不回去就报告。"""

    def __init__(self, game_hwnd: int):
        self.game_hwnd = game_hwnd
        self.failures = 0

    def ensure(self, max_tries: int = 2) -> bool:
        for _ in range(max_tries):
            if is_game_foreground(self.game_hwnd):
                self.failures = 0
                return True
            if focus_window(self.game_hwnd):
                self.failures = 0
                return True
            time.sleep(0.2)
        self.failures += 1
        return False


# ---------------------------------------------------------------- 画面健康


@dataclass
class HealthResult:
    alive: bool
    identical_frames: int
    reason: str = ""


def _diff_ratio(a: np.ndarray, b: np.ndarray, tol: int = 12) -> float:
    if a is None or b is None or a.shape != b.shape:
        return 1.0
    d = np.abs(a[..., :3].astype(np.int16) - b[..., :3].astype(np.int16)).max(axis=2)
    return float((d > tol).mean())


def check_rendering(controller, samples: int = 2, interval_s: float = 0.6,
                    min_diff: float = 0.0005) -> HealthResult:
    """连续抓 samples 帧，全部逐像素相同就判定渲染冻结。

    注意：静止画面（例如站在城镇不动、菜单开着）本来也可能逐像素相同，
    所以调用方应该只在「预期画面会变化」的时机用它（战斗中、点击之后）。
    """
    frames = []
    for i in range(max(2, samples)):
        try:
            frames.append(controller.post_screencap().wait().get())
        except Exception as exc:  # noqa: BLE001
            return HealthResult(False, 0, f"截图失败：{exc}")
        if i + 1 < max(2, samples):
            time.sleep(interval_s)

    same = 0
    for i in range(1, len(frames)):
        if _diff_ratio(frames[0], frames[i]) < min_diff:
            same += 1
        else:
            break

    if same >= len(frames) - 1:
        return HealthResult(False, same, "连续多帧逐像素相同，画面疑似冻结")
    return HealthResult(True, same, "")
