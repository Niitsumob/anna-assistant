"""「疲劳度恢复」窗口：疲劳度不够进图时自己弹出来，里面有「使用道具」。

照用户 2026-12-24 的截图做的。它弹在哪不固定，所以先满画面找一块颜色和大小像「使用道具」的黄色按钮，再读它上面该是标题的地方。
那张截图缩小过，现在的数是放回 1280 宽以后量的，差几个像素很平常。
"""

from __future__ import annotations

import re
from dataclasses import dataclass

import cv2
import numpy as np

from anna.vision import ocr
from anna.vision.frame import normalize

TITLE = "疲劳度恢复"
#: 按钮的颜色（OpenCV 的色相）、多大（宽、高的下限和上限）；截图上是 145×30
YELLOW = (14, 30)
SIZE = ((118, 22), (180, 44))
#: 从按钮中心量：标题、「40/260」在哪一块（左、上、右、下），右上角的叉在哪
TITLE_AT = (-100, -292, 104, -254)
LEVEL_AT = (88, -80, 172, -52)
CLOSE_AT = (177, -287)


@dataclass(frozen=True)
class Window:
    use: tuple[int, int]        # 「使用道具」
    close: tuple[int, int]      # 右上角的叉


def _around(at: tuple[int, int], box: tuple[int, int, int, int]) -> tuple[int, int, int, int]:
    return at[0] + box[0], at[1] + box[1], at[0] + box[2], at[1] + box[3]


def find(frame, reader: ocr.Reader | None = None) -> Window | None:
    """这一帧上有没有「疲劳度恢复」窗口。"""
    frame = normalize(frame)
    if frame is None or frame.ndim != 3:
        return None
    hsv = cv2.cvtColor(frame[:, :, :3], cv2.COLOR_BGR2HSV)
    mask = cv2.inRange(hsv, (YELLOW[0], 120, 60), (YELLOW[1], 255, 255))
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8))
    count, _labels, stats, _centers = cv2.connectedComponentsWithStats(mask)
    for x, y, w, h, area in stats[1:count]:
        if not (SIZE[0][0] <= w <= SIZE[1][0] and SIZE[0][1] <= h <= SIZE[1][1] and area >= 0.45 * w * h):
            continue
        use = int(x) + int(w) // 2, int(y) + int(h) // 2
        if use[1] + TITLE_AT[1] < 0:
            continue                    # 上面放不下整个窗口
        said = ocr.line(frame, _around(use, TITLE_AT), reader)
        if "恢复" in said and sum(char in said for char in TITLE) >= 4:         # 笔画多的字偶尔读错一个
            return Window(use, (use[0] + CLOSE_AT[0], use[1] + CLOSE_AT[1]))
    return None


def level(frame, window: Window, reader: ocr.Reader | None = None) -> int | None:
    """窗口上写的疲劳度：喝完选中的这一瓶以后是多少，不是现在多少（2026-12-30 日志：写着 40，喝完正好打 4 把，写着 200 正好打 20 把，
    一把 10 点）。没有选中的就是现在的。读不出返回 None。"""
    read = re.search(r"(\d{1,3})\s*/\s*\d{2,3}", ocr.line(normalize(frame), _around(window.use, LEVEL_AT), reader))
    return int(read[1]) if read else None
