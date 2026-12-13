"""快捷菜单的统一操作层：定位、翻页、点图标。

这是 M0 阶段最麻烦的一块，把踩过的坑都收敛到这里：

1. **菜单可以被拖动** —— 所以所有图标坐标都不能写死，
   必须每次先定位面板。
2. **定时用面板的亮青描边找左上角** —— 比标题可靠：
   标题可能被拖出屏幕，描边永远完整可见。
3. **两页的图标布局不同** —— page1 有 3 排图标 + 底排，
   page2 只有 1 排 + 底排。可用「第二排是否存在」判断当前页。
4. **page1 和 page2 的面板宽度不同**（946 vs 839，向右收缩），
   所以只能用左上角做基准，不能用中心或右下角。
"""

from __future__ import annotations

import time

import cv2
import numpy as np

# 面板亮青描边
BORDER_LO = (88, 160, 150)
BORDER_HI = (108, 255, 255)
MIN_BORDER_AREA = 5000

# 标准位置（未拖动）下面板左上角
HOME_TL = {"page1": (222, 55), "page2": (213, 55)}

# 相对面板左上角的图标坐标
REL = {
    "page1": {
        "close_x": (562, -7),
        "left_arrow": (74, 237),
        "right_arrow": (768, 237),
        "character": (172, 145), "bag": (291, 146), "skill": (410, 146),
        "pna": (529, 145), "chip": (648, 145),
        "quest": (172, 239), "chat": (291, 239), "guild": (410, 237),
        "party": (529, 239), "rank": (648, 236),
        "achieve": (172, 327), "pet": (291, 331), "costume": (410, 331),
        "wardrobe": (529, 330), "wardrobe_book": (648, 331),
        "settings": (155, 479), "entry_system": (257, 480), "waiting": (357, 479),
        "char_switch": (462, 481), "change_channel": (562, 480), "quit": (665, 479),
    },
    "page2": {
        "close_x": (571, -7),
        "left_arrow": (83, 237),
        "right_arrow": (777, 237),
        "keybind": (181, 145), "battle_log": (300, 145), "emote": (419, 145),
        "mail": (538, 145), "help": (657, 145),
        "settings": (164, 479), "entry_system": (266, 480), "waiting": (366, 479),
        "char_switch": (471, 481), "change_channel": (571, 480), "quit": (674, 479),
    },
}

# 判断页码：第二排图标是否存在。
# **必须相对面板左上角**——面板会被拖动，用固定的屏幕坐标判断会误判。
# 实测（TL=(222,55) 时）：row1 y≈200、row2 y≈292、row3 y≈383，
# 换算成相对 TL 就是 145 / 237 / 328。
ROW2_REL = (80, 215, 650, 45)        # (dx, dy, w, h) 相对面板左上角
ROW2_THRESHOLD = 2000
ICON_LO = (85, 60, 150)
ICON_HI = (115, 255, 255)


def panel_tl(img_bgr: np.ndarray) -> tuple[int, int] | None:
    """用亮青描边找面板左上角。找不到返回 None（说明菜单没开）。"""
    hsv = cv2.cvtColor(img_bgr[..., :3], cv2.COLOR_BGR2HSV)
    m = cv2.inRange(hsv, BORDER_LO, BORDER_HI)
    m = cv2.morphologyEx(m, cv2.MORPH_CLOSE, np.ones((15, 15), np.uint8))
    n, _lab, stats, _cent = cv2.connectedComponentsWithStats(m, 8)
    if n <= 1:
        return None
    best = max(stats[1:], key=lambda s: s[4])
    if best[4] < MIN_BORDER_AREA:
        return None
    return int(best[0]), int(best[1])


def is_open(img_bgr: np.ndarray) -> bool:
    return panel_tl(img_bgr) is not None


def page_of(img_bgr: np.ndarray) -> int | None:
    """返回 1 或 2；菜单没开时返回 None。

    判定 = 第二排图标是否存在。坐标相对面板左上角，这样面板被拖动也不影响。
    """
    tl = panel_tl(img_bgr)
    if tl is None:
        return None
    h, w = img_bgr.shape[:2]
    dx, dy, bw, bh = ROW2_REL
    sx, sy = w / 1280.0, h / 720.0
    x, y = int((tl[0] + dx) * sx), int((tl[1] + dy) * sy)
    roi = img_bgr[max(0, y):y + int(bh * sy),
                  max(0, x):x + int(bw * sx), :3]
    if roi.size == 0:
        return None
    hsv = cv2.cvtColor(roi, cv2.COLOR_BGR2HSV)
    px = int((cv2.inRange(hsv, ICON_LO, ICON_HI) > 0).sum())
    return 1 if px >= ROW2_THRESHOLD else 2


def icon(img_bgr: np.ndarray, name: str) -> tuple[int, int] | None:
    """按当前页取图标坐标。"""
    tl = panel_tl(img_bgr)
    page = page_of(img_bgr)
    if tl is None or page is None:
        return None
    table = REL[f"page{page}"]
    if name not in table:
        return None
    dx, dy = table[name]
    return tl[0] + dx, tl[1] + dy


# ------------------------------------------------------------------ 高层动作


def open_menu(ctrl, esc_wait: float = 1.1, max_try: int = 4) -> bool:
    """打开快捷菜单。"""
    for _ in range(max_try):
        frame = ctrl.post_screencap().wait().get()
        if is_open(frame):
            return True
        ctrl.post_click_key(0x1B).wait()
        time.sleep(esc_wait)
    return is_open(ctrl.post_screencap().wait().get())


def close_menu(ctrl, settle: float = 1.0) -> bool:
    """关掉快捷菜单（点 X，比 ESC 更确定）。"""
    frame = ctrl.post_screencap().wait().get()
    xy = icon(frame, "close_x")
    if xy is None:
        # 没开就没必要关
        return True
    ctrl.post_touch_down(int(xy[0]), int(xy[1])).wait()
    time.sleep(0.06)
    ctrl.post_touch_up().wait()
    time.sleep(settle)
    return not is_open(ctrl.post_screencap().wait().get())


def goto_page(ctrl, want: int, settle: float = 1.2, max_try: int = 4) -> bool:
    """翻到指定页。"""
    for _ in range(max_try):
        frame = ctrl.post_screencap().wait().get()
        page = page_of(frame)
        if page is None:
            return False
        if page == want:
            return True
        name = "right_arrow" if want > page else "left_arrow"
        xy = icon(frame, name)
        if xy is None:
            return False
        ctrl.post_touch_down(int(xy[0]), int(xy[1])).wait()
        time.sleep(0.06)
        ctrl.post_touch_up().wait()
        time.sleep(settle)
    return page_of(ctrl.post_screencap().wait().get()) == want


def click_icon(ctrl, name: str, settle: float = 1.6) -> bool:
    """点菜单里的某个图标。返回是否成功发出点击。"""
    frame = ctrl.post_screencap().wait().get()
    xy = icon(frame, name)
    if xy is None:
        return False
    ctrl.post_touch_down(int(xy[0]), int(xy[1])).wait()
    time.sleep(0.06)
    ctrl.post_touch_up().wait()
    time.sleep(settle)
    return True
