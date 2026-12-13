"""离线测试用的桩控制器。

不需要游戏窗口、不需要 DbgControlUnit.dll，纯 Python 实现一个 CustomController，
用一张固定的图片作为「屏幕」，记录收到的所有输入事件。

这让识别回归和 Agent 单测可以完全脱离游戏运行：

    ctrl = StubController(img_path)
    tasker = Tasker(); tasker.bind(resource, ctrl)
    tasker.post_task("Daily_Mail").wait()

事件会记在 ctrl.events 里，测试可以直接断言「点了哪里、按了什么键」。
"""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Optional

import numpy as np
from PIL import Image

from maa.controller import CustomController


def _load_bgr(path: str | Path) -> np.ndarray:
    img = Image.open(path).convert("RGB")
    return np.asarray(img)[..., ::-1].copy()


class StubController(CustomController):
    """固定图片 + 记录输入事件的假控制器。"""

    def __init__(self, image: str | Path | np.ndarray):
        self._image = _load_bgr(image) if not isinstance(image, np.ndarray) else image
        self.events: list[dict] = []
        self._lock = threading.Lock()
        self._screencap_count = 0
        super().__init__()

    # -------------------------------------------------------- 必需实现

    def connect(self) -> bool:
        self._record("connect")
        return True

    def request_uuid(self) -> str:
        return "stub-controller"

    def start_app(self, intent: str) -> bool:
        self._record("start_app", intent=intent)
        return True

    def stop_app(self, intent: str) -> bool:
        self._record("stop_app", intent=intent)
        return True

    def screencap(self) -> np.ndarray:
        with self._lock:
            self._screencap_count += 1
        return self._image

    def click(self, x: int, y: int) -> bool:
        self._record("click", x=x, y=y)
        return True

    def swipe(self, x1: int, y1: int, x2: int, y2: int, duration: int) -> bool:
        self._record("swipe", x1=x1, y1=y1, x2=x2, y2=y2, duration=duration)
        return True

    def touch_down(self, contact: int, x: int, y: int, pressure: int) -> bool:
        self._record("touch_down", contact=contact, x=x, y=y)
        return True

    def touch_move(self, contact: int, x: int, y: int, pressure: int) -> bool:
        self._record("touch_move", contact=contact, x=x, y=y)
        return True

    def touch_up(self, contact: int) -> bool:
        self._record("touch_up", contact=contact)
        return True

    def click_key(self, keycode: int) -> bool:
        self._record("click_key", key=keycode)
        return True

    def input_text(self, text: str) -> bool:
        self._record("input_text", text=text)
        return True

    def key_down(self, keycode: int) -> bool:
        self._record("key_down", key=keycode)
        return True

    def key_up(self, keycode: int) -> bool:
        self._record("key_up", key=keycode)
        return True

    # -------------------------------------------------------- 可选

    def connected(self) -> bool:
        return True

    def inactive(self) -> bool:
        self._record("inactive")
        return True

    def scroll(self, dx: int, dy: int) -> bool:
        self._record("scroll", dx=dx, dy=dy)
        return True

    def relative_move(self, dx: int, dy: int) -> bool:
        self._record("relative_move", dx=dx, dy=dy)
        return True

    def shell(self, cmd: str, timeout: int) -> Optional[str]:
        self._record("shell", cmd=cmd)
        return ""

    # -------------------------------------------------------- 测试辅助

    def _record(self, kind: str, **kw):
        with self._lock:
            self.events.append({"kind": kind, **kw})

    def set_image(self, image: str | Path | np.ndarray):
        self._image = _load_bgr(image) if not isinstance(image, np.ndarray) else image

    def clear_events(self):
        with self._lock:
            self.events.clear()

    @property
    def screencap_count(self) -> int:
        return self._screencap_count

    def summary(self) -> str:
        parts = []
        for e in self.events:
            k = e["kind"]
            if k in ("click",):
                parts.append(f'click({e["x"]},{e["y"]})')
            elif k in ("click_key", "key_down", "key_up"):
                parts.append(f'{k}({hex(e["key"])})')
            elif k == "inactive":
                continue
            else:
                parts.append(k)
        return " ".join(parts)
