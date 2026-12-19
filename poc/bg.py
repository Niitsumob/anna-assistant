"""后台操作原语（Background Control）。

M0 实测结论决定了这个模块的形态：

  截图：FramePool      —— 唯一能穿透遮挡的方式（25.7 ms/帧）
  鼠标：SendMessage    —— 6 种消息式鼠标在遮挡下全部生效，且都不抢前台
  键盘：**不可用**      —— Seize / LegacyEvent 都会抢前台；消息式键盘游戏完全不认

所以「后台模式」= FramePool 截图 + SendMessage 鼠标点击。
任何需要键盘的操作，在后台模式下都必须改写成「点图标」。

另一个实测细节：**鼠标点击需要至少 30ms 的按下时长**。
`post_click` 按下和抬起之间没有间隔，在封印者上经常被吃掉。
所以这里统一用 touch_down -> sleep -> touch_up。
"""

from __future__ import annotations

import gc
import time
from dataclasses import dataclass
from pathlib import Path

import numpy as np

import harness as H
import m0_lib as L

# 实测最小 30ms，取 60ms 留余量
DEFAULT_HOLD_MS = 60
SCREENCAP_BG = "FramePool"
SCREENCAP_FG = "DXGI_DesktopDup_Window"
MOUSE_BG = "SendMessage"
KEY_BG = "PostMessage"        # 游戏不认，仅用于保持接口形状
MOUSE_FG = "Seize"
KEY_FG = "Seize"


@dataclass
class OpResult:
    ok: bool
    diff: float = 0.0
    detail: str = ""

    def __bool__(self) -> bool:
        return self.ok


class BackgroundController:
    """后台模式的操作接口。所有方法都不抢前台。

    用法：
        bg = BackgroundController(hwnd)
        with bg:
            img = bg.shot()
            bg.click_icon((513, 205))     # 点快捷菜单里的背包
            bg.esc()                      # 注意：后台不能用键盘，这里会失败
    """

    def __init__(self, hwnd: int, screencap: str = SCREENCAP_BG,
                 mouse: str = MOUSE_BG, hold_ms: int = DEFAULT_HOLD_MS):
        self.hwnd = hwnd
        self.hold_ms = hold_ms
        self._ctrl = H.make_ctrl(hwnd, mouse, KEY_BG, screencap)

    # ------------------------------------------------------------ 生命周期

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
        return False

    def close(self):
        try:
            self._ctrl.post_inactive().wait()
        except Exception:  # noqa: BLE001
            pass
        del self._ctrl
        gc.collect()

    # ------------------------------------------------------------ 基础读

    def shot(self) -> np.ndarray:
        return self._ctrl.post_screencap().wait().get()

    def resolution(self) -> tuple[int, int]:
        return self._ctrl.resolution

    def is_game_foreground(self) -> bool:
        return L.foreground_window() == self.hwnd

    # ------------------------------------------------------------ 基础写

    def click(self, xy, hold_ms: int | None = None) -> None:
        """菜单式点击后台不可用，所以这里统一走按下-保持-抬起。"""
        hold = self.hold_ms if hold_ms is None else hold_ms
        self._ctrl.post_touch_down(int(xy[0]), int(xy[1])).wait()
        if hold:
            time.sleep(hold / 1000)
        self._ctrl.post_touch_up().wait()

    def click_and_check(self, xy, expect_diff: float = 0.15,
                        settle_s: float = 1.3, hold_ms: int | None = None) -> OpResult:
        """点一下，看画面变化是否超过阈值。用来判断「这次点击到底生效没有」。"""
        a = self.shot()
        self.click(xy, hold_ms)
        time.sleep(settle_s)
        b = self.shot()
        d = L.diff_ratio(a, b)
        return OpResult(ok=d > expect_diff, diff=d)

    def wait_stable(self, settle_s: float = 0.6, samples: int = 3,
                    tol: float = 0.002) -> np.ndarray:
        """等画面稳定（连续几帧几乎不变），返回最后一帧。"""
        prev = self.shot()
        for _ in range(samples):
            time.sleep(settle_s)
            cur = self.shot()
            if L.diff_ratio(prev, cur) < tol:
                return cur
            prev = cur
        return prev

    # ------------------------------------------------------------ 高层动作

    def open_quick_menu(self, max_try: int = 3) -> bool:
        """后台打开快捷菜单。

        注意：在后台模式下**打不开**——ESC 是键盘操作，游戏不认消息式键盘。
        这个方法保留是为了让调用方能明确拿到 False，而不是误以为打开成功。
        """
        return False

    def ensure_menu_closed_fg(self) -> bool:
        """借用前台方式把菜单关掉（会抢前台，只用于实验前重置状态）。"""
        L.focus_window(self.hwnd)
        time.sleep(0.3)
        c = H.make_ctrl(self.hwnd, MOUSE_FG, KEY_FG, SCREENCAP_BG)
        ok = H.ensure_menu_closed(c)
        c.post_inactive().wait()
        del c
        gc.collect()
        return ok


class ForegroundController:
    """前台模式的操作接口。会抢鼠标键盘。"""

    def __init__(self, hwnd: int, screencap: str = SCREENCAP_FG,
                 mouse: str = MOUSE_FG, key: str = KEY_FG,
                 hold_ms: int = DEFAULT_HOLD_MS, *, recover=False):
        self.hwnd = hwnd
        self.hold_ms = hold_ms
        self.recover = recover
        if recover:
            from capture_recovery import CaptureSession
            self._ctrl = CaptureSession(hwnd, mouse, key, screencap)
        else:
            self._ctrl = H.make_ctrl(hwnd, mouse, key, screencap)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
        return False

    def close(self):
        if self.recover:
            self._ctrl.close()
            return
        try:
            self._ctrl.post_inactive().wait()
        except Exception:  # noqa: BLE001
            pass
        del self._ctrl
        gc.collect()

    def shot(self) -> np.ndarray:
        return self._ctrl.post_screencap().wait().get()

    def tap_key(self, key: int, settle_s: float = 0.8) -> np.ndarray:
        L.focus_window(self.hwnd)
        time.sleep(0.2)
        self._ctrl.post_click_key(key).wait()
        time.sleep(settle_s)
        return self.shot()

    def click(self, xy, hold_ms: int | None = None) -> None:
        """点击。

        **关键细节（2026-12-08 实测）**：必须先 `post_touch_move` 把指针挪到目标，
        停 250 ms，再按下。直接 `post_touch_down(x, y)` 会被游戏当成「拖拽开始」，
        表现为点击落空且面板被拖走。

        原因：Seize 模式下 `post_touch_down(x, y)` 是「先定位再按下」一步完成，
        游戏收到的第一个事件就是按下，位置变化也一起来了，于是按拖拽处理。
        先单独发一次 move，让指针稳定，后续的按下就只是按下。
        """
        hold = self.hold_ms if hold_ms is None else hold_ms
        L.focus_window(self.hwnd)
        time.sleep(0.15)
        self._ctrl.post_touch_move(int(xy[0]), int(xy[1])).wait()
        time.sleep(0.25)
        self._ctrl.post_touch_down(int(xy[0]), int(xy[1])).wait()
        if hold:
            time.sleep(hold / 1000)
        self._ctrl.post_touch_up().wait()

    def esc(self, settle_s: float = 0.9) -> np.ndarray:
        return self.tap_key(0x1B, settle_s)

    def ensure_menu_closed(self, max_try: int = 5) -> bool:
        return H.ensure_menu_closed(self._ctrl, max_try)

    def ensure_menu_open(self, max_try: int = 5) -> bool:
        for _ in range(max_try):
            if H.menu_open(self.shot()):
                return True
            self.esc(0.85)
        return H.menu_open(self.shot())
