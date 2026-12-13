"""确保游戏窗口完整落在屏幕内。

为什么需要：客户端截图是用「桌面拷贝 + 按窗口位置裁剪」实现的，
窗口只要有一部分超出屏幕，裁剪就会越界 —— 截出来的图是错的/直接失败
（2026-12-11 实测：窗口贴在屏幕右边缘，crop_x=1283 > 2560 宽，截图直接报错）。
"""

from __future__ import annotations

import ctypes
import sys
from ctypes import wintypes
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import harness as H  # noqa: E402

SWP_NOSIZE = 0x0001
SWP_NOZORDER = 0x0004


class RECT(ctypes.Structure):
    _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long),
                ("right", ctypes.c_long), ("bottom", ctypes.c_long)]


def main() -> int:
    win = H.find_game()
    if not win:
        print("没找到游戏窗口")
        return 1
    user32 = ctypes.windll.user32
    hwnd = win.hwnd

    rect = RECT()
    user32.GetWindowRect(wintypes.HWND(hwnd), ctypes.byref(rect))
    sw, sh = user32.GetSystemMetrics(0), user32.GetSystemMetrics(1)
    print(f"窗口 ({rect.left},{rect.top})-({rect.right},{rect.bottom})  屏幕 {sw}x{sh}")

    w, h = rect.right - rect.left, rect.bottom - rect.top
    if rect.left >= 0 and rect.top >= 0 and rect.right <= sw and rect.bottom <= sh:
        print("已经在屏幕内，不用动")
        return 0

    x = max(0, min(rect.left, sw - w))
    y = max(0, min(rect.top, sh - h))
    user32.SetWindowPos(wintypes.HWND(hwnd), None, x, y, 0, 0,
                        SWP_NOSIZE | SWP_NOZORDER)
    user32.GetWindowRect(wintypes.HWND(hwnd), ctypes.byref(rect))
    print(f"已移动到 ({rect.left},{rect.top})-({rect.right},{rect.bottom})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
