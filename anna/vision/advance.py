"""副本里的「前进」标识在画面哪一边，以及「区域突破」提示。

两样都是固定的图案、出现在固定的位置，所以直接和图案比，不再数青色像素：数像素时汽车、广告牌、
天空、伤害数字、大招立绘都会算进去，天台那张图背景的蓝玻璃楼比真的「区域突破」还多。

- 「前进」：左右各有一个位置，两个字一样，箭头和底下的菱形左右相反。它大约每 1.2 秒闪一次，
  其中 0.8 秒是亮的；暗下去和淡入淡出的时候认不出，要连着看几帧。
- 「区域突破」：画面中间偏上的大字，先是放大的，缩到固定大小以后停一秒多。同一个位置还会出现
  「开始」「任务完成」，字不一样，不算。
- 图案缩小了再比：快，录像或缩放过的画面差半个像素也不要紧。
"""

from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np

from anna.vision.frame import to_bgr
from anna.vision.stamp import best_match, stamp

#: 图案、它左上角在画面里的位置（1280×720）
LEFT_SIGN = ("ui/advance_left.png", (38, 333))
RIGHT_SIGN = ("ui/advance_right.png", (1147, 333))
BREAK_SIGN = ("ui/area_break.png", (440, 299))
#: 相似度到多少才算
MIN_ADVANCE = 0.55
MIN_BREAK = 0.7


@dataclass(frozen=True)
class Advance:
    side: str               # "left" / "right" / "none"
    left: float             # 两边各自和图案的相似度，0 到 1
    right: float

    def __str__(self) -> str:
        return f"{self.side}(左={self.left:.2f} 右={self.right:.2f})"


def _score(frame: np.ndarray, sign, shrink: int = 2) -> float:
    """图案在它该在的地方有多像。缩小 `shrink` 倍再比，上下左右各放宽一个（缩小后的）像素。"""
    name, (x, y) = sign
    height, width = stamp(name)[1].shape
    size, more = (width // shrink, height // shrink), shrink
    area = cv2.copyMakeBorder(frame[y - more:y + height + more, max(0, x - more):x + width + more], 0, 0, max(0, more - x),
                              max(0, x + width + more - frame.shape[1]), cv2.BORDER_REPLICATE)
    area = cv2.resize(area, (size[0] + 2, size[1] + 2), interpolation=cv2.INTER_AREA)
    return max(0.0, round(best_match(area, name, size)[0], 3))


def _decide(left: float, right: float) -> Advance:
    side = "none"
    if max(left, right) >= MIN_ADVANCE:
        side = "left" if left > right else "right"
    return Advance(side, left, right)


def detect_advance(frame) -> Advance:
    """看一帧。"""
    frame = to_bgr(frame)
    if frame is None:
        return Advance("none", 0.0, 0.0)
    return _decide(_score(frame, LEFT_SIGN), _score(frame, RIGHT_SIGN))


def detect_advance_multi(frames) -> Advance:
    """看几帧，两边各取最像的一次再判断。标识在闪，这样才不会漏。"""
    left = right = 0.0
    for frame in frames:
        seen = detect_advance(frame)
        left, right = max(left, seen.left), max(right, seen.right)
    return _decide(left, right)


def is_area_break(frame) -> bool:
    """画面中间偏上是不是写着「区域突破」。"""
    frame = to_bgr(frame)
    return frame is not None and _score(frame, BREAK_SIGN, 4) >= MIN_BREAK
