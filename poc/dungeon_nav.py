"""「前进」方向判定 v2：按**白色文字**判断，不按青色。

v1 的坑（2026-12-08 副本实测）：
  副本右侧有一个很大的蓝色发光传送门（x 900~1150, y 380~620），
  面积能到 1400+，完全盖过「前进」标识的信号。
  而且「前进」本身是**闪烁**的，不亮的那几帧根本没有。

v2 判据：
  「前进」是**白字 + 青色光晕**，核心笔画是近白色（RGB 都 > 200）。
  传送门是蓝/青色，红通道很低，用「白」就能滤掉。

  另外把左右判定区收窄，避开画面正中和右侧大范围装饰。
"""

from __future__ import annotations

import time
from dataclasses import dataclass

import cv2
import numpy as np

# 判定区（2026-12-08 校准）
#
# 踩过的坑：
#   1. 用「青色」判，右侧副本有个大发光传送门（面积 1400+），会把右边顶上去
#   2. 改用「白色」判，左侧聊天框全是白字（面积 800+），又把左边顶上去
#   3. 最后：**青色 + 窄区**。「前进」箭头本身是亮青色实心块，
#      实测有「前进」时该区面积 2700~3300，没有时 0~255，差距极大。
#      窄区避开了聊天框和传送门。
LEFT_ZONE = (25, 312, 230, 100)      # x, y, w, h
RIGHT_ZONE = (1030, 312, 230, 100)

CYAN_LO = (85, 90, 150)
CYAN_HI = (110, 255, 255)

# 有「前进」时 >=2700，没有时 <=255。取 800 有足够余量。
MIN_ADVANCE_PX = 800
ADVANCE_RATIO = 1.4


def _cyan_mask(img):
    hsv = cv2.cvtColor(img[..., :3], cv2.COLOR_BGR2HSV)
    return cv2.inRange(hsv, CYAN_LO, CYAN_HI)


def _max_blob(mask, zone) -> int:
    x, y, w, h = zone
    sub = mask[y:y + h, x:x + w]
    if sub.size == 0:
        return 0
    n, _lab, stats, _c = cv2.connectedComponentsWithStats(sub, 8)
    if n <= 1:
        return 0
    return int(max(s[4] for s in stats[1:]))


@dataclass
class AdvanceDir:
    side: str
    left_px: int
    right_px: int

    def __str__(self) -> str:
        return f"{self.side}(L={self.left_px} R={self.right_px})"


def _decide(left_px: int, right_px: int) -> str:
    if left_px >= MIN_ADVANCE_PX and left_px >= right_px * ADVANCE_RATIO:
        return "left"
    if right_px >= MIN_ADVANCE_PX and right_px >= left_px * ADVANCE_RATIO:
        return "right"
    return "none"


def detect_advance(img) -> AdvanceDir:
    """单帧判定。注意「前进」会闪，单帧抓到 none 是正常的。"""
    m = _cyan_mask(img)
    left = _max_blob(m, LEFT_ZONE)
    right = _max_blob(m, RIGHT_ZONE)
    return AdvanceDir(_decide(left, right), left, right)


def detect_advance_multi(frames) -> AdvanceDir:
    """多帧合并：闪烁标识要连着看几帧才不会漏。"""
    best = AdvanceDir("none", 0, 0)
    for f in frames:
        d = detect_advance(f)
        best.left_px = max(best.left_px, d.left_px)
        best.right_px = max(best.right_px, d.right_px)
    best.side = _decide(best.left_px, best.right_px)
    return best


# ---------------------------------------------------------------- 区域突破
#
# **这个判据还没验证过。** 采样的帧里一直没抓到「区域突破」的真实样子，
# 只知道它是中央偏上的大块亮蓝色文字。阈值给得很保守（宁可不报，别乱报），
# 所以它现在几乎不会触发 —— 这是故意的，等抓到真实样图再回来校准。

BREAK_ZONE = (330, 200, 620, 220)
MIN_BREAK_PX = 25000


def is_area_break(img) -> bool:
    m = _cyan_mask(img)
    x, y, w, h = BREAK_ZONE
    sub = m[y:y + h, x:x + w]
    if sub.size == 0:
        return False
    return int((sub > 0).sum()) >= MIN_BREAK_PX


def sample(ctrl, n: int = 4, gap: float = 0.18):
    frames = []
    for _ in range(n):
        frames.append(ctrl.post_screencap().wait().get())
        time.sleep(gap)
    return frames
