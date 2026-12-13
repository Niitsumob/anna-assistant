"""HUD 检测：血条 / 蓝条比例。

只读，不涉及任何输入。坐标以 **1280x720 客户区**为基准，别的尺寸按比例换算。

## 2026-12-09 重修（用户反馈「阈值不是正确的百分比」）

原来的做法是：取蓝条里最右边一列青色，除以「满蓝时测到的值 0.837」。
问题是**满蓝本来就只有 0.84**（条右端被 "3220 / 4122" 的白字盖住测不到），
再除一次等于把读数整体放大了 19% —— 真 50% 读成 0.60，真 25% 读成 0.30。

现在：
  - 条的**本体**固定为 x 249..497（宽 248），右边那三根青色竖线装饰不算
  - 血条 y 668~690、蓝条 y 686~702（固定行带，不再动态找）
  - 一列里至少有 5 个像素是该颜色，才算「这一列是满的」
  - **不再做任何归一化**

实测校验（真实副本截图，界面显示 魔法 3220/4122 = 0.781）：
    算法读到 0.778     ✅
    满血满蓝            1.000
"""

from __future__ import annotations

import cv2
import numpy as np

BASE_W, BASE_H = 1280, 720

# 条本体：实测左边界 249，右端到 497（再往右是三根装饰竖线）
BAR_X0 = 249
BAR_W = 248

# 固定行带（相对 1280x720）
HP_BAND = (668, 690)
MP_BAND = (686, 702)

# 一列里至少这么多个像素命中颜色，才算这一列是「填满」的
COLUMN_MIN_PIXELS = 5

# 颜色范围（HSV）
# 注意：阈值不能放宽 —— 放开一点就会把蓝条「空的那段深蓝」也算成填充，
# 实测把 S 放到 80 会让快空的条（14%）读成 100%。
HP_HSV_LO, HP_HSV_HI = (35, 90, 95), (75, 255, 255)     # 生命：黄绿
MP_HSV_LO, MP_HSV_HI = (75, 90, 100), (110, 255, 255)   # 魔法：青

# 条件类型
TRIGGER_KINDS = {
    "mana_below": "蓝量低于阈值",
    "hp_below": "血量低于阈值",
    "mana_or_hp_below": "蓝量或血量低于阈值",
}


def _scale_bands(frame) -> tuple[tuple[int, int], tuple[int, int], int, int]:
    h, w = frame.shape[:2]
    sx, sy = w / BASE_W, h / BASE_H
    sx_f = int(round(BAR_X0 * sx))
    sw = max(8, int(round(BAR_W * sx)))
    hp = (int(round(HP_BAND[0] * sy)), int(round(HP_BAND[1] * sy)))
    mp = (int(round(MP_BAND[0] * sy)), int(round(MP_BAND[1] * sy)))
    return hp, mp, sx_f, sw


def _mask(frame, lo, hi) -> np.ndarray:
    """返回 0/1 的掩码。

    注意：`cv2.inRange` 给的是 0/255，直接拿去算「这一列有几个像素」会
    一命中就溢出（255 >= 5 恒成立），把几乎空的条读成满的 —— 踩过一次。
    """
    hsv = cv2.cvtColor(np.ascontiguousarray(frame[..., :3]), cv2.COLOR_BGR2HSV)
    return (cv2.inRange(hsv, np.array(lo, np.uint8), np.array(hi, np.uint8)) > 0).astype(np.uint8)


def _fill_ratio(mask: np.ndarray, band: tuple[int, int], x0: int, w: int) -> float:
    y0, y1 = band
    y0 = max(0, y0)
    y1 = min(mask.shape[0], max(y1, y0 + 1))
    x0 = max(0, x0)
    x1 = min(mask.shape[1], max(x0 + 1, x0 + w))
    sub = mask[y0:y1, x0:x1]
    if sub.size == 0:
        return 0.0
    cols = sub.sum(axis=0) >= COLUMN_MIN_PIXELS
    if not cols.any():
        return 0.0
    return float((int(np.nonzero(cols)[0].max()) + 1) / sub.shape[1])


def hp_ratio(frame: np.ndarray) -> float:
    """血条占比 0..1。"""
    if frame is None or getattr(frame, "size", 0) == 0:
        return 0.0
    hp_band, _mp_band, x0, w = _scale_bands(frame)
    return _fill_ratio(_mask(frame, HP_HSV_LO, HP_HSV_HI), hp_band, x0, w)


def mana_ratio(frame: np.ndarray) -> float:
    """蓝条占比 0..1。"""
    if frame is None or getattr(frame, "size", 0) == 0:
        return 0.0
    _hp_band, mp_band, x0, w = _scale_bands(frame)
    return _fill_ratio(_mask(frame, MP_HSV_LO, MP_HSV_HI), mp_band, x0, w)


def _check(kind: str, threshold: float, frame: np.ndarray) -> bool:
    if kind == "mana_below":
        return mana_ratio(frame) < threshold
    if kind == "hp_below":
        return hp_ratio(frame) < threshold
    if kind == "mana_or_hp_below":
        return min(mana_ratio(frame), hp_ratio(frame)) < threshold
    return False


def evaluate(trigger: dict, frame: np.ndarray) -> bool:
    """判断一条触发规则成不成立。"""
    thr = float(trigger.get("threshold", 0.5) or 0.5)
    return _check(trigger.get("when", ""), thr, frame)


def probe(trigger: dict, frame: np.ndarray) -> float:
    """返回这条规则当前的测量值（界面上的「测一下」也用它）。"""
    kind = trigger.get("when", "")
    if kind == "hp_below":
        return hp_ratio(frame)
    if kind == "mana_or_hp_below":
        return min(mana_ratio(frame), hp_ratio(frame))
    return mana_ratio(frame)


def probe_all(frame: np.ndarray) -> dict:
    """一次把血和蓝都量出来（界面上显示用）。"""
    return {"hp": hp_ratio(frame), "mana": mana_ratio(frame)}


# 底部技能栏（判断「HUD 有没有画出来」）。相对坐标 y0,y1,x0,x1
HUD_BAND = (0.88, 0.99, 0.38, 0.72)


def hud_present(frame: np.ndarray) -> float:
    """底部技能栏那一排彩色图标的占比。

    用途：**判断「真的进到游戏里了」**。读条的时候 HUD 不画，
    这块区域是空的/黑的；进本之后是一排高饱和的技能图标。

    实测（1280x720）：副本内 0.31~0.53、城镇内 0.39、读条中接近 0。
    """
    if frame is None or getattr(frame, "size", 0) == 0:
        return 0.0
    h, w = frame.shape[:2]
    y0, y1, x0, x1 = HUD_BAND
    band = frame[int(y0 * h):int(y1 * h), int(x0 * w):int(x1 * w), :3]
    if band.size == 0:
        return 0.0
    hsv = cv2.cvtColor(np.ascontiguousarray(band), cv2.COLOR_BGR2HSV)
    colorful = (hsv[..., 1] > 120) & (hsv[..., 2] > 90)
    return float(colorful.mean())
