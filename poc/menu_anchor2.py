"""快捷菜单的地标定位（v2，用地板花纹而不是标题）。

第一版用「快捷菜单」标题定位，失败原因：标题会被拖出屏幕，
而且面板被拖到不同位置时标题可能被裁掉。

第二版改用**面板的亮青描边**：它在任何位置都完整可见，而且颜色特征极强。

实测描边包围盒：
    ref_page1    (222, 55, 946, 649)
    page2_990    (213, 55, 839, 649)
    shifted      (0,   0,  833, 511)

注意宽度不同：page1 是 946，page2 是 839——因为第二页图标少，面板缩窄了。
所以**不能用包围盒宽度推偏移**，只能用左上角。

结论：面板左上角才是最稳定的地标。用左上角 + 各状态下的固定偏移。
但面板宽度会变，所以图标位置的偏移量要按「面板左上角 + 相对坐标」算，
而相对坐标在 page1 / page2 下不同（因为面板缩窄是向右收缩的）。

实测相对左上角的图标位置：
    page1 (左上角 222,55)：背包 (513,201) -> 相对 (291,146)
    page2 (左上角 213,55)：邮件 (753,200) -> 相对 (540,145)
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np

PROJECT = Path(__file__).resolve().parent.parent

# 面板左上角在「标准位置」时的坐标（page1）
HOME_TL_P1 = (222, 55)
HOME_TL_P2 = (213, 55)

# 相对面板左上角的坐标
REL = {
    "page1": {
        "close_x": (784 - 222, 48 - 55),          # (562, -7)
        "left_arrow": (296 - 222, 292 - 55),
        "right_arrow": (990 - 222, 292 - 55),
        "character": (394 - 222, 200 - 55),
        "bag": (513 - 222, 201 - 55),
        "skill": (632 - 222, 201 - 55),
        "pna": (751 - 222, 200 - 55),
        "chip": (870 - 222, 200 - 55),
        "quest": (394 - 222, 294 - 55),
        "chat": (513 - 222, 294 - 55),
        "achieve": (394 - 222, 382 - 55),
        "pet": (513 - 222, 386 - 55),
        "settings": (377 - 222, 534 - 55),
        "entry_system": (479 - 222, 535 - 55),
    },
    "page2": {
        "close_x": (784 - 213, 48 - 55),
        "left_arrow": (296 - 213, 292 - 55),
        "right_arrow": (990 - 213, 292 - 55),
        "keybind": (394 - 213, 200 - 55),
        "battle_log": (513 - 213, 200 - 55),
        "emote": (632 - 213, 200 - 55),
        "mail": (751 - 213, 200 - 55),
        "help": (870 - 213, 200 - 55),
        "settings": (377 - 213, 534 - 55),
        "entry_system": (479 - 213, 535 - 55),
    },
}

BORDER_HSV_LO = (88, 160, 150)
BORDER_HSV_HI = (108, 255, 255)


def find_panel_tl(img_bgr: np.ndarray) -> tuple[int, int] | None:
    """用亮青描边找面板左上角。"""
    frame = img_bgr[..., :3]
    hsv = cv2.cvtColor(frame, cv2.COLOR_BGR2HSV)
    m = cv2.inRange(hsv, BORDER_HSV_LO, BORDER_HSV_HI)
    m = cv2.morphologyEx(m, cv2.MORPH_CLOSE, np.ones((15, 15), np.uint8))
    n, _lab, stats, _cent = cv2.connectedComponentsWithStats(m, 8)
    if n <= 1:
        return None
    # 取面积最大的连通块，且必须够大（排除 HUD 小图标）
    best = max(stats[1:], key=lambda s: s[4])
    if best[4] < 5000:
        return None
    return int(best[0]), int(best[1])


def icon_pos(img_bgr: np.ndarray, page: int, name: str) -> tuple[int, int] | None:
    tl = find_panel_tl(img_bgr)
    if tl is None:
        return None
    table = REL[f"page{page}"]
    if name not in table:
        return None
    dx, dy = table[name]
    # close_x 的 dy 是负数（在描边上沿之上），允许
    return tl[0] + dx, tl[1] + dy
