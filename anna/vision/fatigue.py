"""疲劳度：现在还剩多少，和不够进图时自己弹出来的「疲劳度恢复」窗口（里面有「使用道具」）。

窗口照用户 2026-12-24 的截图做的。它弹在哪不固定，所以先满画面找一块颜色和大小像「使用道具」的黄色按钮，再读它上面该是标题的地方。
那张截图缩小过，窗口的数是放回 1280 宽以后量的，差几个像素很平常。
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

#: 技能栏下面那一长条疲劳度（左、上、右、下）：剩下的是紫色，用掉的是灰色，全灰就是 0。二十多段录像和反馈包里，端点都在这里
BAR = (660, 711, 1007, 716)
#: 鼠标放在条上哪里会弹出说明；说明最上面那一行「疲劳度 230/310」会在哪一片。说明的高度跟着加成的条数变，所以只圈个大概
HOVER = (746, 713)
TIP = (700, 420, 1040, 708)
#: 那一行多高、多宽（从中心往两边）；条上看到的和读到的最多差几成
LINE, AGREE = (75, 11), 0.03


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


# ---------------------------------------------------------------- 现在还剩多少

def share(frame) -> float | None:
    """疲劳度那一长条还有几成是紫色，全灰是 0。条被别的东西盖住、看不出来返回 None。"""
    frame = normalize(frame)
    if frame is None or frame.ndim != 3:
        return None
    left, top, right, bottom = BAR
    blue, green, red = np.median(frame[top:bottom, left:right, :3].astype(int), axis=0).T
    # 只比三种颜色的比例，画面暗一点也一样
    left_over = (blue > 1.4 * green) & (red > 1.2 * green) & (blue > 35)
    used = (np.maximum(np.maximum(blue, green), red) < 1.35 * np.minimum(np.minimum(blue, green), red) + 8) & (green > 15) & (green < 150)
    if (left_over | used).mean() < 0.93:            # 中间有几条分格的细线，不算
        return None
    length = int(left_over.sum())
    if length > 8 and left_over[:length].mean() < 0.9:      # 紫色总是从左边开始连着的；全灰时左端的边框上也有一两个像素发紫
        return None
    return length / len(left_over)


def _numbers(text: str) -> tuple[int, int] | None:
    """「疲劳度 230/310」→ (230, 310)。"""
    text = re.sub(r"(?<=[\d/\s度])[oO](?=[\d/\s]|$)", "0", text)
    read = re.search(r"(\d{1,4})\s*/\s*(\d{2,4})(?!\d)", text)
    return (int(read[1]), int(read[2])) if read and int(read[2]) > 0 else None


def tip(frame, reader: ocr.Reader | None = None) -> tuple[int, int] | None:
    """鼠标放在条上弹出来的说明：(还剩多少, 上限)。换两种放大倍数读出来一样才算，没弹出来、读不准返回 None。"""
    frame = normalize(frame)
    if frame is None or frame.ndim != 3:
        return None
    left, top, right, bottom = TIP
    for one in (reader or ocr.shared()).read(frame[top:bottom, left:right], 1.5, (left, top)):
        found = _numbers(one.text) if "疲" in one.text or "劳" in one.text else None
        if found is None:
            continue
        x, y = round(one.x), round(one.y)
        box = (x - LINE[0], y - LINE[1], x + LINE[0], y + LINE[1])
        if any(_numbers(ocr.line(frame, box, reader, scale)) == found for scale in (2.0, 2.5, 3.0)):
            return found
    return None


def agrees(numbers: tuple[int, int], seen: float | None) -> bool:
    """读到的数和条上看到的对不对得上。条看不清时只信读到的。"""
    return seen is None or abs(min(1.0, numbers[0] / numbers[1]) - seen) <= AGREE
