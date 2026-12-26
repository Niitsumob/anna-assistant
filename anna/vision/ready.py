"""组队进图时右上角弹出的确认框：队员的有黄色的「准备F5」和蓝色的「取消」，队长的只有一个「取消」。

在框会出现的那一块里找颜色和大小都像按钮的，上面的字也对才算。

字只比白的部分，两边都抹平再比：鼠标移上去按钮会变亮，截图发过来缩放过、压缩过，字的粗细也不一样。以前连底色硬比，小图又是从压缩过的
截图上裁的，在游戏里「取消」0.807、「准备」0.834，门槛是 0.82；按钮一变亮，「准备」掉到 0.584。再去读字，框挪一个像素就把「取消」读成「消」。
结果队员不按准备，队长当成 F2 没反应（2026-12-25 反馈包和录像）。改了以后三千多张画面里，真的框全认出来了，别的一张都没有认错。
"""

from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np

from anna.vision import ocr
from anna.vision.frame import normalize
from anna.vision.templates import template

#: 按钮会在的地方（左、上、宽、高）。左下角的聊天、入场系统的「开始战斗」都在外面
REGION = (760, 380, 390, 130)
#: 黄色和蓝色按钮的色相（OpenCV 的 0–179）
YELLOW, BLUE = (14, 28), (98, 112)
#: 只比白字时至少多像。对的字 0.95 以上，「准备」和「取消」互相认最高 0.94，那个靠按钮的颜色分
WORD_SCORE = 0.9
#: 白字最多多宽（像素）：两个字 27。「准备完成」「取消准备」要宽得多，「F5」是黄的不算
WORD_WIDE, WHITE = 40, 140
#: 按钮多大（宽、高的下限和上限）；截图上是 150×42
SIZE = ((110, 25), (200, 60))
#: 框的标题（左、上、右、下），按两个按钮在截图上的位置量的；框挪了就跟着挪
TITLE = (772, 82, 940, 108)
READY_AT, CANCEL_AT = ((866, 447),), ((954, 449), (1032, 449))         # 只有「取消」的时候它在中间，和「准备」并排时在右边


@dataclass(frozen=True)
class Box:
    ready: tuple[int, int] | None       # 「准备」按钮；队长的框、按过准备以后没有
    cancel: tuple[int, int] | None


def _white(image: np.ndarray) -> np.ndarray:
    """只留下白的：三个颜色里最小的那个。黄底、蓝底、黄字都差不多是黑的。"""
    return image[:, :, :3].min(axis=2)


def _soft(image: np.ndarray) -> np.ndarray:
    return cv2.GaussianBlur(_white(image), (5, 5), 1.2)


def _says(patch: np.ndarray, name: str) -> bool:
    """按钮上写的是不是这两个字，而且只有这两个字。"""
    image = _soft(template(name))
    if patch.shape[0] < image.shape[0] or patch.shape[1] < image.shape[1]:
        return False
    if cv2.minMaxLoc(cv2.matchTemplate(_soft(patch), image, cv2.TM_CCOEFF_NORMED))[1] < WORD_SCORE:
        return False
    columns = np.flatnonzero((_white(patch) > WHITE).sum(axis=0) >= 2)
    return bool(len(columns)) and columns[-1] - columns[0] <= WORD_WIDE


def _by_color(frame, hues: tuple[int, int], word: str, reader, name: str) -> tuple[int, int] | None:
    """这个颜色、按钮那么大的一块，上面写的又正好是这个词。「准备完成」「取消准备」都不算「准备」。"""
    left, top, width, height = REGION
    hsv = cv2.cvtColor(frame[top:top + height, left:left + width], cv2.COLOR_BGR2HSV)
    mask = cv2.inRange(hsv, (hues[0], 150, 60), (hues[1], 255, 255))
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8))
    count, _labels, stats, _centers = cv2.connectedComponentsWithStats(mask)
    for x, y, w, h, area in stats[1:count]:
        if SIZE[0][0] <= w <= SIZE[1][0] and SIZE[0][1] <= h <= SIZE[1][1] and area >= 0.6 * w * h:
            x, y = left + int(x), top + int(y)
            middle = x + int(w) // 2
            if _says(frame[y + 4:y + int(h) - 4, middle - 50:middle + 50], name):
                return middle, y + int(h) // 2
            said = ocr.line(frame, (middle - 45, y + 6, middle + 45, y + int(h) - 6), reader)
            if said.replace(" ", "").upper().removesuffix("F5") == word:
                return middle, y + int(h) // 2
    return None


def find(frame, reader: ocr.Reader | None = None) -> Box | None:
    """这一帧上有没有确认框。"""
    frame = normalize(frame)
    if frame is None or frame.ndim != 3:
        return None
    frame = frame[:, :, :3]
    ready = _by_color(frame, YELLOW, "准备", reader, "ui/word_ready.png")
    cancel = _by_color(frame, BLUE, "取消", reader, "ui/word_cancel.png")
    return Box(ready, cancel) if ready or cancel else None


def title(frame, box: Box, reader: ocr.Reader | None = None) -> str:
    """框的标题，也就是队长选的是哪张图。读不出是空的。"""
    at, usual = (box.ready, READY_AT) if box.ready else (box.cancel, CANCEL_AT)
    dx, dy = min(((at[0] - x, at[1] - y) for x, y in usual), key=lambda moved: abs(moved[0]))
    left, top, right, bottom = TITLE
    return ocr.line(normalize(frame), (left + dx, top + dy, right + dx, bottom + dy), reader)
