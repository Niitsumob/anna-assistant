"""银河画面左边的月亮和两颗星星（用户 2026-12-24 说明）。

- 能放特殊技的时候月亮亮起来；放一次特殊技给一颗星星，先亮下面大的那颗，再亮上面小的那颗。
- 两颗都亮了，按方向键加普通攻击是一次很强的攻击，打完两颗都灭。
- 玩家能把它拖到任何地方，所以先在整个画面里找一遍，找到以后只看那里。

没亮是银白的，亮了是金黄的，形状和大小不变。`data/ui/moon_stars.png` 是照用户的五张截图描出来的三块形状：蓝的是月亮，绿的是大星星，
红的是小星星，不是游戏里的图。
"""

from __future__ import annotations

from functools import lru_cache
from typing import NamedTuple

import cv2
import numpy as np

from anna.vision.frame import normalize
from anna.vision.templates import template

SHAPES = "ui/moon_stars.png"
#: 三块形状里又亮又是这两种颜色的，比形状外面一圈多这么多（比例）才算是它
SURE = 0.6
#: 已经知道它在哪了，只看那里有没有被盖住：背景很亮的时候外面一圈也亮，分数会低。一段四分钟的录像里露着的都在 0.7 以上，
#: 被立绘盖住的在 0.2 以下
THERE = 0.35
#: 形状外面多宽算一圈（像素）
RING = 4
#: 红比蓝多这么多是金黄的，少于这么多是银白的，中间的说不准
GOLD, SILVER = 90, 45
#: 至少这么亮（绿色那一路），不然是被别的东西盖住了
LIT = 140


class Sign(NamedTuple):
    """看到的样子。看不清的那一块是 None。"""

    moon: bool | None
    big: bool | None
    small: bool | None

    @property
    def full(self) -> bool:
        """两颗星星都亮着。"""
        return bool(self.big and self.small)

    @property
    def empty(self) -> bool:
        """两颗都灭着。"""
        return self.big is False and self.small is False


@lru_cache(maxsize=1)
def _shapes() -> tuple[tuple[np.ndarray, ...], np.ndarray, np.ndarray]:
    """(月亮、大星星、小星星, 三块合起来, 外面那一圈)，都是 0/1。"""
    drawn = template(SHAPES)
    parts = tuple(drawn[:, :, channel] > 127 for channel in range(3))
    whole = np.logical_or.reduce(parts).astype(np.uint8)
    wide = cv2.dilate(whole, np.ones((2 * RING + 1, 2 * RING + 1), np.uint8))
    # 贴着边的那一两个像素半明半暗，不算里面也不算外面
    ring = (wide > 0) & (cv2.dilate(whole, np.ones((3, 3), np.uint8)) == 0)
    return parts, whole, ring.astype(np.uint8)


def _bright(area: np.ndarray) -> np.ndarray:
    """是这两种颜色之一、又够亮的像素。"""
    b, g, r = cv2.split(area[:, :, :3])
    silver = (cv2.subtract(cv2.max(cv2.max(b, g), r), cv2.min(cv2.min(b, g), r)) < 30) & (g > 160)
    gold = (cv2.subtract(r, b) > GOLD) & (g > 150) & (r > 190)
    return (silver | gold).astype(np.float32)


def _score(bright: np.ndarray) -> np.ndarray:
    """每个位置（左上角）有多像：里面有多少是亮的，减去外面一圈有多少是亮的。"""
    _parts, whole, ring = _shapes()
    inside = cv2.matchTemplate(bright, (whole / whole.sum()).astype(np.float32), cv2.TM_CCORR)
    outside = cv2.matchTemplate(bright, (ring / ring.sum()).astype(np.float32), cv2.TM_CCORR)
    return inside - outside


def find(frame) -> tuple[int, int] | None:
    """它的左上角在哪（1280×720）。没有返回 None。要二三十毫秒，找到以后就别再找了。"""
    frame = normalize(frame)
    if frame is None or frame.ndim != 3:
        return None
    _low, score, _at, at = cv2.minMaxLoc(_score(_bright(frame)))
    return at if score >= SURE else None


def read(frame, at: tuple[int, int]) -> Sign:
    """`at` 是 `find` 找到的地方。"""
    frame = normalize(frame)
    parts, whole, _ring = _shapes()
    x, y = at
    area = frame[y:y + whole.shape[0], x:x + whole.shape[1], :3].astype(np.int16)
    if area.shape[:2] != whole.shape:
        return Sign(None, None, None)
    lit = []
    for part in parts:
        b, g, r = (np.median(area[part][:, channel]) for channel in range(3))
        warm = r - b
        lit.append(None if g < LIT or SILVER <= warm <= GOLD or warm < -SILVER else bool(warm > GOLD))
    return Sign(*lit)


def look(frame, at: tuple[int, int]) -> Sign | None:
    """只看 `at` 那里。被特效、立绘盖住了，或者已经不在那里了，返回 None。"""
    frame = normalize(frame)
    _parts, whole, _ring = _shapes()
    (x, y), (high, wide) = at, whole.shape
    area = frame[y:y + high, x:x + wide]
    if area.shape[:2] != whole.shape or float(_score(_bright(area)).max()) < THERE:
        return None
    return read(frame, at)
