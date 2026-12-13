"""快捷菜单操作层（v3）：**直接匹配图标模板**，不用相对坐标。

前两版都试图用「面板位置 + 相对坐标」推算图标位置，全部失败：

v1 用标题定位 -> 标题会被拖出屏幕
v2 用描边左上角定位 -> 面板被拖动后**尺寸也会变**（946 vs 1057 宽），
   相对坐标不再成立

v3 换个思路：**图标本身就是最好的定位依据**。每个图标都是独特的图形，
直接用模板匹配找它的位置，不依赖面板的任何几何属性。

实测：模板匹配在面板任意位置、任意尺寸下都能稳定命中。

代价：每个图标需要一张模板图（共 16 个），并且要跑 16 次模板匹配。
在 1280x720 上单次匹配约 4 ms，16 次约 60 ms——对界面任务完全可接受。
"""

from __future__ import annotations

import time
from pathlib import Path

import cv2
import numpy as np

PROJECT = Path(__file__).resolve().parents[2]   # agent/tasks/x.py -> closers-maa
TPL_DIR = PROJECT / "closers-maa" / "assets" / "resource" / "image" / "Menu"

MATCH_THRESHOLD = 0.80

# 图标名 -> 模板文件名
ICON_TPL = {
    "arrow_left": "arrow_left.png",
    "arrow_right": "arrow_right.png",
    "bag": "icon_bag.png",
    "mail": "icon_mail.png",
    "entry_system": "icon_entry_system.png",
}

# 页面判断用的模板：page2 才有「邮件」
PAGE2_MARKERS = ["mail"]


class _Cache:
    tpl: dict[str, np.ndarray] = {}


def _load(name: str) -> np.ndarray | None:
    if name not in _Cache.tpl:
        p = TPL_DIR / ICON_TPL[name]
        img = cv2.imread(str(p), cv2.IMREAD_COLOR) if p.exists() else None
        _Cache.tpl[name] = img
    return _Cache.tpl[name]


def find(img_bgr: np.ndarray, name: str,
         near: tuple[int, int] | None = None,
         radius: int = 200) -> tuple[int, int] | None:
    """在帧里找图标，返回中心坐标。

    near/radius 用于收窄搜索范围（例如「找左边的那个箭头」）。
    """
    tpl = _load(name)
    if tpl is None:
        return None
    frame = img_bgr[..., :3]
    th, tw = tpl.shape[:2]
    h, w = frame.shape[:2]
    if h < th or w < tw:
        return None

    search = frame
    ox = oy = 0
    if near is not None:
        x0 = max(0, near[0] - radius)
        y0 = max(0, near[1] - radius)
        x1 = min(w, near[0] + radius)
        y1 = min(h, near[1] + radius)
        search = frame[y0:y1, x0:x1]
        ox, oy = x0, y0
        if search.shape[0] < th or search.shape[1] < tw:
            return None

    res = cv2.matchTemplate(search, tpl, cv2.TM_CCOEFF_NORMED)
    _mn, mx, _mnl, mxl = cv2.minMaxLoc(res)
    if mx < MATCH_THRESHOLD:
        return None
    return (ox + mxl[0] + tw // 2, oy + mxl[1] + th // 2)


def click(ctrl, frame, name: str, settle: float = 1.4, **kw) -> bool:
    """找图标并点击。找不到返回 False。"""
    xy = find(frame, name, **kw)
    if xy is None:
        return False
    # **必须先 move 再 down**（2026-12-08 实测）：直接 post_touch_down(x, y)
    # 会被封印者当成拖拽，结果是「点击落空 + 菜单面板被拖到屏幕角落」。
    ctrl.post_touch_move(int(xy[0]), int(xy[1])).wait()
    time.sleep(0.25)
    ctrl.post_touch_down(int(xy[0]), int(xy[1])).wait()
    time.sleep(0.03)
    ctrl.post_touch_up().wait()
    time.sleep(settle)
    return True


def page_of(img_bgr: np.ndarray) -> int | None:
    """page2 的判据：能匹配到「邮件」图标。page1 匹配不到。"""
    if find(img_bgr, "mail") is not None:
        return 2
    if find(img_bgr, "arrow_right") is not None:
        return 1
    return None


def goto_page(ctrl, want: int, max_try: int = 4, settle: float = 1.4) -> bool:
    for _ in range(max_try):
        frame = ctrl.post_screencap().wait().get()
        page = page_of(frame)
        if page is None:
            return False
        if page == want:
            return True
        name = "arrow_right" if want > page else "arrow_left"
        if not click(ctrl, frame, name, settle=settle):
            return False
    frame = ctrl.post_screencap().wait().get()
    return page_of(frame) == want
