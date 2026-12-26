"""头顶的那一套东西：等级菱形、名字、血条。角色和怪共用同一套画法，`monsters` 和 `motion` 都从这里认。

从游戏里的原图和实机画面看到的（1280×720）：

- 一行是「菱形 + 名字」，菱形里写等级；名字正下方是血条，两者的中点对齐。
- 整套东西随远近缩放：血条宽 30 到 90 像素，菱形宽是血条的三分之一，菱形中心在血条上方 0.2 倍宽的地方。
- 血条是黑框，框里从左往右填渐变色，**渐变的两头总是在填充的两头**：剩得越少，渐变压得越紧。
  所以不能按固定的斜率认，只能要求「从左到右变暗」。
- 掉血的那一段先变成灰白色，过一会才变黑；框里还有一两条竖的刻度线。
- 怪的名字是红的、血条是橙红到暗红；角色和宠物的名字是绿的，角色的血条是绿的，下面还有一条蓝的。
- 菱形的颜色是等级差：同级是黄的，低一些是绿的，高一些是橙的，再高是红的，低很多是灰的。
"""

from __future__ import annotations

from functools import lru_cache
from typing import Iterator

import cv2
import numpy as np

from anna.vision.templates import template


#: 粗看时一个格子多大。画面的宽高和各个识别范围都要是它的整数倍
CELL = 16


def kernel(height: int, width: int) -> np.ndarray:
    return np.ones((height, width), np.uint8)


def at_least(image: np.ndarray, value: int) -> np.ndarray:
    return cv2.compare(image, value, cv2.CMP_GE)


def at_most(image: np.ndarray, value: int) -> np.ndarray:
    return cv2.compare(image, value, cv2.CMP_LE)


def all_of(*masks: np.ndarray) -> np.ndarray:
    """几个 0/255 的蒙版都满足的地方，结果是 0 和 1。用 OpenCV 做，比 numpy 的 & 快好几倍。"""
    result = masks[0]
    for mask in masks[1:]:
        result = cv2.bitwise_and(result, mask)
    return cv2.threshold(result, 0, 1, cv2.THRESH_BINARY)[1]


def without(mask: np.ndarray, other: np.ndarray) -> np.ndarray:
    """`mask` 里去掉 `other`。都是 0 和 1 的。"""
    return cv2.subtract(mask, other)


def yellow_mask(b: np.ndarray, g: np.ndarray, r: np.ndarray) -> np.ndarray:
    """同级怪和角色自己的菱形的颜色。结果是 0 和 1。"""
    low = cv2.min(r, g)
    return all_of(at_least(cv2.subtract(low, b), 45), at_least(low, 100), at_most(cv2.absdiff(r, g), 50))


def regions(active: np.ndarray, height: int, width: int, up: int = 2, down: int = 2, side: int = 3) -> list[tuple[int, int, int, int]]:
    """把有动静的格子（`cells` 的结果上做的判断）连成几块，返回每块的 (上, 下, 左, 右) 像素范围。

    四周各多留几格，免得名字在块里、血条在块外。只细看这几块，比看整幅画面快好几倍。
    """
    grown = cv2.dilate(active.astype(np.uint8), kernel(up + down + 1, 2 * side + 1), anchor=(side, down))
    return [(y * CELL, min(height, (y + h) * CELL), x * CELL, min(width, (x + w) * CELL))
            for x, y, w, h in blobs(grown)]


def cells(mask: np.ndarray) -> np.ndarray:
    """每个格子里有多少像素不为 0（0 到 1）。`mask` 是 0 和 1 的。"""
    height, width = mask.shape
    return cv2.resize(cv2.threshold(mask, 0, 255, cv2.THRESH_BINARY)[1], (width // CELL, height // CELL), interpolation=cv2.INTER_AREA) / 255


def blobs(mask: np.ndarray) -> list[tuple[int, int, int, int]]:
    """连成一片的地方的外框：(左, 上, 宽, 高)。"""
    return [cv2.boundingRect(line) for line in cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)[0]]


def runs(mask: np.ndarray, least: int) -> Iterator[tuple[int, int, int]]:
    """每一行里连续 `least` 个以上不为 0 的段：(行, 起, 止)，不含止。"""
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, kernel(1, least))
    rows = np.flatnonzero(mask.any(1))
    if not len(rows):
        return
    edges = np.diff(np.pad((mask[rows] > 0).astype(np.int8), ((0, 0), (1, 1))), axis=1)
    where, starts = np.nonzero(edges == 1)
    _where, stops = np.nonzero(edges == -1)
    yield from zip(rows[where].tolist(), starts.tolist(), stops.tolist())


@lru_cache(maxsize=1)
def _mark_shape() -> np.ndarray:
    shape = template("ui/level_mark.png", gray=True)
    if shape is None:
        raise FileNotFoundError("缺少识别用的图：anna/data/ui/level_mark.png")
    shape = shape.astype(np.float32) - shape.mean()
    return shape / np.sqrt((shape * shape).sum())


def mark_likeness(patch: np.ndarray) -> float:
    """一小块颜色蒙版有多像等级菱形的外圈（两个尖角中间空着），1 是一样。"""
    if min(patch.shape) < 4:
        return 0.0
    shape = _mark_shape()
    patch = cv2.resize(patch, (shape.shape[1], shape.shape[0]), interpolation=cv2.INTER_AREA).astype(np.float32)
    patch -= patch.mean()
    return float((patch * shape).sum() / np.sqrt((patch * patch).sum() + 1e-6))
