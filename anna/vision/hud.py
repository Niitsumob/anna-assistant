"""战斗界面底部的血条、蓝条，以及技能栏有没有画出来。只读画面，不发任何输入。

数值都是旧项目在真实副本截图上校准的（2026-12-09）：

- 条的本体是 x 249 起、宽 248，右边三根青色竖线是装饰，不算。
- 血条在 y 668~690，蓝条在 y 686~702。
- 一列里至少 5 个像素是条的颜色，这一列才算填满；占比取最右边那一列的位置。
- 读数不做任何归一化。校验：界面显示魔法 3220/4122（0.781）时读到 0.778，满血满蓝读到 1.000。
- 颜色范围不能放宽：把饱和度下限放到 80，快空的蓝条（14%）会读成 100%。
"""

from __future__ import annotations

import cv2
import numpy as np

from anna.vision.frame import BASE_H, BASE_W

BAR_X0 = 249
BAR_W = 248
HP_BAND = (668, 690)
MP_BAND = (686, 702)
COLUMN_MIN_PIXELS = 5
#: 颜色范围（HSV 的下限和上限）
HP_HSV = ((35, 90, 95), (75, 255, 255))        # 生命：黄绿
MP_HSV = ((75, 90, 100), (110, 255, 255))      # 魔法：青

#: 条件触发的种类 → 界面上显示的说明
TRIGGER_KINDS = {
    "mana_below": "蓝量低于阈值",
    "hp_below": "血量低于阈值",
    "mana_or_hp_below": "蓝量或血量低于阈值",
}

#: 底部技能栏所在的区域，按画面比例：上、下、左、右
HUD_BAND = (0.88, 0.99, 0.38, 0.72)


def _empty(frame) -> bool:
    return frame is None or getattr(frame, "size", 0) == 0


def _bar_ratio(frame: np.ndarray, band: tuple[int, int], hsv_range) -> float:
    height, width = frame.shape[:2]
    scale_x, scale_y = width / BASE_W, height / BASE_H
    x0 = max(0, int(round(BAR_X0 * scale_x)))
    bar_w = max(8, int(round(BAR_W * scale_x)))
    y0 = max(0, int(round(band[0] * scale_y)))
    y1 = min(height, max(int(round(band[1] * scale_y)), y0 + 1))
    x1 = min(width, max(x0 + 1, x0 + bar_w))
    hsv = cv2.cvtColor(np.ascontiguousarray(frame[..., :3]), cv2.COLOR_BGR2HSV)
    low, high = (np.array(bound, np.uint8) for bound in hsv_range)
    # inRange 给的是 0 和 255，先变成 0 和 1 再数，否则一个像素就超过 5 了
    mask = (cv2.inRange(hsv, low, high) > 0).astype(np.uint8)[y0:y1, x0:x1]
    if mask.size == 0:
        return 0.0
    filled = mask.sum(axis=0) >= COLUMN_MIN_PIXELS
    if not filled.any():
        return 0.0
    return float((int(np.nonzero(filled)[0].max()) + 1) / mask.shape[1])


def hp_ratio(frame) -> float:
    """血条占比，0 到 1。"""
    return 0.0 if _empty(frame) else _bar_ratio(frame, HP_BAND, HP_HSV)


def mana_ratio(frame) -> float:
    """蓝条占比，0 到 1。"""
    return 0.0 if _empty(frame) else _bar_ratio(frame, MP_BAND, MP_HSV)


def trigger_met(trigger: dict, frame) -> bool:
    """一条「条件触发」规则现在成不成立。认不出的种类不成立。"""
    threshold = float(trigger.get("threshold", 0.5))
    kind = trigger.get("when", "")
    if kind == "mana_below":
        return mana_ratio(frame) < threshold
    if kind == "hp_below":
        return hp_ratio(frame) < threshold
    if kind == "mana_or_hp_below":
        return min(mana_ratio(frame), hp_ratio(frame)) < threshold
    return False


def hud_present(frame) -> float:
    """底部技能栏那一排彩色图标占区域的比例，用来判断是不是真的进到了游戏画面。

    读条的时候技能栏不画，这块区域是空的；进本之后是一排高饱和的图标。
    旧项目实测（1280×720）：副本内 0.31~0.53，城镇内 0.39，读条中接近 0。
    """
    if _empty(frame):
        return 0.0
    height, width = frame.shape[:2]
    top, bottom, left, right = HUD_BAND
    band = frame[int(top * height):int(bottom * height), int(left * width):int(right * width), :3]
    if band.size == 0:
        return 0.0
    hsv = cv2.cvtColor(np.ascontiguousarray(band), cv2.COLOR_BGR2HSV)
    return float(((hsv[..., 1] > 120) & (hsv[..., 2] > 90)).mean())
