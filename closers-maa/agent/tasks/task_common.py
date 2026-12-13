"""每日任务的共享动作层：固定 HUD 按钮、模板查找、点击。

为什么单独一层：
  邮件、签到、日常奖励三个任务的「打开某个面板」流程高度相似，
  差异只在「点哪个按钮」。把这部分抽出来，后面加 Union / 通行证也能复用。

踩过的关键坑（2026-12-08）：
  **点击必须先 move 再 down**。直接 `post_touch_down(x, y)` 会被封印者
  当成拖拽开始，结果是点击落空、并且把可拖动的面板（快捷菜单）拖到屏幕角落。
"""

from __future__ import annotations

import time
from pathlib import Path

import cv2
import numpy as np

PROJECT = Path(__file__).resolve().parents[2]   # agent/tasks/x.py -> closers-maa
TPL_DIR = PROJECT / "closers-maa" / "assets" / "resource" / "image" / "Daily"
SHOTS = PROJECT / "closers-maa" / "tests" / "screens" / "Daily"

THRESHOLD = 0.85

# ---- 城镇里固定的 HUD 按钮（1280x720 基准，不随任何面板移动）
# 角色栏上方那一排五个按钮
CHAR_BTN_1 = (326, 608)     # 罗盘/星形
CHAR_BTN_2 = (364, 608)     # 章鱼
CHAR_BTN_3 = (403, 608)     # 彩色圆盘 -> 每日任务（日常奖励）
CHAR_BTN_4 = (441, 608)     # DNA
CHAR_BTN_5 = (480, 608)     # EV -> 活动/签到

# 右下角
HUD_MENU = (1113, 630)
HUD_DUNGEON = (1200, 655)

_cache: dict[str, np.ndarray | None] = {}


def tpl(name: str) -> np.ndarray | None:
    if name not in _cache:
        p = TPL_DIR / name
        _cache[name] = cv2.imread(str(p), cv2.IMREAD_COLOR) if p.exists() else None
    return _cache[name]


def find(img_bgr: np.ndarray, name: str,
         roi: tuple[int, int, int, int] | None = None,
         threshold: float = THRESHOLD) -> tuple[int, int] | None:
    """模板查找，返回中心坐标。roi 以 1280x720 为基准。"""
    t = tpl(name)
    if t is None:
        return None
    frame = img_bgr[..., :3]
    h, w = frame.shape[:2]
    sx, sy = w / 1280.0, h / 720.0

    ox = oy = 0
    search = frame
    if roi is not None:
        x, y, rw, rh = roi
        ox, oy = int(x * sx), int(y * sy)
        search = frame[oy:oy + int(rh * sy), ox:ox + int(rw * sx)]
        if search.shape[0] < t.shape[0] or search.shape[1] < t.shape[1]:
            return None

    res = cv2.matchTemplate(search, t, cv2.TM_CCOEFF_NORMED)
    _mn, mx, _mnl, mxl = cv2.minMaxLoc(res)
    if mx < threshold:
        return None
    return (ox + mxl[0] + t.shape[1] // 2, oy + mxl[1] + t.shape[0] // 2)


def click(ctrl, xy, hold_ms: int = 40, settle: float = 1.2) -> None:
    """唯一的点击写法。先 move 再 down —— 这条不能改。"""
    ctrl.post_touch_move(int(xy[0]), int(xy[1])).wait()
    time.sleep(0.22)
    ctrl.post_touch_down(int(xy[0]), int(xy[1])).wait()
    time.sleep(hold_ms / 1000)
    ctrl.post_touch_up().wait()
    time.sleep(settle)


def click_tpl(ctrl, frame, name: str, roi=None, settle: float = 1.2,
              threshold: float = THRESHOLD) -> bool:
    xy = find(frame, name, roi=roi, threshold=threshold)
    if xy is None:
        return False
    click(ctrl, xy, settle=settle)
    return True


def shot(ctrl) -> np.ndarray:
    return ctrl.post_screencap().wait().get()


def esc(ctrl, settle: float = 1.2) -> np.ndarray:
    ctrl.post_click_key(0x1B).wait()
    time.sleep(settle)
    return shot(ctrl)


def save(frame: np.ndarray, name: str) -> None:
    SHOTS.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(SHOTS / name), frame)
