"""快捷菜单的翻页判断。

快捷菜单有两页，翻页靠左右两个箭头。判断在第几页有三种信号，
实测下来最可靠的是**第二排图标是否存在**：

    page1: row1=6563  row2=7117  row3=7039   （三排都有图标）
    page2: row1=7342  row2= 791  row3= 495   （只有第一排）

所以「第二排亮青色像素数 < 2000」= 第 2 页。

页码点（(631,462) 和 (658,462)）也会跟着变亮，但两者都是圆点、
亮度差只有 30 左右，不够稳，只作辅助。
"""

from __future__ import annotations

import cv2
import numpy as np

# (x, y, w, h) 以 1280x720 为基准
ROW1 = (300, 175, 780, 55)
ROW2 = (300, 268, 780, 52)
ROW3 = (300, 360, 780, 55)

# 亮青色图标
ICON_HSV_LO = (85, 60, 150)
ICON_HSV_HI = (115, 255, 255)

ROW2_THRESHOLD = 2000
LEFT_ARROW = (296, 292)
RIGHT_ARROW = (990, 292)
CLOSE_X = (784, 48)


def _scale(box, shape):
    h, w = shape[:2]
    x, y, bw, bh = box
    return (int(x * w / 1280), int(y * h / 720),
            int(bw * w / 1280), int(bh * h / 720))


def _icon_pixels(img: np.ndarray, box) -> int:
    x, y, w, h = _scale(box, img.shape)
    roi = img[max(0, y):y + h, max(0, x):x + w]
    if roi.size == 0:
        return 0
    hsv = cv2.cvtColor(roi, cv2.COLOR_BGR2HSV)
    return int((cv2.inRange(hsv, ICON_HSV_LO, ICON_HSV_HI) > 0).sum())


def row_pixels(img: np.ndarray) -> tuple[int, int, int]:
    return (_icon_pixels(img, ROW1),
            _icon_pixels(img, ROW2),
            _icon_pixels(img, ROW3))


def page_of(img: np.ndarray) -> int:
    """返回 1 或 2。"""
    _r1, r2, _r3 = row_pixels(img)
    return 1 if r2 >= ROW2_THRESHOLD else 2


def is_page1(img: np.ndarray) -> bool:
    return page_of(img) == 1


def is_page2(img: np.ndarray) -> bool:
    return page_of(img) == 2
